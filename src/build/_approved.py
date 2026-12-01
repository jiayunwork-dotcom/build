# SPDX-License-Identifier: MIT

"""
Support for installing build requirements only from an explicitly approved set of wheels.

An *approved wheels manifest* is a JSON object mapping wheel file names (without any
path component) to the lowercase hexadecimal SHA-256 digest of the file. The manifest
is validated and every referenced file is read once into a private snapshot directory,
so later changes to the source directory or the manifest cannot influence an
installation.

The resolver only ever selects wheels from that snapshot. Direct and transitive
requirements are resolved against the snapshot, honouring version specifiers, extras
and environment markers; URL and path requirements are rejected.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, NoReturn, Union

import packaging.markers
import packaging.metadata
import packaging.requirements
import packaging.specifiers
import packaging.tags
import packaging.utils
import packaging.version

from ._exceptions import BuildException
from ._types import StrPath


HASH_RE = re.compile(r'[0-9a-f]{64}\Z')
_PATH_SEPARATORS = ('/', '\\')
_DIST_INFO_SUFFIX = '.dist-info'


class _DuplicateKeyError(ValueError):
    pass


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            msg = f'duplicate wheel name {key!r}'
            raise _DuplicateKeyError(msg)
        result[key] = value
    return result


def canonicalize_name(name: str) -> str:
    """Normalize a distribution name for comparisons."""
    return str(packaging.utils.canonicalize_name(name))


def _archive_parts(name: str) -> list[str]:
    return [part for part in name.split('/') if part not in ('', '.')]


def _read_wheel_requires(path: str) -> tuple[str, ...]:
    """
    Read the ``Requires-Dist`` entries of a wheel.

    Wheels without readable core metadata are treated as having no dependencies.
    A readable but malformed ``Requires-Dist`` entry is an error.
    """
    metadata = _read_wheel_metadata_file(path)
    if metadata is None:
        return ()

    try:
        parsed, _ = packaging.metadata.parse_email(metadata)
    except Exception:  # noqa: BLE001 - packaging may raise several exception types
        return ()

    requires = parsed.get('requires_dist') or []
    _check_requires_dist(path, requires)
    return tuple(requires)


def _read_wheel_metadata_file(path: str) -> bytes | None:
    """Return the ``METADATA`` contents of a wheel, or None if it cannot be read."""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            dist_infos = {
                parts[0] for info in infos if (parts := _archive_parts(info.filename)) and parts[0].endswith(_DIST_INFO_SUFFIX)
            }
            if len(dist_infos) != 1:
                return None
            (dist_info,) = dist_infos
            metadata = [info for info in infos if _archive_parts(info.filename) == [dist_info, 'METADATA']]
            if len(metadata) != 1 or metadata[0].is_dir():
                return None
            return archive.read(metadata[0])
    except (OSError, zipfile.BadZipFile):
        return None


def _check_requires_dist(path: str, requires: Sequence[object]) -> None:
    for requirement in requires:
        if not isinstance(requirement, str):
            msg = f'{path}: invalid Requires-Dist metadata'
            raise BuildException(msg)
        try:
            packaging.requirements.Requirement(requirement)
        except packaging.requirements.InvalidRequirement as exc:
            msg = f'{path}: invalid Requires-Dist {requirement!r}: {exc}'
            raise BuildException(msg) from exc


@dataclasses.dataclass(frozen=True)
class ApprovedWheel:
    """A verified wheel from an approved wheels manifest."""

    filename: str
    path: str
    name: str
    version: packaging.version.Version
    tags: frozenset[packaging.tags.Tag]
    sha256: str


def _parse_wheel_filename(
    filename: str,
) -> tuple[str, packaging.version.Version, frozenset[packaging.tags.Tag]] | None:
    try:
        name, version, _build, tags = packaging.utils.parse_wheel_filename(filename)
    except (packaging.utils.InvalidWheelFilename, packaging.version.InvalidVersion):
        return None
    return str(name), packaging.version.Version(str(version)), frozenset(tags)


class ApprovedWheels:
    """
    A validated and snapshotted set of approved wheels.

    Instances are created with :meth:`load`. When the instance was created from a
    manifest path by an environment, the environment closes it; an instance passed in
    by the caller is never closed by the environment.
    """

    def __init__(self, directory: str, wheels: Mapping[str, Sequence[ApprovedWheel]]) -> None:
        self._directory = directory
        self._wheels = {name: tuple(candidates) for name, candidates in wheels.items()}
        self._requires: dict[str, tuple[str, ...]] = {}
        self._closed = False

    @property
    def directory(self) -> str:
        """The private directory holding the verified wheel bytes."""
        return self._directory

    def wheels_for(self, name: str) -> tuple[ApprovedWheel, ...]:
        """Return the wheels provided for a normalized distribution name."""
        return self._wheels.get(name, ())

    def requires_dist(self, wheel: ApprovedWheel) -> tuple[str, ...]:
        """Return the ``Requires-Dist`` entries of a wheel, read from the snapshot."""
        try:
            return self._requires[wheel.filename]
        except KeyError:
            requires = _read_wheel_requires(wheel.path)
            self._requires[wheel.filename] = requires
            return requires

    def close(self) -> None:
        """Remove the snapshot directory."""
        if not self._closed:
            self._closed = True
            shutil.rmtree(self._directory, ignore_errors=True)

    def __enter__(self) -> ApprovedWheels:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    @classmethod
    def load(cls, manifest: StrPath) -> ApprovedWheels:
        """
        Read, validate and snapshot an approved wheels manifest.

        :param manifest: Path to the JSON manifest
        :raises BuildException: if the manifest or one of the referenced files is invalid
        """
        manifest_path = os.path.abspath(os.fspath(manifest))
        manifest_dir = os.path.dirname(manifest_path)
        try:
            with open(manifest_path, 'rb') as file:
                data = json.loads(file.read().decode('utf-8'), object_pairs_hook=_unique_object)
        except _DuplicateKeyError as exc:
            msg = f'{manifest_path}: {exc}'
            raise BuildException(msg) from exc
        except (OSError, UnicodeDecodeError) as exc:
            msg = f'{manifest_path}: could not read approved wheels manifest: {exc}'
            raise BuildException(msg) from exc
        except json.JSONDecodeError as exc:
            msg = f'{manifest_path}: invalid approved wheels manifest: {exc}'
            raise BuildException(msg) from exc

        if not isinstance(data, dict):
            msg = f'{manifest_path}: the approved wheels manifest must be a JSON object'
            raise BuildException(msg)

        for filename, digest in data.items():
            _validate_entry(manifest_path, filename, digest)

        directory = tempfile.mkdtemp(prefix='build-approved-wheels-')
        try:
            wheels: dict[str, list[ApprovedWheel]] = {}
            for filename, digest in data.items():
                source = os.path.join(manifest_dir, filename)
                target = os.path.join(directory, filename)
                actual = _copy_verified(source, target, digest)
                parsed = _parse_wheel_filename(filename)
                if parsed is None:
                    _invalid_wheel_name(source, filename)
                name, version, tags = parsed
                wheels.setdefault(name, []).append(
                    ApprovedWheel(
                        filename=filename,
                        path=target,
                        name=name,
                        version=version,
                        tags=tags,
                        sha256=actual,
                    )
                )
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise

        return cls(directory, wheels)


def _invalid_wheel_name(source: str, filename: str) -> NoReturn:
    msg = f'{source}: {filename!r} is not a valid wheel file name'
    raise BuildException(msg)


def _validate_entry(manifest_path: str, filename: object, digest: object) -> None:
    if not isinstance(filename, str):
        msg = f'{manifest_path}: wheel names must be strings, got {filename!r}'
        raise BuildException(msg)
    if not filename or not filename.endswith('.whl'):
        msg = f'{manifest_path}: {filename!r} is not a .whl file name'
        raise BuildException(msg)
    if (
        any(separator in filename for separator in _PATH_SEPARATORS)
        or '\x00' in filename
        or os.path.basename(filename) != filename
        or os.path.splitdrive(filename)[0]
    ):
        msg = f'{manifest_path}: {filename!r} must be a plain file name without path separators'
        raise BuildException(msg)
    if not isinstance(digest, str) or HASH_RE.match(digest) is None:
        msg = f'{manifest_path}: {filename!r} must map to a lowercase 64-character hexadecimal SHA-256 digest'
        raise BuildException(msg)


def _copy_verified(source: str, target: str, expected: str) -> str:
    """
    Copy ``source`` to ``target``, rejecting non-regular files and digest mismatches.

    The bytes that are hashed are exactly the bytes written to the snapshot.
    """
    try:
        st = os.lstat(source)
    except OSError as exc:
        msg = f'{source}: approved wheel is missing or inaccessible: {exc}'
        raise BuildException(msg) from exc
    if not stat.S_ISREG(st.st_mode):
        msg = f'{source}: approved wheel must be a regular file, not a symlink or special file'
        raise BuildException(msg)

    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(source, flags)
    except OSError as exc:
        msg = f'{source}: approved wheel must be a regular file: {exc}'
        raise BuildException(msg) from exc

    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, 'rb') as source_file:
            _check_regular(source_file, source)
            with open(target, 'wb') as target_file:
                while True:
                    chunk = source_file.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                    target_file.write(chunk)
    except BaseException:
        with _suppress_os_error():
            os.unlink(target)
        raise

    actual = digest.hexdigest()
    if actual != expected:
        with _suppress_os_error():
            os.unlink(target)
        msg = f'{source}: SHA-256 digest mismatch (manifest says {expected}, file has {actual})'
        raise BuildException(msg)
    return actual


def _check_regular(source_file: Any, source: str) -> None:
    if not stat.S_ISREG(os.fstat(source_file.fileno()).st_mode):
        msg = f'{source}: approved wheel must be a regular file'
        raise BuildException(msg)


class _suppress_os_error:
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return isinstance(exc, OSError)


def marker_applies(marker: packaging.markers.Marker | None, extras: Collection[str] = ()) -> bool:
    """Return whether ``marker`` applies for at least one of ``extras`` (or no extra)."""
    if marker is None:
        return True
    default_environment = packaging.markers.default_environment()
    return any(
        marker.evaluate({**dict(default_environment), 'extra': extra})  # type: ignore[arg-type]
        for extra in {'', *extras}
    )


def _parse_requirement(requirement: str) -> packaging.requirements.Requirement:
    try:
        return packaging.requirements.Requirement(requirement)
    except packaging.requirements.InvalidRequirement as exc:
        msg = f'invalid requirement {requirement!r}: {exc}'
        raise BuildException(msg) from exc


@dataclasses.dataclass(frozen=True)
class _Candidate:
    name: str
    version: packaging.version.Version
    wheel: ApprovedWheel | None
    requires: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Resolution:
    """The result of resolving requirements against an approved wheels manifest."""

    wheels: tuple[ApprovedWheel, ...]
    installed: Mapping[str, str]


_Pending = list[tuple[str, frozenset[str]]]
_Selection = dict[str, _Candidate]
_Extras = dict[str, frozenset[str]]
_Processed = dict[str, frozenset[frozenset[str]]]
_Solution = tuple[_Selection, _Extras]


class _Resolver:
    def __init__(
        self,
        available: ApprovedWheels,
        installed: Mapping[str, str],
        installed_requires: Mapping[str, Sequence[str]],
        supported_tags: Collection[packaging.tags.Tag],
    ) -> None:
        self._available = available
        self._installed = dict(installed)
        self._installed_requires = installed_requires
        self._tag_priority = {tag: index for index, tag in enumerate(supported_tags)}
        self._failures: list[str] = []

    def resolve(self, requirements: Iterable[str]) -> Resolution:
        requested = list(requirements)
        pending: _Pending = [(requirement, frozenset()) for requirement in requested]
        result = self._solve(pending, {}, {}, {})
        if result is None:
            raise self._no_solution(requested)
        selection, _extras = result
        wheels: list[ApprovedWheel] = [
            candidate.wheel for _name, candidate in sorted(selection.items()) if candidate.wheel is not None
        ]
        installed = dict(self._installed)
        for name, candidate in selection.items():
            installed[name] = str(candidate.version)
        return Resolution(wheels=tuple(wheels), installed=installed)

    def _no_solution(self, requirements: Iterable[str]) -> BuildException:
        reasons = list(dict.fromkeys(self._failures))
        if reasons:
            return BuildException('cannot satisfy requirements from approved wheels: ' + '; '.join(reasons))
        requested = ', '.join(str(requirement) for requirement in requirements)
        return BuildException(f'cannot satisfy requirements from approved wheels: {requested}')

    def _record(self, message: str) -> None:
        if message not in self._failures:
            self._failures.append(message)

    def _candidates(self, name: str, specifier: packaging.specifiers.SpecifierSet) -> list[_Candidate]:
        installed_version = self._installed.get(name)
        if installed_version is not None:
            try:
                version = packaging.version.Version(installed_version)
            except packaging.version.InvalidVersion:
                self._record(f'{name}: installed version {installed_version!r} is invalid')
                return []
            if specifier.contains(version, prereleases=True):
                return [
                    _Candidate(
                        name=name,
                        version=version,
                        wheel=None,
                        requires=tuple(self._installed_requires.get(name, ())),
                    )
                ]
            self._record(
                f'{name}: installed version {installed_version} does not satisfy {specifier or "any version"}; '
                'existing wheels are never replaced'
            )
            return []

        approved = self._available.wheels_for(name)
        candidates = [
            wheel
            for wheel in approved
            if wheel.tags & self._tag_priority.keys() and specifier.contains(wheel.version, prereleases=True)
        ]
        if not candidates:
            available_versions = sorted({str(wheel.version) for wheel in approved})
            detail = f' (approved versions: {", ".join(available_versions)})' if available_versions else ''
            self._record(f'{name}: no approved wheel satisfies {specifier or "any version"}{detail}')
            return []
        candidates.sort(
            key=lambda wheel: (
                wheel.version,
                -min(self._tag_priority[tag] for tag in wheel.tags),
                wheel.filename,
            ),
            reverse=True,
        )
        return [
            _Candidate(
                name=name,
                version=wheel.version,
                wheel=wheel,
                requires=self._available.requires_dist(wheel),
            )
            for wheel in candidates
        ]

    def _solve(self, pending: _Pending, selection: _Selection, extras: _Extras, processed: _Processed) -> _Solution | None:
        if not pending:
            return selection, extras

        requirement_string, parent_extras = pending[0]
        rest = pending[1:]

        requirement = _parse_requirement(requirement_string)
        if not marker_applies(requirement.marker, parent_extras):
            return self._solve(rest, selection, extras, processed)

        if requirement.url is not None:
            msg = f'URL and path requirements are not allowed with approved wheels: {requirement_string!r}'
            raise BuildException(msg)

        name = canonicalize_name(requirement.name)
        candidate = selection.get(name)

        if candidate is not None:
            if not requirement.specifier.contains(candidate.version, prereleases=True):
                self._record(f'{name}: selected version {candidate.version} does not satisfy {requirement.specifier}')
                return None
            return self._expand(rest, selection, extras, processed, name, candidate, requirement.extras)

        for option in self._candidates(name, requirement.specifier):
            chosen = {**selection, name: option}
            chosen_extras = {**extras, name: frozenset(requirement.extras)}
            result = self._expand(rest, chosen, chosen_extras, processed, name, option, requirement.extras)
            if result is not None:
                return result
        return None

    def _expand(
        self,
        pending: _Pending,
        selection: _Selection,
        extras: _Extras,
        processed: _Processed,
        name: str,
        candidate: _Candidate,
        requested_extras: Collection[str],
    ) -> _Solution | None:
        active = extras.get(name, frozenset()) | frozenset(requested_extras)
        done = processed.get(name, frozenset())
        if frozenset(active) in done:
            return self._solve(pending, selection, {**extras, name: active}, processed)

        new_pending = list(pending)
        for requirement_string in candidate.requires:
            if marker_applies(_parse_requirement(requirement_string).marker, active):
                new_pending.append((requirement_string, frozenset(active)))

        return self._solve(
            new_pending,
            selection,
            {**extras, name: active},
            {**processed, name: done | {frozenset(active)}},
        )


def resolve(
    requirements: Iterable[str],
    available: ApprovedWheels,
    installed: Mapping[str, str] | None = None,
    installed_requires: Mapping[str, Sequence[str]] | None = None,
    supported_tags: Collection[packaging.tags.Tag] | None = None,
) -> Resolution:
    """
    Resolve requirements against an approved wheels manifest.

    :param requirements: PEP 508 requirement strings
    :param available: The approved wheels snapshot
    :param installed: Normalized names to versions already installed in the environment
    :param installed_requires: ``Requires-Dist`` metadata of installed distributions
    :param supported_tags: Tags compatible with the build environment
    :raises BuildException: if a requirement cannot be satisfied without replacing an installed wheel
    """
    requirements = list(requirements)
    tags: list[packaging.tags.Tag] = list(supported_tags) if supported_tags is not None else list(packaging.tags.sys_tags())
    return _Resolver(
        available=available,
        installed=installed or {},
        installed_requires=installed_requires or {},
        supported_tags=tags,
    ).resolve(requirements)


ApprovedWheelsSource = Union[StrPath, ApprovedWheels, None]


__all__ = ['ApprovedWheel', 'ApprovedWheels', 'ApprovedWheelsSource', 'Resolution', 'resolve']
