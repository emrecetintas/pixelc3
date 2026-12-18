# SPDX-FileCopyrightText: 2026 PixelC3 contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Numerical and worker regression tests for Python with NumPy installed."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

from pixel4ever import core, palette_files, palettes, processing, worker


class PaletteFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='pixelc3-palettes-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def load(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return palette_files.load_palette(path)

    def test_palette_formats_preserve_rgb_and_first_occurrence_order(self):
        files = {
            'test.PAL': b'\xef\xbb\xbfJASC-PAL\r\n0100\r\n3\r\n255 8 0\r\n0 10 255\r\n255 8 0\r\n',
            'test.gpl': 'GIMP Palette\nName: Démo\nColumns: 4\n#Colors: 3\n\n255 8 0 Rouge\n0\t10\t255\n255 8 0\n'.encode(),
            'legacy.gpl': b'GIMP Palette\n# Original GIMP format\n255 8 0\n0 10 255\n255 8 0\n',
            'test.hex': b'ff0800\n #000aFF \n\nFF0800',
        }
        for name, data in files.items():
            with self.subTest(name=name):
                colors = self.load(name, data)
                np.testing.assert_array_equal(np.rint(colors * 255), [[255, 8, 0], [0, 10, 255]])
                swatch = core.palette_swatch(colors)
                np.testing.assert_array_equal(swatch[0, :2, :3], colors)
                np.testing.assert_array_equal(core.palette_from_image(swatch)[::-1], colors)

    def test_invalid_palettes_fail_with_actionable_errors(self):
        cases = [
            ('bad.pal', b'RIFF binary', 'JASC-PAL 0100 header'),
            ('bad.pal', b'JASC-PAL\n0100\n2\n0 1 2', 'color count'),
            ('bad.gpl', b'GIMP Palette\n# Extra line\n256 0 0 Red', 'line 3'),
            ('bad.hex', b'000000\n#abc', 'line 2'),
            ('bad.hex', b'\xff', 'UTF-8'),
            ('bad.hex', b'\n', 'no colors'),
            ('bad.hex', b' ' * (256 * 1024 + 1), '256 KiB'),
            ('bad.txt', b'ff0000', 'Choose a JASC'),
        ]
        for name, data, error in cases:
            with self.subTest(name=name, error=error):
                with self.assertRaisesRegex(ValueError, error):
                    self.load(name, data)

    def test_palette_color_limit_counts_distinct_values(self):
        colors = b'\n'.join(f'{color:06x}'.encode() for color in range(256))
        self.assertEqual(self.load('limit.hex', colors + b'\n000000').shape, (256, 3))
        with self.assertRaisesRegex(ValueError, '256 distinct colors'):
            self.load('limit.hex', colors + b'\n000100')


