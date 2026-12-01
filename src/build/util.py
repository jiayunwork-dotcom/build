# SPDX-License-Identifier: MIT

from __future__ import annotations

import pathlib
import re
import tarfile
import tempfile
import zipfile

import packaging.metadata
import pyproject_hooks

from . import ProjectBuilder
from ._compat import importlib
from ._exceptions import BuildException
from ._types import StrPath, SubprocessRunner
from .env import DefaultIsolatedEnv


def _project_wheel_metadata(builder: ProjectBuilder) -> importlib.metadata.PackageMetadata:
    with tempfile.TemporaryDirectory() as tmpdir:
        path = pathlib.Path(builder.metadata_path(tmpdir))
        metadata = importlib.metadata.PathDistribution(path).metadata
        assert metadata is not None
        return metadata


def project_wheel_metadata(
    source_dir: StrPath,
    isolated: bool = True,
    *,
    runner: SubprocessRunner = pyproject_hooks.quiet_subprocess_runner,
) -> importlib.metadata.PackageMetadata:
    """
    Return the wheel metadata for a project.

    Uses the ``prepare_metadata_for_build_wheel`` hook if available,
    otherwise ``build_wheel``.

    :param source_dir: Project source directory
    :param isolated: Whether or not to run invoke the backend in the current
                     environment or to create an isolated one and invoke it
                     there.
    :param runner: An alternative runner for backend subprocesses
    """

    if isolated:
        with DefaultIsolatedEnv() as env:
            builder = ProjectBuilder.from_isolated_env(
                env,
                source_dir,
                runner=runner,
            )
            env.install(builder.build_system_requires)
            env.install(builder.get_requires_for_build('wheel'))
            return _project_wheel_metadata(builder)
    else:
        builder = ProjectBuilder(
            source_dir,
            runner=runner,
        )
        return _project_wheel_metadata(builder)


_NAME_VALID_RE = re.compile(r'[A-Za-z0-9._-]+')
_NAME_NORMALIZE_RE = re.compile(r'[-_.]+')


def _archive_parts(name: str) -> list[str]:
    """
    Split an archive member name into its meaningful path components.
    """
    return [part for part in name.split('/') if part not in ('', '.')]


def _read_sdist_pkg_info(sdist: StrPath) -> bytes:
    """
    Read ``PKG-INFO`` from the unique top-level directory of an sdist.
    """
    try:
        with tarfile.open(sdist, 'r:*') as archive:
            members = archive.getmembers()
            top_levels: set[str] = set()
            for member in members:
                parts = _archive_parts(member.name)
                if parts:
                    top_levels.add(parts[0])
            if len(top_levels) != 1:
                msg = f'{sdist}: expected a single top-level directory, found {len(top_levels)}'
                raise BuildException(msg)
            (top_level,) = top_levels
            pkg_info = [member for member in members if _archive_parts(member.name) == [top_level, 'PKG-INFO']]
            if len(pkg_info) != 1 or not pkg_info[0].isfile():
                msg = f'{sdist}: expected a single regular file {top_level}/PKG-INFO'
                raise BuildException(msg)
            pkg_info_file = archive.extractfile(pkg_info[0])
            if pkg_info_file is None:  # pragma: no cover
                msg = f'{sdist}: could not read {top_level}/PKG-INFO'
                raise BuildException(msg)
            data = pkg_info_file.read()
    except (OSError, tarfile.TarError) as exc:
        msg = f'{sdist}: could not read sdist: {exc}'
        raise BuildException(msg) from exc
    return data


