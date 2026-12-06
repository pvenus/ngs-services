"""Independent lossless pixel verification using the deployed Filex PNG parser."""
from media_validation import _png
import hashlib

def decode(data):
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

def verify_pixels(value,read):
    spec=value['decomposition']
    w,h=spec['width'],spec['height']
    hashes=value['assets']; pinned=spec['sourceSha256']
    if hashes[0]['sha256']!=pinned or value['reference']['sha256']!=pinned:
        raise ValueError('BACKGROUND_ADAPTIVE_SOURCE_PIN')
    def png(ref):
        raw=read(ref['sha256'])
        if len(raw)!=ref['bytes'] or hashlib.sha256(raw).hexdigest()!=ref['sha256']:
            raise ValueError('BACKGROUND_ADAPTIVE_ASSET_PIN')
        return decode(raw)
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