class ProcessingTests(unittest.TestCase):
    def setUp(self):
        processing.clear()
        self.image = np.ones((32, 32, 4), np.float32)
        self.image[..., :3] = .25
        self.palette = np.array([[[0, 0, 0, 1], [1, 1, 1, 1]]], np.float32)
        self.config = core.Settings(pixel_count=32, output_size='PIXELS', quantize='PALETTE',
                                    palette_preset='CUSTOM_PALETTE', dither='BAYER',
                                    dither_method='QUANTIZATION', strength=1)

    def test_area_uses_fractional_overlap_on_both_axes(self):
        image = np.ones((3, 3, 4), np.float32)
        image[..., :3] = np.eye(3)[..., None]
        config = core.Settings(pixel_count=2, downscale='AREA', output_size='PIXELS')
        result = core.process(image, config)
        np.testing.assert_allclose(result.pixels[..., 0], [[5 / 9, 1 / 9], [1 / 9, 5 / 9]])
        np.testing.assert_array_equal(result.pixels[..., 3], 1)

    def test_area_preserves_straight_color_and_cutout_precedes_palette_training(self):
        image = np.array([[[1, 0, 0, 1], [0, 0, 1, 0], [0, 0, 1, 0], [0, 1, 0, .25]]], np.float32)
        config = core.Settings(separate_xy=True, pixel_x=2, pixel_y=1, downscale='AREA', output_size='PIXELS')
        soft = core.process(image, config)
        np.testing.assert_array_equal(soft.pixels, [[[1, 0, 0, .5], [0, 1, 0, .125]]])
        cutout = core.process(image, replace(config, alpha_threshold=.5, quantize='GENERATE'))
        np.testing.assert_array_equal(cutout.palette, [[1, 0, 0]])
        np.testing.assert_array_equal(cutout.pixels, [[[1, 0, 0, 1], [0, 0, 0, 0]]])

    def test_cluster_picks_the_dominant_group_even_when_the_center_is_different(self):
        image = np.array([[[1, 0, 0, 1], [.8, 0, 0, 1], [0, 0, 1, 1],
                           [1, 0, 0, 1], [0, 1, 0, 1]]], np.float32)
        config = core.Settings(pixel_count=1, separate_xy=True, pixel_x=1, pixel_y=1,
                               output_size='PIXELS', downscale='CLUSTER')
        result = core.process(image, config)
        np.testing.assert_allclose(result.pixels, [[[2.8 / 3, 0, 0, 1]]])

    def test_cluster_weights_fractional_overlap_and_alpha_before_cutout(self):
        image = np.array([[[1, 0, 0, .2], [1, 0, 0, .2], [0, 1, 0, 1],
                           [1, 0, 1, 0], [0, 0, 1, .75]]], np.float32)
        config = core.Settings(separate_xy=True, pixel_x=2, pixel_y=1, output_size='PIXELS', downscale='CLUSTER')
        soft = core.process(image, config)
        np.testing.assert_allclose(soft.pixels, [[[0, 1, 0, .36], [0, 0, 1, .5]]])
        cutout = core.process(image, replace(config, alpha_threshold=.5))
        np.testing.assert_array_equal(cutout.pixels, [[[0, 0, 0, 0], [0, 0, 1, 1]]])

    def test_large_cluster_cells_preserve_exact_alpha_and_are_repeatable(self):
        image = np.zeros((64, 64, 4), np.float32)
        image[..., 2] = 1
        image[61, 60] = [1, 0, 0, 1]
        first = core.resize(image, 1, 1, 'CLUSTER')
        np.testing.assert_array_equal(first, [[[1, 0, 0, 1 / 4096]]])
        np.testing.assert_array_equal(core.resize(image, 1, 1, 'CLUSTER'), first)

    def test_cutout_cells_do_not_affect_adaptive_channel_range(self):
        image = np.ones((1, 4, 4), np.float32)
        image[0, :, :3] = np.array([.25, .5, .75, 0])[:, None]
        image[0, 3, 3] = .25
        config = core.Settings(output_size='PIXELS', alpha_threshold=.5, quantize='CHANNELS',
                               channel_colors=3, range_adaptive=True)
        for dither in ('NONE', 'FLOYD_STEINBERG'):
            with self.subTest(dither=dither):
                result = core.process(image, replace(config, dither=dither))
                np.testing.assert_array_equal(result.pixels[0, :, 0], [.25, .5, .75, 0])
                np.testing.assert_array_equal(result.pixels[0, :, 3], [1, 1, 1, 0])

    def test_ordered_palette_preserves_members_and_mean(self):
        result = core.process(self.image, self.config, custom_palette=self.palette)
        self.assertEqual(set(np.unique(result.pixels[..., :3])), {0., 1.})
        self.assertAlmostEqual(float(result.pixels[..., :3].mean()), .25, places=6)
        np.testing.assert_array_equal(result.pixels[..., 3], 1)

    def test_zero_strength_is_nearest(self):
        zero = core.process(self.image, replace(self.config, strength=0), custom_palette=self.palette)
        none = core.process(self.image, replace(self.config, dither='NONE'), custom_palette=self.palette)
        np.testing.assert_array_equal(zero.pixels, none.pixels)

    def test_mask_zero_is_nearest_and_alpha_survives(self):
        image = self.image.copy()
        image[..., 3] = .4
        config = replace(self.config, mask_type='CUSTOM', mask_strength=1)
        mask = np.zeros((4, 4, 4), np.float32)
        result = core.process(image, config, custom_palette=self.palette, custom_mask=mask)
        np.testing.assert_array_equal(result.pixels[..., :3], 0)
        np.testing.assert_array_equal(result.pixels[..., 3], image[..., 3])

    def test_ordered_channel_steps(self):
        config = replace(self.config, quantize='CHANNELS', channel_colors=2)
        result = core.process(self.image, config)
        self.assertAlmostEqual(float(result.pixels[..., :3].mean()), .25, places=6)
        self.assertEqual(set(np.unique(result.pixels[..., :3])), {0., 1.})

    def test_duplicate_palette_entries_do_not_suppress_dither(self):
        rgb = self.image[..., :3]
        duplicate = np.array([[0, 0, 0], [0, 0, 0], [1, 1, 1]], np.float32)
        texture = core.dither_texture(32, 32, self.config)
        result = core.ordered_palette(rgb, duplicate, texture, 1, np.ones((32, 32)))
        self.assertAlmostEqual(float(result.mean()), .25, places=6)

    def test_perceptual_output_is_a_palette_member(self):
        image = np.random.default_rng(4).random((16, 16, 4), dtype=np.float32)
        image[..., 3] = 1
        for space in ('LAB', 'OKLAB'):
            config = replace(self.config, palette_preset='C64', apply_space=space)
            result = core.process(image, config)
            expected = palettes.get_palette('C64')
            for color in np.unique(result.pixels[..., :3].reshape(-1, 3), axis=0):
                self.assertTrue(np.any(np.all(color == expected, axis=1)))

    def test_documented_reference_values(self):
        ntsc = palettes.get_palette('ATARI')
        self.assertEqual(ntsc.shape, (128, 3))
        np.testing.assert_array_equal(np.rint(ntsc[[0, 1, 8, 127]] * 255),
                                      [[0, 0, 0], [74, 74, 74], [72, 72, 0], [252, 224, 112]])
        nes = palettes.get_palette('NES')
        self.assertEqual(nes.shape, (64, 3))
        np.testing.assert_allclose(nes[1], [0, 1 / 7, 4 / 7])
        np.testing.assert_allclose(nes[32], 1)
        np.testing.assert_array_equal(np.rint(palettes.get_palette('C64')[[2, 5, 11]] * 255),
                                      [[129, 51, 56], [86, 172, 77], [74, 74, 74]])
        apple = palettes.get_palette('APPLE_LO')
        np.testing.assert_array_equal(np.rint(apple[[1, 5, 10]] * 255), [[227, 30, 96], [156, 156, 156], [156, 156, 156]])
        self.assertFalse(np.array_equal(palettes.get_palette('C64'), palettes.get_palette('C64_EARLY')))

    def test_color_space_roundtrip(self):
        colors = np.random.default_rng(41).random((100, 3), dtype=np.float32)
        for space in ('RGB', 'LAB', 'OKLAB'):
            np.testing.assert_allclose(core.from_space(core.to_space(colors, space), space), colors, atol=2e-5)

    def test_content_cache_invalidates_pixels_and_settings(self):
        images = {'source': self.image.copy()}
        key = processing.request_key(self.config, images)
        result = core.process(self.image, self.config, custom_palette=self.palette)
        processing.remember(key, result)
        self.assertIs(processing.cached(key), result)
        images['source'][0, 0, 0] = .75
        self.assertNotEqual(key, processing.request_key(self.config, images))
        self.assertNotEqual(key, processing.request_key(replace(self.config, strength=.5), {'source': self.image}))

    def test_background_worker_matches_direct_processing(self):
        config = replace(self.config, palette_preset='C64', apply_space='OKLAB')
        with tempfile.TemporaryDirectory(prefix='pixel4ever-worker-test-') as temporary:
            root = Path(temporary)
            np.savez(root / 'inputs.npz', source=self.image)
            (root / 'settings.json').write_text(json.dumps(asdict(config)))
            worker = Path(core.__file__).with_name('worker.py')
            completed = subprocess.run([sys.executable, str(worker), str(root)], capture_output=True, text=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            np.testing.assert_allclose(np.load(root / 'pixels.npy'), core.process(self.image, config).pixels)
            status = json.loads((root / 'status.json').read_text())
            self.assertEqual(status['fraction'], 1)
            self.assertEqual(status['stage'], 'Ready')

    def test_worker_finishes_when_progress_file_is_locked(self):
        config = replace(self.config, palette_preset='C64')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            np.savez(root / 'inputs.npz', source=self.image)
            (root / 'settings.json').write_text(json.dumps(asdict(config)))
            status = root / 'status.json'
            status.write_text('{"fraction": 0, "stage": "Starting"}')
            replace_file = Path.replace

            def deny_status_replace(path, destination):
                if destination == status:
                    raise PermissionError(13, 'Access is denied', str(destination))
                return replace_file(path, destination)

            with patch.object(Path, 'replace', autospec=True, side_effect=deny_status_replace) as publish:
                worker.main(root)
            publish.assert_any_call(root / 'status.tmp', status)
            self.assertEqual(json.loads(status.read_text())['fraction'], 0)
            self.assertEqual(json.loads((root / 'result.json').read_text())['kind'], 'TEXTURE')
            np.testing.assert_array_equal(np.load(root / 'pixels.npy'), core.process(self.image, config).pixels)

    def test_floyd_steinberg_worker_matches_direct_processing(self):
        config = replace(self.config, dither='FLOYD_STEINBERG', palette_preset='C64', apply_space='OKLAB')
        with tempfile.TemporaryDirectory(prefix='pixel4ever-floyd-worker-') as temporary:
            root = Path(temporary)
            np.savez(root / 'inputs.npz', source=self.image)
            (root / 'settings.json').write_text(json.dumps(asdict(config)))
            worker = Path(core.__file__).with_name('worker.py')
            completed = subprocess.run([sys.executable, str(worker), str(root)], capture_output=True, text=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            np.testing.assert_array_equal(np.load(root / 'pixels.npy'), core.process(self.image, config).pixels)
            self.assertEqual(json.loads((root / 'status.json').read_text())['fraction'], 1)

    def test_legacy_dither_mode_loads_diamond_tile(self):
        config = replace(self.config, dither='AMOGUS')
        tile = core.dither_texture(10, 10, config)[..., 0]
        expected = np.array([[.1, .1, .7, .1, .1], [.1, .7, .3, .7, .1],
                             [.7, .3, .1, .3, .7], [.1, .7, .3, .7, .1],
                             [.1, .1, .7, .1, .1]])
        np.testing.assert_allclose(tile, np.tile(expected, (2, 2)))

    def test_floyd_steinberg_matches_hand_calculated_serpentine_steps(self):
        # 0.25 gray, binary channels: a 2x4 scan has these exact decisions.
        image = np.ones((2, 4, 4), np.float32)
        image[..., :3] = .25
        config = replace(self.config, dither='FLOYD_STEINBERG', quantize='CHANNELS', channel_colors=2)
        result = core.process(image, config)
        np.testing.assert_array_equal(result.pixels[..., 0], [[0, 0, 0, 0], [1, 0, 1, 0]])

    def test_floyd_steinberg_preserves_average_and_palette(self):
        config = replace(self.config, dither='FLOYD_STEINBERG')
        result = core.process(self.image, config, custom_palette=self.palette)
        self.assertEqual(set(np.unique(result.pixels[..., :3])), {0., 1.})
        self.assertLess(abs(float(result.pixels[..., :3].mean()) - .25), .015)
        for space in ('LAB', 'OKLAB'):
            result = core.process(self.image, replace(config, palette_preset='C64', apply_space=space))
            colors = result.pixels[..., :3].reshape(-1, 3)
            expected = palettes.get_palette('C64')
            self.assertTrue(np.all(np.any(np.all(colors[:, None] == expected, axis=2), axis=1)))

    def test_floyd_steinberg_zero_strength_and_mask(self):
        config = replace(self.config, dither='FLOYD_STEINBERG')
        expected = core.process(self.image, replace(config, dither='NONE'), custom_palette=self.palette)
        zero = core.process(self.image, replace(config, strength=0), custom_palette=self.palette)
        np.testing.assert_array_equal(zero.pixels, expected.pixels)
        masked = core.process(self.image, replace(config, mask_type='CUSTOM', mask_strength=1),
                              custom_palette=self.palette, custom_mask=np.zeros((2, 2, 4), np.float32))
        np.testing.assert_array_equal(masked.pixels, expected.pixels)

    def test_floyd_steinberg_transparent_barrier_and_alpha(self):
        image = self.image.copy()
        image[:, 16, 3] = 0
        image[:, :16, 3] = .4
        config = replace(self.config, dither='FLOYD_STEINBERG', quantize='CHANNELS', channel_colors=2)
        result = core.process(image, config)
        np.testing.assert_array_equal(result.pixels[..., 3], image[..., 3])
        np.testing.assert_array_equal(result.pixels[:, 16, :3], 0)
        # Invisible RGB never sends error into visible neighbors.
        invisible = np.zeros((1, 2, 4), np.float32)
        invisible[0, 0, :3] = .4
        invisible[0, 1] = [.4, .4, .4, 1]
        out = core.process(invisible, config)
        np.testing.assert_array_equal(out.pixels[0, 1, :3], 0)

    def test_floyd_steinberg_grid_and_range_adaptive_levels(self):
        config = replace(self.config, dither='FLOYD_STEINBERG', palette_preset='AMIGA')
        result = core.process(self.image, config)
        np.testing.assert_allclose(result.pixels[..., :3] * 15, np.rint(result.pixels[..., :3] * 15), atol=2e-6)
        image = np.ones((16, 16, 4), np.float32)
        image[..., :3] = np.linspace(.2, .8, 16)[None, :, None]
        result = core.process(image, replace(config, quantize='CHANNELS', channel_colors=3, range_adaptive=True))
        self.assertTrue(np.all(np.isclose(result.pixels[..., :3, None], [.2, .5, .8], atol=1e-6).any(axis=-1)))

    def test_floyd_steinberg_rejects_unsupported_modes(self):
        for mode, profile in [('NONE', 'AMIGA'), ('PALETTE', 'CUSTOM_LUT')]:
            with self.assertRaisesRegex(ValueError, 'Floyd'):
                core.process(self.image, replace(self.config, dither='FLOYD_STEINBERG', quantize=mode, palette_preset=profile))


if __name__ == '__main__':
    unittest.main()