def _read_wheel_metadata(wheel: StrPath) -> bytes:
    """
    Read ``METADATA`` from the unique top-level ``*.dist-info`` directory of a wheel.
    """
    try:
        with zipfile.ZipFile(wheel) as archive:
            infos = archive.infolist()
            dist_infos: set[str] = set()
            for info in infos:
                parts = _archive_parts(info.filename)
                if parts and parts[0].endswith('.dist-info'):
                    dist_infos.add(parts[0])
            if len(dist_infos) != 1:
                msg = f'{wheel}: expected a single top-level *.dist-info directory, found {len(dist_infos)}'
                raise BuildException(msg)
            (dist_info,) = dist_infos
            metadata = [info for info in infos if _archive_parts(info.filename) == [dist_info, 'METADATA']]
            if len(metadata) != 1 or metadata[0].is_dir():
                msg = f'{wheel}: expected a single regular file {dist_info}/METADATA'
                raise BuildException(msg)
            data = archive.read(metadata[0])
    except (OSError, zipfile.BadZipFile) as exc:
        msg = f'{wheel}: could not read wheel: {exc}'
        raise BuildException(msg) from exc
    return data


def _parse_name_version(data: bytes, source: str) -> tuple[str, str]:
    """
    Extract the ``Name`` and ``Version`` fields from core metadata.

    Each field must appear exactly once and be non-empty.
    """
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError as exc:
        msg = f'{source}: metadata is not valid UTF-8'
        raise BuildException(msg) from exc
    fields: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if not line.strip():
            break  # the header section ends at the first blank line
        if line[0] in ' \t':  # continuation of the previous header
            if current is None:
                msg = f'{source}: invalid metadata: continuation line before any header'
                raise BuildException(msg)
            fields[current][-1] += f' {line.strip()}'
            continue
        key, sep, value = line.partition(':')
        if not sep or not key.strip():
            msg = f'{source}: invalid metadata line: {line!r}'
            raise BuildException(msg)
        current = key.strip().lower()
        fields.setdefault(current, []).append(value.strip())
    names = fields.get('name', [])
    if len(names) != 1 or not names[0]:
        msg = f'{source}: expected a single non-empty Name field'
        raise BuildException(msg)
    versions = fields.get('version', [])
    if len(versions) != 1 or not versions[0]:
        msg = f'{source}: expected a single non-empty Version field'
        raise BuildException(msg)
    return names[0], versions[0]


def _normalized_name(name: str, source: str) -> str:
    if not _NAME_VALID_RE.fullmatch(name):
        msg = f"{source}: invalid Name {name!r}: only ASCII letters, digits, '.', '_' and '-' are allowed"
        raise BuildException(msg)
    return _NAME_NORMALIZE_RE.sub('-', name.lower())


def release_metadata(sdist: StrPath, wheel: StrPath) -> packaging.metadata.RawMetadata:
    """
    Verify that an sdist and a wheel form a matching release pair and return the wheel's metadata.

    The sdist's ``PKG-INFO`` is read from its single top-level directory and the
    wheel's ``METADATA`` from its single top-level ``*.dist-info`` directory; both
    must be unique regular files declaring exactly one non-empty ``Name`` and
    ``Version``. Names are compared normalized (lowercased, with runs of ``-``,
    ``_`` and ``.`` collapsed to a single ``-``) and versions compared verbatim.

    :param sdist: Path to the sdist
    :param wheel: Path to the wheel
    :raises BuildException: if the metadata cannot be read, is invalid, or the pair does not match
    """
    sdist_name, sdist_version = _parse_name_version(_read_sdist_pkg_info(sdist), f'{sdist} (PKG-INFO)')
    wheel_data = _read_wheel_metadata(wheel)
    wheel_name, wheel_version = _parse_name_version(wheel_data, f'{wheel} (METADATA)')
    if _normalized_name(sdist_name, f'{sdist} (PKG-INFO)') != _normalized_name(wheel_name, f'{wheel} (METADATA)'):
        msg = f'Name mismatch between sdist ({sdist_name!r}) and wheel ({wheel_name!r})'
        raise BuildException(msg)
    if sdist_version.strip() != wheel_version.strip():
        msg = f'Version mismatch between sdist ({sdist_version!r}) and wheel ({wheel_version!r})'
        raise BuildException(msg)
    metadata, _ = packaging.metadata.parse_email(wheel_data)
    return metadata


__all__ = [
    'project_wheel_metadata',
    'release_metadata',
]
