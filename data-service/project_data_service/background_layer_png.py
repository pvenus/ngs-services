"""Binary verification of the still-image profile used by QHD background layers."""
import struct
import zlib

from .media_validation import _png

QHD = (2560, 1440)
MAX_BYTES = 16 * 1024 * 1024
INVALID = 'BACKGROUND_LAYER_PUBLISH_PNG_INVALID'


def _alpha_state(rows, width, height):
    stride = 1 + width * 4
    prior = bytearray(width)
    empty = visible = translucent = False
    for y in range(height):
        row = rows[y * stride:(y + 1) * stride]
        kind = row[0]
        current = bytearray(width)
        for i, sample in enumerate(row[4::4]):
            a = current[i - 1] if i else 0
            b = prior[i]
            c = prior[i - 1] if i else 0
            if kind == 1:
                sample += a
            elif kind == 2:
                sample += b
            elif kind == 3:
                sample += (a + b) // 2
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                sample += a if pa <= pb and pa <= pc else b if pb <= pc else c
            value = current[i] = sample & 255
            empty |= value == 0
            visible |= value != 0
            translucent |= value != 255
        if empty and visible:
            return 'transparency'
        prior = current
    return 'invalid' if translucent else 'opaque'


def inspect_background_layer_png(data):
    """Use decoded samples: require a visible image and (for layers) real empty coverage."""
    try:
        if type(data) is not bytes or not 57 <= len(data) <= MAX_BYTES:
            raise ValueError(INVALID)
        if struct.unpack_from('>II', data, 16) != QHD:
            raise ValueError(INVALID)
        width, height, depth, color, chunks, raw = _png(data, with_scanlines=True)
        if depth != 8 or color not in (2, 6) or any(k in chunks for k in (b'tRNS', b'acTL', b'fcTL', b'fdAT')):
            raise ValueError(INVALID)
        alpha = _alpha_state(raw, width, height) if color == 6 else 'opaque'
        if alpha == 'invalid':
            raise ValueError(INVALID)
        return {'width': width, 'height': height, 'alpha': alpha, 'hasVisiblePixels': True}
    except (struct.error, zlib.error, UnboundLocalError, ValueError) as exc:
        raise ValueError(INVALID) from exc
