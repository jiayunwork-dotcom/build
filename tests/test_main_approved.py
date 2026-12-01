# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import os
import sys

import pytest

import build
import build.__main__


pytestmark = pytest.mark.contextvars

from approved_wheels import sha256, write_manifest, write_wheel


BACKEND = """\
import pathlib

def get_requires_for_build_wheel(config_settings=None):
    marker = pathlib.Path(__file__).with_name('extra.txt')
    return marker.read_text().split() if marker.exists() else []

def get_requires_for_build_sdist(config_settings=None):
    return []

def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    import zipfile
    name = 'demo-1.0-py3-none-any.whl'
    with zipfile.ZipFile(pathlib.Path(wheel_directory) / name, 'w') as archive:
        archive.writestr('demo-1.0.dist-info/METADATA', 'Metadata-Version: 2.1\\nName: demo\\nVersion: 1.0\\n')
        archive.writestr('demo-1.0.dist-info/WHEEL', 'Wheel-Version: 1.0\\nTag: py3-none-any\\n')
        archive.writestr('demo-1.0.dist-info/RECORD', '')
    return name

def build_sdist(sdist_directory, config_settings=None):
    import io
    import tarfile
    root = pathlib.Path(__file__).parents[2]
    members = ['pyproject.toml', 'backend/mybackend/__init__.py', 'backend/mybackend/extra.txt']
    with tarfile.open(pathlib.Path(sdist_directory) / 'demo-1.0.tar.gz', 'w:gz') as archive:
        for member in members:
            path = root / member
            if path.exists():
                data = path.read_bytes()
                info = tarfile.TarInfo('demo-1.0/' + member)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        data = b'Metadata-Version: 2.1\\nName: demo\\nVersion: 1.0\\n'
        info = tarfile.TarInfo('demo-1.0/PKG-INFO')
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return 'demo-1.0.tar.gz'
"""


@pytest.fixture
def project(tmp_path):
    source = tmp_path / 'project'
    (source / 'backend' / 'mybackend').mkdir(parents=True)
    (source / 'backend' / 'mybackend' / '__init__.py').write_text(BACKEND, encoding='utf-8')
    (source / 'pyproject.toml').write_text(
        '[build-system]\nrequires = ["mybackend"]\nbuild-backend = "mybackend"\nbackend-path = ["backend"]\n',
        encoding='utf-8',
    )
    return source


def _run(*args, **kwargs):
    return build.__main__.main([str(arg) for arg in args], **kwargs)


def test_parse_args_approved_wheels(mocker):
    build_package_via_sdist = mocker.patch('build.__main__.build_package_via_sdist', return_value=['something'])
    manifest = mocker.patch('build.__main__.ApprovedWheels.load')
    instance = manifest.return_value.__enter__.return_value

    build.__main__.main(['--approved-wheels', 'manifest.json'])

    manifest.assert_called_once_with('manifest.json')
    build_package_via_sdist.assert_called_once()
    assert build_package_via_sdist.call_args.kwargs['approved_wheels'] is instance


@pytest.mark.parametrize(
    ('args', 'message'),
    [
        (['--approved-wheels', 'manifest.json', '--no-isolation'], 'not allowed with --no-isolation'),
        (['--approved-wheels', 'manifest.json', '--skip-dependency-check'], 'not allowed with --skip-dependency-check'),
        (['--approved-wheels', 'manifest.json', '--installer', 'uv'], 'not allowed with --installer uv'),
    ],
)
def test_approved_wheels_incompatible_options(args, message, capsys):
    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main(args)
    assert exc_info.value.code == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    ('flags', 'extra_args'),
    [
        (['--wheel'], []),
        (['--sdist'], []),
        ([], []),  # via sdist
        (['--metadata'], []),
        (['--verified-release'], []),
        (['--verified-release', '--metadata'], []),
    ],
)
def test_approved_wheels_builds(project, tmp_path, flags, extra_args):
    manifest = write_manifest(tmp_path, [write_wheel(tmp_path, 'mybackend', '1.0')])
    out = tmp_path / 'out'
    _run(project, '-o', out, *flags, *extra_args, '--approved-wheels', manifest)

    if '--metadata' in flags:
        return  # metadata is printed, no output files
    assert out.is_dir()
    assert any(out.iterdir())


