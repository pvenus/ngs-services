"""Binary verification of the still-image profile used by QHD background layers."""
import struct
import hashlib
import zlib

from media_validation import _png

QHD = (2560, 1440)
RATIO_WIDTH = {"2:1":2,"3:1":3,"4:1":4}

def valid_layer_geometry(width,height,aspect_ratio=None,*,native_far=False):
    if native_far:
        return aspect_ratio is None and 128<=width<=4096 and 64<=height<=2160 and width>=height and width*height<=8388608
    if aspect_ratio is None:return (width,height)==QHD
    return aspect_ratio in RATIO_WIDTH and 128<=width<=4096 and 64<=height<=2160 and width==RATIO_WIDTH[aspect_ratio]*height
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


def inspect_background_layer_png(data,aspect_ratio=None,*,native_far=False):
    """Use decoded samples: require a visible image and (for layers) real empty coverage."""
    try:
        if type(data) is not bytes or not 57 <= len(data) <= MAX_BYTES:
            raise ValueError(INVALID)
        if not valid_layer_geometry(*struct.unpack_from('>II', data, 16),aspect_ratio,native_far=native_far):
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
