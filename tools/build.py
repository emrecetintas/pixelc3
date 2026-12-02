#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 PixelC3 contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Blender install archives and an optional source archive."""
import argparse
from pathlib import Path
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'pixel4ever'
DESTINATION = ROOT / 'dist'
MANIFEST = SOURCE / 'blender_manifest.toml'
MODULES = (
    '__init__.py', 'addon.py', 'batch.py', 'core.py', 'jobs.py', 'palette_files.py', 'palettes.py',
    'presets.py', 'processing.py', 'ui.py', 'worker.py',
)
DOCUMENTATION = (
    'README.md', 'LICENSE', 'NOTICE', 'CHANGELOG.md', 'CONTRIBUTING.md',
    'docs/PALETTE_REFERENCES.md', 'examples/source.png', 'examples/pixelc3.png', 'examples/sampling.png',
)


def build_source(version):
    name = f'pixelc3-{version}'
    target = DESTINATION / f'{name}-source.zip'
    files = [MANIFEST, *(SOURCE / filename for filename in MODULES),
             *(ROOT / filename for filename in DOCUMENTATION), ROOT / '.gitignore',
             *sorted(ROOT.glob('.github/workflows/*.yml')), *sorted(ROOT.glob('tests/*.py')),
             *sorted(ROOT.glob('tools/*.py'))]
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, f'{name}/{path.relative_to(ROOT).as_posix()}')
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
    print(target)


def main(include_source=False):
    DESTINATION.mkdir(exist_ok=True)
    with MANIFEST.open('rb') as stream:
        version = tomllib.load(stream)['version']
    for mode in ('extension', 'legacy'):
        target = DESTINATION / f'pixelc3-{version}-{mode}.zip'
        package_dir = '' if mode == 'extension' else 'pixel4ever/'
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            for filename in MODULES:
                archive.write(SOURCE / filename, package_dir + filename)
            if mode == 'extension':
                archive.write(MANIFEST, MANIFEST.name)
            for filename in DOCUMENTATION:
                archive.write(ROOT / filename, package_dir + filename)
        with zipfile.ZipFile(target) as archive:
            assert archive.testzip() is None
        print(target)
    if include_source:
        build_source(version)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', action='store_true', help='Also build the release source ZIP')
    main(include_source=parser.parse_args().source)
