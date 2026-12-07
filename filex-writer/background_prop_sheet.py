"""Lossless extraction of the three separated islands from a published PNG atlas."""
import re
import struct
import zlib
from background_layer_png import decode_adaptive_pixels, MAX_BYTES

PART_IDS = ('scene-props', 'left-foreground-props', 'right-foreground-props')


def split_background_prop_sheet(data):
    width, height, rows = decode_adaptive_pixels(data)
    alpha = [row[3::4] for row in rows]

    def gutter(occupied):
        left = occupied.index(True)
        right = len(occupied) - occupied[::-1].index(True)
        span = right - left
        runs = list(re.finditer(b'\x00+', bytes(occupied[left:right])))
        valid = [(left + run.start(), left + run.end()) for run in runs
                 if (16 * span + 99) // 100 <= run.start() < span - (16 * span + 99) // 100
                 and run.end() - run.start() >= max(3, (span + 99) // 100)]
        if not valid:
            raise ValueError('BACKGROUND_PROP_SHEET_GUTTER_MISSING')
        return max(valid, key=lambda run: run[1] - run[0])

    top, bottom = gutter([bool(row.translate(_VISIBLE).strip(b'\x00')) for row in alpha])
    split_y = (top + bottom) // 2
    occupied = bytearray(width)
    for row in alpha[bottom:]:
        for x, value in enumerate(row):
            if value > 2:
                occupied[x] = 1
    a, b = gutter(list(map(bool, occupied)))
    split_x = (a + b) // 2
    color_chunks = []
    cursor = 8
    while cursor < len(data):
        size, tag = struct.unpack_from('>I4s', data, cursor)
        end = cursor + size + 12
        if tag in (b'cHRM', b'gAMA', b'iCCP', b'sRGB', b'cICP', b'sBIT'):
            color_chunks.append(data[cursor:end])
        cursor = end

    def pack(tag, content):
        return struct.pack('>I', len(content)) + tag + content + struct.pack('>I', zlib.crc32(tag + content))

    for part, (x0, y0, x1, y1) in zip(PART_IDS, ((0, 0, width, split_y),
            (0, split_y, split_x, height), (split_x, split_y, width, height))):
        bounds = []
        count = 0
        for y in range(y0, y1):
            band = alpha[y][x0:x1]
            if not band.strip(b'\0'):
                continue
            bounds.append((x0 + len(band) - len(band.lstrip(b'\0')), x1 - len(band) + len(band.rstrip(b'\0')), y))
            count += len(band) - band.count(0)
        if count < 64:
            raise ValueError('BACKGROUND_PROP_SHEET_CLUSTER_MISSING')
        left, right = min(p[0] for p in bounds), max(p[1] for p in bounds)
        top, bottom = bounds[0][2], bounds[-1][2] + 1
        w, h = right - left, bottom - top
        if min(w, h) < 8:
            raise ValueError('BACKGROUND_PROP_SHEET_CLUSTER_MISSING')
        raw = b''.join(b'\0' + row[4 * left:4 * right] for row in rows[top:bottom])
        png = data[:8] + pack(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) + b''.join(color_chunks) + pack(b'IDAT', zlib.compress(raw)) + pack(b'IEND', b'')
        if len(png) > MAX_BYTES:
            raise ValueError('BACKGROUND_PROP_SHEET_PART_SIZE')
        yield part, png, w, h


_VISIBLE = bytes(int(i > 2) for i in range(256))
