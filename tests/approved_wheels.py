# SPDX-License-Identifier: MIT
from __future__ import annotations

import hashlib
import json
import textwrap
import zipfile

from pathlib import Path


WHEEL = 'Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n'


def write_wheel(
    directory: Path,
    name: str,
    version: str,
    *,
    requires: tuple[str, ...] = (),
    tag: str = 'py3-none-any',
    filename: str | None = None,
    metadata_extra: str = '',
) -> Path:
    """Create a minimal, valid wheel file in ``directory`` and return its path."""
    filename = filename or f'{name.replace("-", "_")}-{version}-{tag}.whl'
    dist_info = f'{name}-{version}.dist-info'
    metadata = f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n'
    for requirement in requires:
        metadata += f'Requires-Dist: {requirement}\n'
    metadata += metadata_extra
    path = directory / filename
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr(f'{dist_info}/METADATA', metadata)
        archive.writestr(f'{dist_info}/WHEEL', WHEEL)
        archive.writestr(f'{dist_info}/RECORD', '')
        archive.writestr(f'{name}/__init__.py', '')
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_manifest(directory: Path, wheels: list[Path], *, name: str = 'manifest.json') -> Path:
    data = {wheel.name: sha256(wheel) for wheel in wheels}
    manifest = directory / name
    manifest.write_text(json.dumps(data), encoding='utf-8')
    return manifest


def dedent(text: str) -> str:
    return textwrap.dedent(text).strip()


__all__ = ['dedent', 'sha256', 'write_manifest', 'write_wheel']
