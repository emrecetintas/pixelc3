# SPDX-FileCopyrightText: 2026 PixelC3 contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the README's sampling comparison with Blender and PixelC3."""
from dataclasses import replace
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pixel4ever import core


def comparison():
    width, height = 288, 224
    x, y = np.meshgrid(np.arange(width) + .5, np.arange(height) + .5)
    # Fine diagonal stripes expose aliasing, including at fractional angles.
    stripe = ((x + .68 * y) % 5.5) < 2.25
    image = np.ones((height, width, 4), np.float32)
    image[..., :3] = [.09, .16, .23] + (y / height)[..., None] * [.07, .10, .11]
    image[..., :3] += stripe[..., None] * [.19, .21, .22]

    pole = (abs(x - 144) < 7) & (y > 128) & (y < 208)
    image[pole, :3] = [.14, .18, .24]
    image[pole & (x < 143), :3] = [.55, .60, .62]
    diamond = abs(x - 144) + abs(y - 105)
    image[diamond < 80, :3] = [.07, .09, .12]
    image[diamond < 73, :3] = [1, .68, .28]
    image[diamond < 66, :3] = [.97, .47, .18]
    mark = (abs(x - 144) < 8) & (y > 69) & (y < 111)
    dot = (x - 144) ** 2 + (y - 128) ** 2 < 8 ** 2
    image[mark | dot, :3] = [.07, .09, .12]

    settings = core.Settings(pixel_count=28, output_size='SOURCE')
    area = core.process(image, replace(settings, downscale='AREA')).pixels
    cluster = core.process(image, replace(settings, downscale='CLUSTER')).pixels
    gap = np.empty((height, 8, 4), np.float32)
    gap[:] = [.07, .09, .12, 1]
    return np.concatenate((image, gap, area, gap, cluster), axis=1)


def main():
    import bpy
    from pixel4ever import addon

    pixels = comparison()
    height, width = pixels.shape[:2]
    image = addon.write_image(core.Result(pixels, None, (width, height)), 'PixelC3 Sampling', pack=False)
    try:
        image.file_format = 'PNG'
        image.filepath_raw = str(ROOT / 'examples' / 'sampling.png')
        image.save()
    finally:
        bpy.data.images.remove(image)


if __name__ == '__main__':
    main()
