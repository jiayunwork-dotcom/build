# SPDX-License-Identifier: MIT

from __future__ import annotations

import importlib.util
import io
import json
import re
import tarfile
import warnings
import zipfile

import pytest

import build.__main__
import build.util


def _write_sdist(path, members):
    # members is a list of (name, data) pairs; data of None creates a directory
    with tarfile.open(path, 'w:gz') as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))


def _write_wheel(path, members):
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore', message='Duplicate name', category=UserWarning)
        with zipfile.ZipFile(path, 'w') as archive:
            for name, data in members:
                archive.writestr(name, data)


_PKG_INFO = b'Name: test_setuptools\nVersion: 1.0.0\n'
_METADATA = b'Name: test_setuptools\nVersion: 1.0.0\n'


def _sdist_members(pkg_info=_PKG_INFO):
    return [('pkg-1.0.0/', None), ('pkg-1.0.0/PKG-INFO', pkg_info)]


def _wheel_members(metadata=_METADATA):
    return [('pkg-1.0.0.dist-info/METADATA', metadata), ('pkg-1.0.0.dist-info/RECORD', b'')]


def test_release_metadata(tmp_path):
    sdist = tmp_path / 'pkg-1.0.0.tar.gz'
    wheel = tmp_path / 'pkg-1.0.0-py3-none-any.whl'
    _write_sdist(sdist, _sdist_members())
    _write_wheel(wheel, _wheel_members())

    metadata = build.util.release_metadata(sdist, wheel)

    assert metadata['name'] == 'test_setuptools'
    assert metadata['version'] == '1.0.0'
    # the result is the dict corresponding to the --metadata JSON output
    assert json.loads(json.dumps(metadata, ensure_ascii=False, indent=2)) == metadata


@pytest.mark.pypy3323bug
def test_release_metadata_from_build(tmp_path, package_test_setuptools):
    sdist_name, wheel_name = build.__main__.build_package_via_sdist(
        package_test_setuptools, str(tmp_path), ['wheel'], isolation=False
    )

    metadata = build.util.release_metadata(tmp_path / sdist_name, tmp_path / wheel_name)

    # Setuptools < v69.0.3 (https://github.com/pypa/setuptools/pull/4159) normalized this to dashes
    assert metadata['name'].replace('-', '_') == 'test_setuptools'
    assert metadata['version'] == '1.0.0'


@pytest.mark.parametrize(
    ('sdist_name', 'wheel_name'),
    [
        ('test_setuptools', 'test_setuptools'),
        ('test-setuptools', 'test_setuptools'),
        ('Test_.--_Setuptools', 'test-setuptools'),
        ('a.b_c-d', 'A-B-C-D'),
    ],
    ids=['same', 'dash-vs-underscore', 'mixed-runs-and-case', 'all-separators'],
)
def test_release_metadata_name_normalization(tmp_path, sdist_name, wheel_name):
    sdist = tmp_path / 'pkg-1.0.0.tar.gz'
    wheel = tmp_path / 'pkg-1.0.0-py3-none-any.whl'
    _write_sdist(sdist, _sdist_members(f'Name: {sdist_name}\nVersion: 1.0.0\n'.encode()))
    _write_wheel(wheel, _wheel_members(f'Name: {wheel_name}\nVersion: 1.0.0\n'.encode()))

    assert build.util.release_metadata(sdist, wheel)['name'] == wheel_name


def test_release_metadata_version_whitespace(tmp_path):
    sdist = tmp_path / 'pkg-1.0.0.tar.gz'
    wheel = tmp_path / 'pkg-1.0.0-py3-none-any.whl'
    _write_sdist(sdist, _sdist_members(b'Name: test_setuptools\nVersion: 1.0.0\n'))
    _write_wheel(wheel, _wheel_members(b'Name: test_setuptools\nVersion:   1.0.0  \n'))

    # versions compare equal once surrounding whitespace is stripped
    metadata = build.util.release_metadata(sdist, wheel)
    assert metadata['version'].strip() == '1.0.0'


def test_release_metadata_unreadable(tmp_path):
    sdist = tmp_path / 'pkg-1.0.0.tar.gz'
    wheel = tmp_path / 'pkg-1.0.0-py3-none-any.whl'
    sdist.write_bytes(b'not a tar archive')
    wheel.write_bytes(b'not a zip archive')

    with pytest.raises(build.BuildException, match='could not read sdist'):
        build.util.release_metadata(sdist, wheel)

    _write_sdist(sdist, _sdist_members())
    with pytest.raises(build.BuildException, match='could not read wheel'):
        build.util.release_metadata(sdist, wheel)


