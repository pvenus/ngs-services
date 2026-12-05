import struct
import unittest
import zlib

from project_data_service.background_layer_png import inspect_background_layer_png


def png(first, rest, *, size=(2560, 1440), color=6, extra=(), kind=0):
    def chunk(name, body):
        return struct.pack('>I', len(body)) + name + body + struct.pack('>I', zlib.crc32(name + body))

    w, h = size
    first = bytes([kind]) + first + rest * (w - 1)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, color, 0, 0, 0))
            + b''.join(chunk(name, body) for name, body in extra)
            + chunk(b'IDAT', zlib.compress(first * h)) + chunk(b'IEND', b''))


class LayerImageProofTests(unittest.TestCase):
    def test_opaque_rgb_and_mixed_rgba_are_not_the_same_profile(self):
        rgb = png(b'abc', b'def', color=2)
        self.assertEqual(inspect_background_layer_png(rgb)['alpha'], 'opaque')
        # Sub filter: first alpha 255, then +1 (wraps to 0).
        rgba = png(b'abc\xff', b'def\1', kind=1)
        self.assertEqual(inspect_background_layer_png(rgba)['alpha'], 'transparency')

    def test_rejects_no_visible_pixels_no_empty_coverage_bad_dimensions_or_apng(self):
        for data in (png(b'abc\0', b'abc\0'), png(b'abc\x80', b'abc\x80'),
                     png(b'abc\xff', b'abc\xff', size=(16, 9)),
                     png(b'abc', b'def', color=2, extra=((b'acTL', struct.pack('>II', 1, 0)),)),
                     png(b'abc', b'def', color=2)[:-1]):
            with self.subTest(blob_length=len(data)):
                with self.assertRaisesRegex(ValueError, 'BACKGROUND_LAYER_PUBLISH_PNG_INVALID'):
                    inspect_background_layer_png(data)
