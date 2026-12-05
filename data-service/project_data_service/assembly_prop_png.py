"""Inspect native RGBA assembly art, including actual clear sprite-sheet gutters."""
import struct, zlib
from .media_validation import _png

MAX_BYTES=16*1024*1024
INVALID='ASSEMBLY_PROP_PNG_INVALID'

def inspect_assembly_prop_png(data, role):
    try:
        if type(data)is not bytes or len(data)>MAX_BYTES or len(data)<57:
            raise ValueError(INVALID)
        width=int.from_bytes(data[16:20],'big');height=int.from_bytes(data[20:24],'big')
        if not (320<=width<=4096 and 320<=height<=4096 and width*height<=8_388_608):
            raise ValueError(INVALID)
        width,height,depth,color,chunks,rows=_png(data,with_scanlines=True)
        if depth!=8 or color!=6 or any(k in chunks for k in (b'tRNS',b'acTL',b'fcTL',b'fdAT')) or role not in ('original','sprite-sheet'):
            raise ValueError(INVALID)
        sheet=role=='sprite-sheet'
        if sheet and width%2:raise ValueError(INVALID)
        prior=bytearray(width);empty=left=right=False;middle=width//2;stride=1+width*4
        gutter_clean=True
        for y in range(height):
            row=rows[y*stride:(y+1)*stride]
            kind=row[0];current=bytearray(width)
            for i,sample in enumerate(row[4::4]):
                a=current[i-1] if i else 0
                b=prior[i];c=prior[i-1] if i else 0
                if kind==1:sample+=a
                elif kind==2:sample+=b
                elif kind==3:sample+=(a+b)//2
                elif kind==4:
                    p=a+b-c;pa,pb,pc=abs(p-a),abs(p-b),abs(p-c)
                    sample+=a if pa<=pb and pa<=pc else b if pb<=pc else c
                alpha=current[i]=sample&255
                if alpha==0:empty=True
                else:
                    if sheet and middle-4<=i<middle+4:gutter_clean=False
                    if alpha>=128:
                        if i<middle:left=True
                        else:right=True
            prior=current
        if not empty or not(left or right) or sheet and not(left and right and gutter_clean):
            raise ValueError(INVALID)
        return {'width':width,'height':height,'alpha':'transparency'}
    except (OverflowError,ValueError,zlib.error,struct.error) as exc:
        raise ValueError(INVALID) from exc