def test_approved_wheels_uses_backend_extra_requirements(project, tmp_path):
    backend = write_wheel(tmp_path, 'mybackend', '1.0')
    extra = write_wheel(tmp_path, 'extradep', '1.0')
    (project / 'backend' / 'mybackend' / 'extra.txt').write_text('extradep', encoding='utf-8')

    # without extradep in the manifest, the build must fail
    manifest = write_manifest(tmp_path, [backend])
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1

    # with it in the manifest, the build succeeds
    full = write_manifest(tmp_path, [backend, extra], name='full.json')
    _run(project, '-w', '-o', tmp_path / 'out2', '--approved-wheels', full)
    assert sorted(os.listdir(tmp_path / 'out2')) == ['demo-1.0-py3-none-any.whl']


def test_approved_wheels_invalid_manifest_exits_1(project, tmp_path, capsys):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{"missing-1.0-py3-none-any.whl": "' + '0' * 64 + '"}', encoding='utf-8')
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1
    assert 'ERROR' in capsys.readouterr().err
    # no output hook ran
    assert not (tmp_path / 'out').exists()


def test_approved_wheels_digest_mismatch(project, tmp_path):
    wheel = write_wheel(tmp_path, 'mybackend', '1.0')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({wheel.name: '0' * 64}), encoding='utf-8')
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1


@pytest.mark.skipif(sys.platform == 'win32', reason='symlinks need privileges on Windows')
def test_approved_wheels_rejects_symlink(project, tmp_path):
    real = tmp_path / 'real'
    real.mkdir()
    wheel = write_wheel(real, 'mybackend', '1.0')
    link = tmp_path / wheel.name
    os.symlink(wheel, link)
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({wheel.name: sha256(wheel)}), encoding='utf-8')
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1


def test_approved_wheels_rejects_url_requirements(project, tmp_path):
    backend = write_wheel(tmp_path, 'mybackend', '1.0')
    (project / 'backend' / 'mybackend' / 'extra.txt').write_text('extradep @ https://example.com/extradep.whl')
    manifest = write_manifest(tmp_path, [backend])
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1


@pytest.mark.network
def test_approved_wheels_does_not_use_index(project, tmp_path):
    # The manifest contains the backend, but not the extra dependency, which does
    # exist on the index; the build must not reach for it.
    backend = write_wheel(tmp_path, 'mybackend', '1.0')
    (project / 'backend' / 'mybackend' / 'extra.txt').write_text('packaging')
    manifest = write_manifest(tmp_path, [backend])
    with pytest.raises(SystemExit) as exc_info:
        _run(project, '-w', '-o', tmp_path / 'out', '--approved-wheels', manifest)
    assert exc_info.value.code == 1


def test_no_manifest_keeps_previous_behavior(mocker, tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'pyproject.toml').write_text('[build-system]\nrequires = []\nbuild-backend = "x"\n', encoding='utf-8')
    install = mocker.patch('build.env.DefaultIsolatedEnv.install')
    mocker.patch('build.ProjectBuilder.build', return_value='something')
    mocker.patch('build.ProjectBuilder.get_requires_for_build', return_value=[])
    _run(source, '-w', '-o', tmp_path / 'out')
    assert install.called


def test_environment_rejects_path_requirement(tmp_path):
    manifest = write_manifest(tmp_path, [write_wheel(tmp_path, 'dep', '1.0')])
    with (
        build.env.DefaultIsolatedEnv(approved_wheels=manifest) as env,
        pytest.raises(build.BuildException, match='URL and path requirements'),
    ):
        env.install(['dep @ ./dep-1.0-py3-none-any.whl'])


def test_environment_rejects_non_object_manifest(tmp_path):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('[]', encoding='utf-8')
    with (
        pytest.raises(build.BuildException),
        build.env.DefaultIsolatedEnv(approved_wheels=manifest),
    ):
        pass


def test_approved_wheel_installed_from_snapshot_after_source_removed(tmp_path):
    wheel = write_wheel(tmp_path, 'vanish', '1.0')
    manifest = write_manifest(tmp_path, [wheel])
    loaded = build._approved.ApprovedWheels.load(manifest)
    try:
        os.unlink(wheel)
        os.unlink(manifest)
        assert loaded.wheels_for('vanish')
    finally:
        loaded.close()
