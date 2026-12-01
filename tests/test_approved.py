# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import os

from pathlib import Path

import pytest

import build._approved


pytestmark = pytest.mark.contextvars

packaging = pytest.importorskip('packaging')

from approved_wheels import sha256, write_manifest, write_wheel


def _manifest(tmp_path, wheels, **kwargs):
    return write_manifest(tmp_path, list(wheels), **kwargs)


def _load(tmp_path, wheels, **kwargs):
    return build._approved.ApprovedWheels.load(_manifest(tmp_path, wheels, **kwargs))


def test_load_snapshots_wheels_and_metadata(tmp_path):
    dep = write_wheel(tmp_path, 'dep', '1.0', requires=('base>=2',))
    loaded = _load(tmp_path, [dep])
    (wheel,) = loaded.wheels_for('dep')
    assert wheel.filename == dep.name
    assert wheel.version == packaging.version.Version('1.0')
    assert wheel.sha256 == sha256(dep)
    assert loaded.requires_dist(wheel) == ('base>=2',)
    loaded.close()


def test_snapshot_content_is_used_after_source_changes(tmp_path):
    dep = write_wheel(tmp_path, 'dep', '1.0')
    manifest = _manifest(tmp_path, [dep])
    loaded = build._approved.ApprovedWheels.load(manifest)
    try:
        original = dep.read_bytes()
        (wheel,) = loaded.wheels_for('dep')
        expected = wheel.path
        # Replace the source wheel and the manifest afterwards.
        os.unlink(dep)
        write_wheel(tmp_path, 'dep', '2.0')
        manifest.write_text('{}', encoding='utf-8')
        assert Path(expected).read_bytes() == original
        assert loaded.wheels_for('dep')[0].version == packaging.version.Version('1.0')
    finally:
        loaded.close()


def test_load_rejects_duplicate_keys(tmp_path):
    dep = write_wheel(tmp_path, 'dep', '1.0')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(
        f'{{{_quote(dep.name)}: {_quote(sha256(dep))}, {_quote(dep.name)}: {_quote(sha256(dep))}}}',
        encoding='utf-8',
    )
    with pytest.raises(build.BuildException, match='duplicate wheel name'):
        build._approved.ApprovedWheels.load(manifest)


def _quote(value):
    return json.dumps(value)


@pytest.mark.parametrize(
    ('entry', 'match'),
    [
        ('not-a-wheel.txt', 'not a .whl file name'),
        ('subdir/dep-1.0-py3-none-any.whl', 'without path separators'),
        ('..\\\\dep-1.0-py3-none-any.whl', 'without path separators'),
    ],
)
def test_load_rejects_invalid_file_names(tmp_path, entry, match):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(f'{{{_quote(entry)}: {_quote("0" * 64)}}}', encoding='utf-8')
    with pytest.raises(build.BuildException, match=match):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_absolute_file_name(tmp_path):
    manifest = tmp_path / 'manifest.json'
    name = os.path.join(tmp_path, 'dep-1.0-py3-none-any.whl')
    manifest.write_text(f'{{{_quote(name)}: {_quote("0" * 64)}}}', encoding='utf-8')
    with pytest.raises(build.BuildException, match='without path separators'):
        build._approved.ApprovedWheels.load(manifest)


@pytest.mark.parametrize('digest', ['0' * 63, 'A' * 64, 'z' * 64, '', 1, None])
def test_load_rejects_invalid_digests(tmp_path, digest):
    dep = write_wheel(tmp_path, 'dep', '1.0')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({dep.name: digest}), encoding='utf-8')
    with pytest.raises(build.BuildException, match='SHA-256 digest'):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_missing_file(tmp_path):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'dep-1.0-py3-none-any.whl': '0' * 64}), encoding='utf-8')
    with pytest.raises(build.BuildException, match='missing or inaccessible'):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_digest_mismatch(tmp_path):
    dep = write_wheel(tmp_path, 'dep', '1.0')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({dep.name: '0' * 64}), encoding='utf-8')
    with pytest.raises(build.BuildException, match='digest mismatch'):
        build._approved.ApprovedWheels.load(manifest)


@pytest.mark.skipif(os.name == 'nt', reason='symlinks are not reliably available on Windows')
def test_load_rejects_symlinks(tmp_path):
    real = tmp_path / 'real'
    real.mkdir()
    dep = write_wheel(real, 'dep', '1.0')
    link = tmp_path / dep.name
    os.symlink(dep, link)
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({dep.name: sha256(dep)}), encoding='utf-8')
    with pytest.raises(build.BuildException, match='regular file'):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_directories(tmp_path):
    (tmp_path / 'dep-1.0-py3-none-any.whl').mkdir()
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'dep-1.0-py3-none-any.whl': '0' * 64}), encoding='utf-8')
    with pytest.raises(build.BuildException, match='regular file'):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_non_object_manifest(tmp_path):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('[]', encoding='utf-8')
    with pytest.raises(build.BuildException, match='must be a JSON object'):
        build._approved.ApprovedWheels.load(manifest)


