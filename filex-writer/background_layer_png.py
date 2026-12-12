"""Binary verification of the still-image profile used by QHD background layers."""
import re
import struct
import hashlib
import zlib

from media_validation import _png

QHD = (2560, 1440)
RATIO_WIDTH = {"2:1":2,"3:1":3,"4:1":4}

def valid_layer_geometry(width,height,aspect_ratio=None,*,native_far=False,prop_atlas=False):
    if prop_atlas:return aspect_ratio is None and not native_far and (width,height)==(5120,2880)
    if native_far:
        return aspect_ratio is None and 128<=width<=4096 and 64<=height<=2160 and width>=height and width*height<=8388608
    if aspect_ratio is None:return (width,height)==QHD
    return aspect_ratio in RATIO_WIDTH and 128<=width<=4096 and 64<=height<=2160 and width==RATIO_WIDTH[aspect_ratio]*height
MAX_BYTES = 16 * 1024 * 1024
PROP_ATLAS_MAX_BYTES = 64 * 1024 * 1024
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


def inspect_background_layer_png(data,aspect_ratio=None,*,native_far=False,prop_atlas=False):
    """Use decoded samples: require a visible image and (for layers) real empty coverage."""
    try:
        if type(data) is not bytes or not 57 <= len(data) <= (PROP_ATLAS_MAX_BYTES if prop_atlas else MAX_BYTES):
            raise ValueError(INVALID)
        if not valid_layer_geometry(*struct.unpack_from('>II', data, 16),aspect_ratio,native_far=native_far,prop_atlas=prop_atlas):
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


# Pixel ownership verification for adaptive background decomposition.
def decode_adaptive_pixels(data):
    w,h,depth,color,chunks,scan=_png(data,with_scanlines=True)
    if depth!=8 or color not in (2,6) or any(x in chunks for x in (b'acTL',b'fcTL',b'fdAT',b'tRNS')):
        raise ValueError('BACKGROUND_ADAPTIVE_PNG')
    bpp=4 if color==6 else 3
    stride=w*bpp
    prior=bytearray(stride)
    out=[]
    for y in range(h):
        pos=y*(stride+1);mode=scan[pos];raw=scan[pos+1:pos+1+stride]
        if mode:
            row=bytearray(stride)
            for x,v in enumerate(raw):
                a=row[x-bpp] if x>=bpp else 0
                b=prior[x]
                c=prior[x-bpp] if x>=bpp else 0
                if mode==1:v+=a
                elif mode==2:v+=b
                elif mode==3:v+=(a+b)//2
                elif mode==4:
                    p=a+b-c
                    pa,pb,pc=abs(p-a),abs(p-b),abs(p-c)
                    v+=a if pa<=pb and pa<=pc else b if pb<=pc else c
                else:raise ValueError('BACKGROUND_ADAPTIVE_PNG')
                row[x]=v&255
        else:row=raw
        prior=row
        if bpp==4:out.append(row)
        else:
            converted=bytearray(b'\xff')*(w*4)
            for k in range(3):converted[k::4]=row[k::3]
            out.append(converted)
    return w,h,out

