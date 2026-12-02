from __future__ import annotations

import json
import os
import subprocess
import typing

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypedDict, cast

from ._exceptions import BuildException
from ._types import StrPath


class _ProbeEntry(TypedDict):
    installed: bool
    version: str | None
    requires: list[str] | None
    error: str | None


class _ProbePayload(TypedDict):
    environment: dict[str, str]
    results: dict[str, _ProbeEntry]


# Stdlib-only probe executed inside the target interpreter.  It must not import
# packaging, pip or build, because the target environment is allowed to lack
# all of them, and it must not write anything into that environment.
_PROBE_SCRIPT = """
import json
import os
import platform
import sys
from importlib import metadata


def format_full_version(info):
    version = f"{info.major}.{info.minor}.{info.micro}"
    kind = info.releaselevel
    if kind != "final":
        version += kind[0] + str(info.serial)
    return version


payload = json.load(sys.stdin)

environment = {
    "implementation_name": sys.implementation.name,
    "implementation_version": format_full_version(sys.implementation.version),
    "os_name": os.name,
    "platform_machine": platform.machine(),
    "platform_release": platform.release(),
    "platform_system": platform.system(),
    "platform_version": platform.version(),
    "python_full_version": platform.python_version(),
    "platform_python_implementation": platform.python_implementation(),
    "python_version": ".".join(platform.python_version_tuple()[:2]),
    "sys_platform": sys.platform,
}

results = {}
for name in payload["names"]:
    entry = {"installed": False, "version": None, "requires": None, "error": None}
    try:
        distribution = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        pass
    except Exception as exception:
        entry["error"] = f"{type(exception).__name__}: {exception}"
    else:
        entry["installed"] = True
        entry["version"] = distribution.version
        entry["requires"] = list(distribution.requires or [])
    results[name] = entry

print(json.dumps({"environment": environment, "results": results}))
"""


@dataclass(frozen=True)
class _InstalledDistribution:
    """The subset of target distribution metadata needed for the check."""

    name: str
    version: str
    requires: tuple[str, ...]


class TargetEnvironment:
    """
    Read-only view of the packages installed in another Python environment.

    Metadata is collected with a stdlib-only subprocess, so the target
    interpreter does not need pip, packaging or build installed and nothing is
    written to it during a check.  Every lookup goes back to the interpreter,
    which means packages installed after the :class:`TargetEnvironment` was
    created are taken into account.
    """

    def __init__(self, python_executable: StrPath) -> None:
        self._python_executable = os.fspath(python_executable)

    @property
    def python_executable(self) -> str:
        """The target Python executable."""
        return self._python_executable

    def marker_environment(self) -> Mapping[str, str]:
        """The marker variables of the target Python, as packaging would report them."""
        return cast(_ProbePayload, self._probe(()))['environment']

    def lookup(self, names: frozenset[str]) -> dict[str, _InstalledDistribution | None]:
        """
        Return the first matching distribution for every canonicalised name.

        A value of ``None`` means that no distribution with that name is
        installed in the target environment.
        """
        probe = cast(_ProbePayload, self._probe(tuple(sorted(names))))
        looked_up: dict[str, _InstalledDistribution | None] = {}
        for name, entry in probe['results'].items():
            error = entry['error']
            if error is not None:
                msg = f'Could not read the metadata of {name!r} in {self._python_executable}: {error}'
                raise BuildException(msg)
            if not entry['installed']:
                looked_up[name] = None
            else:
                version = entry['version']
                requires = entry['requires']
                # an installed distribution always carries a version and a (possibly empty) requires list
                if version is None or requires is None:
                    msg = f'Could not read the metadata of {name!r} in {self._python_executable}: incomplete entry'
                    raise BuildException(msg)
                looked_up[name] = _InstalledDistribution(
                    name=name,
                    version=version,
                    requires=tuple(requires),
                )
        return looked_up

    def _probe(self, names: tuple[str, ...]) -> typing.Any:
        payload = json.dumps({'names': list(names)})
        try:
            completed = subprocess.run(
                [self._python_executable, '-IB', '-c', _PROBE_SCRIPT],
                input=payload,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exception:
            msg = f'Could not run the target Python {self._python_executable!r}: {exception}'
            raise BuildException(msg) from exception

        if completed.returncode != 0:
            stderr = completed.stderr.strip() or 'no error output'
            msg = (
                f'The target Python {self._python_executable!r} exited with status {completed.returncode} '
                f'while checking dependencies: {stderr}'
            )
            raise BuildException(msg)
        try:
            return json.loads(completed.stdout)
        except json.JSONDecodeError as exception:
            msg = f'Could not read the dependency check results from {self._python_executable!r}: {exception}'
            raise BuildException(msg) from exception
