# SPDX-FileCopyrightText: 2026 PixelC3 contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read JASC, GIMP, and plain hex palettes as sRGB colors."""
from pathlib import Path
import re

import numpy as np

_MAX_BYTES = 256 * 1024
_HEX = re.compile(r'#?([0-9a-fA-F]{6})')
_DECIMAL = re.compile(r'[+-]?[0-9]+')


def _rgb(line, number, allow_name=False):
    fields = line.split(maxsplit=3)
    if allow_name:
        fields = fields[:3]
    error = f'Expected three RGB integers from 0 to 255 on line {number}'
    if len(fields) != 3 or not all(_DECIMAL.fullmatch(field) for field in fields):
        raise ValueError(error)
    try:
        color = tuple(map(int, fields))
    except ValueError:
        raise ValueError(error) from None
    if min(color) < 0 or max(color) > 255:
        raise ValueError(error)
    return color


def _hex_rgb(line, number):
    match = _HEX.fullmatch(line)
    if not match:
        raise ValueError(f'Expected a six-digit RGB hex color on line {number}')
    return tuple(bytes.fromhex(match[1]))


def load_palette(path):
    """Return up to 256 distinct colors in first-occurrence order."""
    path = Path(path)
    extension = path.suffix.lower()
    if extension not in {'.pal', '.gpl', '.hex'}:
        raise ValueError('Choose a JASC .pal, GIMP .gpl, or RGB .hex file')
    with path.open('rb') as stream:
        contents = stream.read(_MAX_BYTES + 1)
    if len(contents) > _MAX_BYTES:
        raise ValueError('Palette file exceeds the 256 KiB limit')
    try:
        text = contents.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('Palette file must contain plain UTF-8 text') from None
    lines = [(number, line.strip()) for number, line in enumerate(text.splitlines(), 1) if line.strip()]
    if extension == '.pal':
        header = [line for _, line in lines[:3]]
        if len(header) < 3 or header[:2] != ['JASC-PAL', '0100']:
            raise ValueError('Expected a JASC-PAL 0100 header and color count')
        count = header[2].lstrip('0') or '0'
        if count != str(len(lines) - 3):
            raise ValueError('JASC-PAL color count does not match the number of color rows')
        colors = (_rgb(line, number) for number, line in lines[3:])
    elif extension == '.gpl':
        if not lines or lines[0][1] != 'GIMP Palette':
            raise ValueError('Expected a GIMP Palette header')
        colors = (_rgb(line, number, allow_name=True) for number, line in lines[1:]
                  if not line.startswith(('#', 'Name:', 'Columns:')))
    else:
        colors = (_hex_rgb(line, number) for number, line in lines)

    distinct = dict.fromkeys(colors)
    if not distinct:
        raise ValueError('Palette file contains no colors')
    if len(distinct) > 256:
        raise ValueError('Palette must contain at most 256 distinct colors')
    return np.array(list(distinct), dtype=np.float32) / 255