def compose_direction_background(plates, maximum):
    """Alpha-over the published full-canvas plates, in their declared back-to-front order."""
    if len(plates) not in (2,3):
        raise ValueError('BACKGROUND_DIRECTION_PLATE_COUNT')
    w,h,back=decode_adaptive_pixels(plates[0])
    if (w,h)!=QHD:
        raise ValueError('BACKGROUND_DIRECTION_GEOMETRY')
    canvas=[bytearray(row) for row in back]
    del back
    for raw in plates[1:]:
        fw,fh,front=decode_adaptive_pixels(raw)
        if (fw,fh)!=(w,h):
            raise ValueError('BACKGROUND_DIRECTION_GEOMETRY')
        for dst,src in zip(canvas,front,strict=True):
            for offset,alpha in enumerate(src[3::4]):
                if alpha==0:
                    continue
                i=offset*4
                old_alpha=dst[i+3]
                if alpha==255 or old_alpha==0:
                    dst[i:i+4]=src[i:i+4]
                else:
                    under=old_alpha*(255-alpha)
                    over=alpha*255
                    total=over+under
                    for c in range(i,i+3):
                        dst[c]=(src[c]*over+dst[c]*under+total//2)//total
                    dst[i+3]=(total+127)//255
        del front
    opaque=all(row[3::4].count(255)==w for row in canvas)
    def chunk(kind,blob):
        return struct.pack('>I',len(blob))+kind+blob+struct.pack('>I',zlib.crc32(kind+blob))
    def encode(ow,oh):
        compressor=zlib.compressobj()
        scan=[]
        for y in range(oh):
            row=canvas[y*h//oh]
            if ow!=w:
                row=b''.join(row[(x*w//ow)*4:(x*w//ow)*4+4] for x in range(ow))
            if opaque:
                rgb=bytearray(ow*3)
                for c in range(3):
                    rgb[c::3]=row[c::4]
                row=rgb
            scan.append(compressor.compress(b'\0'+row))
        scan.append(compressor.flush())
        return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',ow,oh,8,2 if opaque else 6,0,0,0))+
                chunk(b'IDAT',b''.join(scan))+chunk(b'IEND',b''))
    # Keep QHD unless the existing image attachment contract requires a smaller PNG.
    for ow,oh in ((w,h),(1920,1080),(1280,720)):
        out=encode(ow,oh)
        if len(out)<=maximum:
            return out
    raise ValueError('BACKGROUND_DIRECTION_COMPOSITE_TOO_LARGE')


def verify_adaptive_pixels(value,read):
    spec=value['decomposition']
    w,h=spec['width'],spec['height']
    hashes=value['assets']; pinned=spec['sourceSha256']
    if hashes[0]['sha256']!=pinned or value['reference']['sha256']!=pinned:
        raise ValueError('BACKGROUND_ADAPTIVE_SOURCE_PIN')
    def png(ref):
        raw=read(ref['sha256'])
        if len(raw)!=ref['bytes'] or hashlib.sha256(raw).hexdigest()!=ref['sha256']:
            raise ValueError('BACKGROUND_ADAPTIVE_ASSET_PIN')
        return decode_adaptive_pixels(raw)
    sw,sh,source=png(hashes[0]);assertion=(sw,sh)==(w,h) and all(not any(v!=255 for v in row[3::4]) for row in source)
    if not assertion:raise ValueError('BACKGROUND_ADAPTIVE_SOURCE_GEOMETRY')
    cover=[bytearray(w) for _ in range(h)];count=0
    for part,ref in zip(spec['parts'],hashes[1:]):
        x,y=part['x'],part['y'];pw,ph,rows=png(ref)
        if (pw,ph)!=(part['width'],part['height']) or not (0<=x<x+pw<=w and 0<=y<y+ph<=h):
            raise ValueError('BACKGROUND_ADAPTIVE_PART_GEOMETRY')
        visible=0
        for dy,row in enumerate(rows):
            src=source[y+dy]; marks=cover[y+dy]
            for dx,a in enumerate(row[3::4]):
                if a==0:continue
                pos=x+dx
                if a!=255 or marks[pos] or row[4*dx:4*dx+4]!=src[4*pos:4*pos+4]:
                    raise ValueError('BACKGROUND_ADAPTIVE_OWNERSHIP_MISMATCH')
                marks[pos]=1;visible+=1
        if not visible:raise ValueError('BACKGROUND_ADAPTIVE_EMPTY_PART')
        count+=visible
    if count!=w*h:raise ValueError('BACKGROUND_ADAPTIVE_UNCOVERED_PIXELS')
    return dict(parts=len(spec['parts']),comparedPixels=count,mismatchedPixels=0)


# Lossless separation of the stored prop atlas.
PROP_PART_IDS = ('scene-props', 'left-foreground-props', 'right-foreground-props')


def verify_prop_atlas_alpha(native,upscaled):
    width,height,source=decode_adaptive_pixels(native)
    w,h,target=decode_adaptive_pixels(upscaled)
    if (w,h)!=(2*width,2*height):
        raise ValueError('BACKGROUND_PROP_SHEET_GEOMETRY')
    for y,row in enumerate(source):
        mask=row[3::4]
        doubled=bytearray(2*width)
        doubled[0::2]=doubled[1::2]=mask
        if target[2*y][3::4]!=doubled or target[2*y+1][3::4]!=doubled:
            raise ValueError('BACKGROUND_PROP_SHEET_ALPHA_GEOMETRY')


def split_background_prop_sheet(data,*,native=None,validate_only=False):
    actual_width, actual_height, rows = decode_adaptive_pixels(data)
    width, height, layout = decode_adaptive_pixels(native) if native is not None else (actual_width, actual_height, rows)
    scale = 2 if native is not None else 1
    if (actual_width,actual_height)!=(width*scale,height*scale):
        raise ValueError('BACKGROUND_PROP_SHEET_GEOMETRY')
    alpha = [row[3::4] for row in layout]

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

    for part, (x0, y0, x1, y1) in zip(PROP_PART_IDS, ((0, 0, width, split_y),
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
        if validate_only:continue
        raw = b''.join(b'\0' + row[4 * left * scale:4 * right * scale] for row in rows[top * scale:bottom * scale])
        png = data[:8] + pack(b'IHDR', struct.pack('>IIBBBBB', w*scale, h*scale, 8, 6, 0, 0, 0)) + b''.join(color_chunks) + pack(b'IDAT', zlib.compress(raw)) + pack(b'IEND', b'')
        if len(png) > (PROP_ATLAS_MAX_BYTES if native is not None else MAX_BYTES):
            raise ValueError('BACKGROUND_PROP_SHEET_PART_SIZE')
        yield part, png, w*scale, h*scale


_VISIBLE = bytes(int(i > 2) for i in range(256))