def test_load_rejects_invalid_json(tmp_path):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{', encoding='utf-8')
    with pytest.raises(build.BuildException, match='invalid approved wheels manifest'):
        build._approved.ApprovedWheels.load(manifest)


def test_resolve_direct_and_transitive(tmp_path):
    a = write_wheel(tmp_path, 'a', '1.0', requires=('b>=1', 'c; python_version < "2"'))
    b = write_wheel(tmp_path, 'b', '1.5')
    loaded = _load(tmp_path, [a, b])
    try:
        resolution = build._approved.resolve(['a'], loaded)
        assert {wheel.name for wheel in resolution.wheels} == {'a', 'b'}
        assert resolution.installed == {'a': '1.0', 'b': '1.5'}
    finally:
        loaded.close()


def test_resolve_honours_markers_and_extras(tmp_path):
    a = write_wheel(
        tmp_path,
        'a',
        '1.0',
        requires=('extra-dep; extra == "test"', 'skip; python_version < "2"'),
    )
    extra = write_wheel(tmp_path, 'extra-dep', '1.0')
    skip = write_wheel(tmp_path, 'skip', '1.0')
    loaded = _load(tmp_path, [a, extra, skip])
    try:
        assert build._approved.resolve(['a'], loaded).installed == {'a': '1.0'}
        with_extra = build._approved.resolve(['a[test]'], loaded)
        assert set(with_extra.installed) == {'a', 'extra-dep'}
    finally:
        loaded.close()


def test_resolve_prefers_newest_satisfying_version(tmp_path):
    old = write_wheel(tmp_path, 'a', '1.0')
    new = write_wheel(tmp_path, 'a', '2.0')
    loaded = _load(tmp_path, [old, new])
    try:
        assert build._approved.resolve(['a'], loaded).installed == {'a': '2.0'}
        assert build._approved.resolve(['a<2'], loaded).installed == {'a': '1.0'}
    finally:
        loaded.close()


def test_resolve_rejects_url_and_path_requirements(tmp_path):
    a = write_wheel(tmp_path, 'a', '1.0')
    loaded = _load(tmp_path, [a])
    try:
        for requirement in ('a @ https://example.com/a-1.0-py3-none-any.whl', 'a @ file:///tmp/a.whl'):
            with pytest.raises(build.BuildException, match='URL and path requirements'):
                build._approved.resolve([requirement], loaded)
    finally:
        loaded.close()


def test_resolve_rejects_incompatible_tags(tmp_path):
    wheel = write_wheel(tmp_path, 'a', '1.0', tag='cp99-cp99-win32')
    loaded = _load(tmp_path, [wheel])
    try:
        with pytest.raises(build.BuildException, match='no approved wheel satisfies'):
            build._approved.resolve(['a'], loaded, supported_tags=[packaging.tags.Tag('py3', 'none', 'any')])
    finally:
        loaded.close()


def test_resolve_does_not_replace_installed_project(tmp_path):
    wheel = write_wheel(tmp_path, 'a', '1.0')
    loaded = _load(tmp_path, [wheel])
    try:
        # installed version satisfies the request: no wheel is selected
        resolution = build._approved.resolve(['a>=1'], loaded, installed={'a': '1.2'})
        assert resolution.wheels == ()
        # installed version does not satisfy: fail rather than replace
        with pytest.raises(build.BuildException, match=r'never replaced|does not satisfy'):
            build._approved.resolve(['a>=2'], loaded, installed={'a': '1.2'})
    finally:
        loaded.close()


def test_resolve_rejects_conflicting_constraints(tmp_path):
    a = write_wheel(tmp_path, 'a', '1.0', requires=('b<2',))
    b1 = write_wheel(tmp_path, 'b', '1.0')
    b2 = write_wheel(tmp_path, 'b', '2.0')
    loaded = _load(tmp_path, [a, b1, b2])
    try:
        with pytest.raises(build.BuildException, match='cannot satisfy requirements'):
            build._approved.resolve(['a', 'b>=2'], loaded)
    finally:
        loaded.close()


def test_resolve_backtracks(tmp_path):
    # a==2 requires b>=2 but the request wants b<2, so a==1 must be selected
    a1 = write_wheel(tmp_path, 'a', '1.0', requires=('b<2',))
    a2 = write_wheel(tmp_path, 'a', '2.0', requires=('b>=2',))
    b1 = write_wheel(tmp_path, 'b', '1.0')
    b2 = write_wheel(tmp_path, 'b', '2.0')
    loaded = _load(tmp_path, [a1, a2, b1, b2])
    try:
        resolution = build._approved.resolve(['a', 'b<2'], loaded)
        assert resolution.installed == {'a': '1.0', 'b': '1.0'}
    finally:
        loaded.close()