@pytest.mark.parametrize(
    ('sdist_members', 'wheel_members', 'match'),
    [
        pytest.param(
            [('a-1/PKG-INFO', _PKG_INFO), ('b-2/PKG-INFO', _PKG_INFO)],
            _wheel_members(),
            'single top-level directory',
            id='sdist-two-top-levels',
        ),
        pytest.param([('a-1/setup.py', b'')], _wheel_members(), 'PKG-INFO', id='sdist-no-pkg-info'),
        pytest.param([('a-1/PKG-INFO/', None)], _wheel_members(), 'PKG-INFO', id='sdist-pkg-info-is-directory'),
        pytest.param(
            [('a-1/PKG-INFO', _PKG_INFO), ('a-1/PKG-INFO', _PKG_INFO)],
            _wheel_members(),
            'PKG-INFO',
            id='sdist-duplicate-pkg-info',
        ),
        pytest.param([], _wheel_members(), 'single top-level directory', id='sdist-empty'),
        pytest.param(_sdist_members(b'Name: a\nName: b\nVersion: 1\n'), _wheel_members(), 'Name', id='sdist-duplicate-name'),
        pytest.param(_sdist_members(b'Name:\nVersion: 1\n'), _wheel_members(), 'Name', id='sdist-empty-name'),
        pytest.param(_sdist_members(b'Name: a\n'), _wheel_members(), 'Version', id='sdist-missing-version'),
        pytest.param(
            _sdist_members(b'Name: a\nVersion: 1\nVersion: 2\n'), _wheel_members(), 'Version', id='sdist-duplicate-version'
        ),
        pytest.param(_sdist_members(b'Name: a\nVersion:\n'), _wheel_members(), 'Version', id='sdist-empty-version'),
        pytest.param(
            _sdist_members(b'Name: my pkg\nVersion: 1\n'), _wheel_members(), 'invalid Name', id='sdist-name-with-space'
        ),
        pytest.param(
            _sdist_members('Name: päckage\nVersion: 1\n'.encode()),
            _wheel_members(),
            'invalid Name',
            id='sdist-non-ascii-name',
        ),
        pytest.param(_sdist_members(b'Name: a\xff\nVersion: 1\n'), _wheel_members(), 'UTF-8', id='sdist-invalid-utf8'),
        pytest.param(_sdist_members(b'garbage line\n'), _wheel_members(), 'invalid metadata line', id='sdist-garbage-line'),
        pytest.param(
            _sdist_members(),
            [('a-1.dist-info/METADATA', _METADATA), ('b-2.dist-info/METADATA', _METADATA)],
            'dist-info',
            id='wheel-two-dist-infos',
        ),
        pytest.param(_sdist_members(), [('a-1.dist-info/RECORD', b'')], 'METADATA', id='wheel-no-metadata'),
        pytest.param(
            _sdist_members(),
            [('a-1.dist-info/METADATA', _METADATA), ('a-1.dist-info/METADATA', _METADATA)],
            'METADATA',
            id='wheel-duplicate-metadata',
        ),
        pytest.param(_sdist_members(), [('a-1.dist-info/METADATA/', b'')], 'METADATA', id='wheel-metadata-is-directory'),
        pytest.param(_sdist_members(b'Name: other\nVersion: 1.0.0\n'), _wheel_members(), 'Name mismatch', id='name-mismatch'),
        pytest.param(
            _sdist_members(b'Name: test_setuptools\nVersion: 2.0.0\n'),
            _wheel_members(),
            'Version mismatch',
            id='version-mismatch',
        ),
    ],
)
def test_release_metadata_invalid(tmp_path, sdist_members, wheel_members, match):
    sdist = tmp_path / 'pkg-1.0.0.tar.gz'
    wheel = tmp_path / 'pkg-1.0.0-py3-none-any.whl'
    _write_sdist(sdist, sdist_members)
    _write_wheel(wheel, wheel_members)

    with pytest.raises(build.BuildException, match=match):
        build.util.release_metadata(sdist, wheel)


@pytest.mark.pypy3323bug
@pytest.mark.parametrize('isolated', [False, pytest.param(True, marks=[pytest.mark.network, pytest.mark.isolated])])
def test_wheel_metadata(package_test_setuptools, isolated):
    metadata = build.util.project_wheel_metadata(package_test_setuptools, isolated)

    # Setuptools < v69.0.3 (https://github.com/pypa/setuptools/pull/4159) normalized this to dashes
    assert metadata['name'].replace('-', '_') == 'test_setuptools'
    assert metadata['version'] == '1.0.0'
    assert isinstance(metadata.json, dict)


@pytest.mark.network
@pytest.mark.pypy3323bug
def test_wheel_metadata_isolation(package_test_flit):
    if importlib.util.find_spec('flit_core'):
        pytest.xfail('flit_core is available -- we want it missing!')  # pragma: no cover

    metadata = build.util.project_wheel_metadata(package_test_flit)

    assert metadata['name'] == 'test_flit'
    assert metadata['version'] == '1.0.0'
    assert isinstance(metadata.json, dict)

    with pytest.raises(
        build.BuildBackendException,
        match=re.escape("Backend 'flit_core.buildapi' is not available."),
    ):
        build.util.project_wheel_metadata(package_test_flit, isolated=False)


@pytest.mark.network
@pytest.mark.pypy3323bug
def test_with_get_requires(package_test_metadata):
    metadata = build.util.project_wheel_metadata(package_test_metadata)

    # Setuptools < v69.0.3 (https://github.com/pypa/setuptools/pull/4159) normalized this to dashes
    assert metadata['name'].replace('-', '_') == 'test_metadata'
    assert str(metadata['version']) == '1.0.0'
    assert metadata['summary'] == 'hello!'
    assert isinstance(metadata.json, dict)
