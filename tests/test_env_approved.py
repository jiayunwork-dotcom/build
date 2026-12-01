# SPDX-License-Identifier: MIT
from __future__ import annotations

import os
import subprocess

from pathlib import Path

import pytest

import build
import build.env


pytestmark = pytest.mark.contextvars

from approved_wheels import write_manifest, write_wheel


def _importable(env, name):
    return (
        subprocess.run(
            [env.python_executable, '-c', f'import {name}'],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


@pytest.mark.isolated
def test_environment_installs_only_from_approved_wheels(tmp_path):
    dep = write_wheel(tmp_path, 'approved_only', '1.0')
    manifest = write_manifest(tmp_path, [dep])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['approved-only>=1'])
        assert _importable(env, 'approved_only')
        # the wheel file is installed from the snapshot, not from the manifest directory
        assert not (Path(env.path) / dep.name).exists()


@pytest.mark.isolated
def test_environment_installs_transitive_requirements_from_manifest(tmp_path):
    dep = write_wheel(tmp_path, 'transitive', '1.0')
    top = write_wheel(tmp_path, 'top', '1.0', requires=('transitive>=1',))
    manifest = write_manifest(tmp_path, [dep, top])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['top'])
        assert _importable(env, 'top')
        assert _importable(env, 'transitive')


@pytest.mark.isolated
def test_environment_prefers_newest_approved_version(tmp_path):
    old = write_wheel(tmp_path, 'multi', '1.0')
    new = write_wheel(tmp_path, 'multi', '2.0')
    manifest = write_manifest(tmp_path, [old, new])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['multi'])
        version = subprocess.check_output(
            [env.python_executable, '-c', 'import importlib.metadata as m; print(m.version("multi"))'],
            text=True,
        ).strip()
        assert version == '2.0'


@pytest.mark.isolated
def test_environment_repeated_install_accumulates(tmp_path):
    first = write_wheel(tmp_path, 'first', '1.0')
    second = write_wheel(tmp_path, 'second', '1.0')
    manifest = write_manifest(tmp_path, [first, second])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['first'])
        env.install(['second'])
        assert _importable(env, 'first')
        assert _importable(env, 'second')
        # previously installed requirements are kept: a request that no longer
        # offers the first wheel would have failed, but here it is a no-op
        env.install(['first>=1'])


@pytest.mark.isolated
def test_environment_keeps_installed_wheel_of_same_version(tmp_path):
    first = write_wheel(tmp_path, 'keepme', '1.0')
    # a second wheel file of the same project and version, with different bytes
    second = write_wheel(tmp_path, 'keepme', '1.0', filename='keepme-1.0-1-py3-none-any.whl')
    manifest = write_manifest(tmp_path, [first, second])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['keepme==1'])
        installed = subprocess.check_output(
            [env.python_executable, '-c', 'import keepme, pathlib; print(pathlib.Path(keepme.__file__).parent)'],
            text=True,
        ).strip()
        stat_before = os.stat(installed).st_mtime_ns
        calls = []
        original = env._env_backend.install_wheels
        env._env_backend.install_wheels = lambda wheels: calls.append(list(wheels))

        env.install(['keepme'])

        assert calls == []
        assert os.stat(installed).st_mtime_ns == stat_before
        env._env_backend.install_wheels = original


@pytest.mark.isolated
def test_environment_install_failure_is_recoverable(tmp_path, monkeypatch):
    good = write_wheel(tmp_path, 'good', '1.0')
    other = write_wheel(tmp_path, 'other', '1.0')
    manifest = write_manifest(tmp_path, [good, other])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        env.install(['good'])
        assert env._installed == {'good': '1.0'}
        requirements_before = list(env._requirements)
        installed_before = dict(env._installed)

        def fail(*args, **kwargs):
            raise subprocess.CalledProcessError(1, ['pip'])

        monkeypatch.setattr(env._env_backend, 'install_wheels', fail)
        with pytest.raises(build.BuildException):
            env.install(['other'])
        assert env._installed == installed_before
        assert env._requirements == requirements_before
        assert not _importable(env, 'other')

        monkeypatch.undo()
        # retrying the same request is possible and the already installed wheel stays
        env.install(['other'])
        assert _importable(env, 'other')
        assert _importable(env, 'good')


@pytest.mark.isolated
def test_environment_does_not_replace_installed_dependency(tmp_path):
    dep = write_wheel(tmp_path, 'pinned', '2.0')
    manifest = write_manifest(tmp_path, [dep])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        # Simulate another install (e.g. a previous version installed through the
        # approved manifest in an earlier call) that would conflict.
        env._installed['pinned'] = '1.0'
        with pytest.raises(build.BuildException, match=r'never replaced|does not satisfy'):
            env.install(['pinned>=2'])


@pytest.mark.isolated
def test_environment_snapshot_survives_source_removal(tmp_path):
    dep = write_wheel(tmp_path, 'snapshotted', '1.0')
    manifest = write_manifest(tmp_path, [dep])

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        # the manifest and the wheel files are gone, but the bytes were verified
        # when the environment was entered
        os.unlink(manifest)
        os.unlink(dep)
        env.install(['snapshotted'])
        assert _importable(env, 'snapshotted')


@pytest.mark.isolated
def test_project_builder_sees_installed_packages(tmp_path):
    backend = write_wheel(tmp_path, 'mybackend', '1.0')
    manifest = write_manifest(tmp_path, [backend])

    source = tmp_path / 'project'
    (source / 'backend').mkdir(parents=True)
    (source / 'backend' / 'mybackend').mkdir()
    (source / 'backend' / 'mybackend' / '__init__.py').write_text(
        'import pathlib\n'
        'def get_requires_for_build_wheel(config_settings=None):\n'
        "    return pathlib.Path(__file__).with_name('extra.txt').read_text().split()\n"
        'def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):\n'
        "    pathlib.Path(wheel_directory, 'demo-1.0-py3-none-any.whl').write_bytes(b'')\n"
        "    return 'demo-1.0-py3-none-any.whl'\n",
        encoding='utf-8',
    )
    (source / 'backend' / 'mybackend' / 'extra.txt').write_text('extradep', encoding='utf-8')
    (source / 'pyproject.toml').write_text(
        '[build-system]\nrequires = ["mybackend"]\nbuild-backend = "mybackend"\nbackend-path = ["backend"]\n',
        encoding='utf-8',
    )

    extra = write_wheel(tmp_path, 'extradep', '1.0')
    manifest = write_manifest(tmp_path, [backend, extra], name='manifest2.json')

    with build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env:
        builder = build.ProjectBuilder.from_isolated_env(env, str(source))
        env.install(builder.build_system_requires)
        env.install(builder.get_requires_for_build('wheel'))
        # the extra requirement was installed into the same environment
        assert _importable(env, 'extradep')
