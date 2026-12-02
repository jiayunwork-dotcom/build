from __future__ import annotations

import re
import typing

from collections.abc import Iterator, Mapping
from collections.abc import Set as AbstractSet

from ._target_env import TargetEnvironment


if typing.TYPE_CHECKING:
    from packaging.markers import Marker
    from packaging.requirements import Requirement


_WHEEL_FILENAME_REGEX = re.compile(
    r'(?P<distribution>.+)-(?P<version>.+)'
    r'(-(?P<build_tag>.+))?-(?P<python_tag>.+)'
    r'-(?P<abi_tag>.+)-(?P<platform_tag>.+)\.whl'
)


# Keys used to stop on a cycle: a requirement together with the extras active
# when it was reached.
_CycleKey = tuple[str, tuple[str, ...]]


def check_dependency(
    req_string: str,
    ancestral_req_strings: tuple[str, ...] = (),
    parent_extras: AbstractSet[str] = frozenset(),
    python_executable: str | None = None,
) -> Iterator[tuple[str, ...]]:
    """
    Verify that a dependency and all of its dependencies are met.

    When ``python_executable`` is given, the requirements are checked against
    the environment of that Python interpreter instead of the running one.
    The target interpreter is only inspected, never modified, and does not need
    pip, packaging or build installed.

    :param req_string: Requirement string
    :param parent_extras: Extras (eg. "test" in myproject[test])
    :param python_executable: Absolute path of the Python whose environment is
        to be checked; defaults to the running interpreter
    :yields: Unmet dependencies
    """
    import packaging.requirements

    req = packaging.requirements.Requirement(req_string)

    if python_executable is None:
        yield from _check_dependency_in_process(req, ancestral_req_strings, frozenset(parent_extras))
    else:
        yield from _check_dependency_in_target(TargetEnvironment(python_executable), req, frozenset(parent_extras))


def _check_dependency_in_process(
    req: Requirement,
    ancestral_req_strings: tuple[str, ...],
    parent_extras: frozenset[str],
    seen: frozenset[_CycleKey] = frozenset(),
) -> Iterator[tuple[str, ...]]:
    """
    Verify a requirement against the running interpreter.
    """
    from ._compat import importlib

    normalised_req_string = str(req)

    # ``Requirement`` doesn't implement ``__eq__`` so we cannot compare reqs for
    # equality directly but the string representation is stable.
    cycle_key = (normalised_req_string, tuple(sorted(parent_extras)))
    if cycle_key in seen:
        # cyclical dependency, already checked on this chain.
        return

    if not _marker_matches_in_process(req, parent_extras):
        # if the marker conditions are not met, we pretend that the
        # dependency is satisfied.
        return

    try:
        dist = importlib.metadata.distribution(req.name)
    except importlib.metadata.PackageNotFoundError:
        # dependency is not installed in the environment.
        yield (*ancestral_req_strings, normalised_req_string)
    else:
        if req.specifier and not req.specifier.contains(dist.version, prereleases=True):
            # the installed version is incompatible.
            yield (*ancestral_req_strings, normalised_req_string)
        elif dist.requires:
            child_seen = seen | {cycle_key}
            for other_req_string in dist.requires:
                # yields transitive dependencies that are not satisfied.
                yield from _check_dependency_in_process(
                    _parse_requirement(other_req_string),
                    (*ancestral_req_strings, normalised_req_string),
                    frozenset(req.extras),
                    child_seen,
                )


def _marker_matches_in_process(req: Requirement, parent_extras: frozenset[str]) -> bool:
    marker: Marker | None = req.marker
    if marker is None:
        return True
    extras = frozenset(('',)).union(parent_extras)
    # a requirement can have multiple extras but ``evaluate`` can
    # only check one at a time.
    return any(marker.evaluate(environment={'extra': extra}) for extra in extras)


def _check_dependency_in_target(
    target: TargetEnvironment,
    root_requirement: Requirement,
    root_extras: frozenset[str],
) -> Iterator[tuple[str, ...]]:
    """
    Verify a requirement against another interpreter's environment.

    Requirements are expanded breadth-first so that all names needed at a
    given depth are looked up in a single target subprocess.  Each chain keeps
    track of the requirements it has already seen (together with the parent
    extras) to stop on cycles while other chains keep being reported.
    """
    marker_environment = target.marker_environment()

    # Each pending entry is the requirement to check, the chain leading to it,
    # the extras of its parent, and the cycle keys already seen on this chain.
    pending: list[tuple[Requirement, tuple[str, ...], frozenset[str], frozenset[_CycleKey]]] = [
        (root_requirement, (), root_extras, frozenset())
    ]

    while pending:
        active: list[tuple[Requirement, tuple[str, ...], frozenset[str], frozenset[_CycleKey]]] = []
        names: set[str] = set()
        for requirement, ancestors, parent_extras, seen in pending:
            normalised_req_string = str(requirement)
            cycle_key = (normalised_req_string, tuple(sorted(parent_extras)))
            if cycle_key in seen:
                # cyclical dependency, already checked on this chain.
                continue
            if not _marker_matches_in_target(requirement, parent_extras, marker_environment):
                # if the marker conditions are not met, we pretend that the
                # dependency is satisfied.
                continue
            active.append((requirement, ancestors, parent_extras, seen | {cycle_key}))
            names.add(requirement.name)

        pending = []
        if not names:
            continue

        installed = target.lookup(frozenset(names))
        for requirement, ancestors, _parent_extras, seen in active:
            normalised_req_string = str(requirement)
            chain = (*ancestors, normalised_req_string)
            distribution = installed[requirement.name]
            if distribution is None:
                # dependency is not installed in the target environment.
                yield chain
                continue
            if requirement.specifier and not requirement.specifier.contains(distribution.version, prereleases=True):
                # the installed version is incompatible.
                yield chain
                continue
            for child_req_string in distribution.requires:
                pending.append(
                    (
                        _parse_requirement(child_req_string),
                        chain,
                        frozenset(requirement.extras),
                        seen,
                    )
                )


def _marker_matches_in_target(
    requirement: Requirement,
    parent_extras: frozenset[str],
    marker_environment: Mapping[str, str],
) -> bool:
    marker: Marker | None = requirement.marker
    if marker is None:
        return True
    extras = frozenset(('',)).union(parent_extras)
    # a requirement can have multiple extras but ``evaluate`` can
    # only check one at a time.
    return any(marker.evaluate(environment={**marker_environment, 'extra': extra}) for extra in extras)


def _parse_requirement(req_string: str) -> Requirement:
    import packaging.requirements

    return packaging.requirements.Requirement(req_string)


def parse_wheel_filename(filename: str) -> re.Match[str] | None:
    return _WHEEL_FILENAME_REGEX.match(filename)
