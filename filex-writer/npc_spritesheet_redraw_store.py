"""Atomic per-frame basis checks and durable, claim-specific redraw receipts."""
import base64
import json
from media_validation import png

OPS=('redraw-read','redraw-asset','redraw-publish','redraw-inspect','redraw-recover','redraw-proof')
CAP='workflowNpcSpriteSheetFrameRedrawV1'

def make_redraw(oid_pattern,hash_pattern,directions,editions,need,keys,matches,sha,canonical,conflict,frame_name,frame_layout,checked_png,verified_frame):
 def redraw(store,root,op,p):
  stage=op.removeprefix('redraw-')
  need(keys(p,'npcId officialRequestId direction variant frame redrawRequestId expected content'+
            (' artifact' if stage=='publish' else ' source' if stage=='asset' else '')))
  npc,oid,d,v,i,rid,basis,c=(p[k] for k in ('npcId','officialRequestId','direction','variant','frame','redrawRequestId','expected','content'))
  need(d in directions and v in editions and type(i)is int and 0<=i<16 and matches(oid_pattern,rid) and rid!=oid and
       keys(basis,'revision officialRequestId') and type(basis['revision'])is int and 1<=basis['revision']<2**53-1 and
       matches(oid_pattern,basis['officialRequestId']) and keys(c,'sha256 previousSha256 motionPrompt') and matches(hash_pattern,c['sha256']) and
       (matches(hash_pattern,c['previousSha256']) if i else c['previousSha256'] is None) and type(c['motionPrompt']) is str and
       0<len(c['motionPrompt'].encode())<=2000 and (stage!='asset' or p['source'] in ('current','previous')))
  proof=store.receipt_path('spritesheet-frame-redraw:'+rid)
  fingerprint=sha(canonical({k:v for k,v in p.items() if k not in ('artifact','source')}))
  folder=f'{root}/{d}/{v}'
  meta=store.safe(f'{folder}/metadata.json')
  path=store.safe(f'{folder}/'+frame_name(v,i))
  with store.owner_lock(npc):
   with store.lock():pass
   receipt=json.loads(proof.read_bytes()) if proof.exists() else None
   if receipt and receipt.get('inputSha256')!=fingerprint:raise conflict('SpriteSheet frame redraw receipt conflict')
   if receipt and receipt.get('status')=='committed':
    if stage in ('inspect','recover','proof'):return receipt
    if stage=='publish':
     need(p['artifact'].get('sha256')==receipt['sha256'])
     return receipt
    raise conflict('SpriteSheet redraw already published')
   if stage=='proof' or stage in ('inspect','recover') and receipt is None:
    raise FileNotFoundError('SpriteSheet redraw receipt')
   record=json.loads(meta.read_bytes())
   need(record.get('npcId')==npc and record.get('officialRequestId')==oid and record.get('direction')==d and record.get('variants')==[v])
   spec=record['artifacts'][v]
   frames=spec['frames']
   # Legacy frame geometries remain readable after the separate editing workflow
   # removes frames: source grid dimensions, not the live count, define the canvas.
   g=frame_layout(spec,edited=True)
   need(type(frames)is list and len(frames)==spec['frameCount'] and 0<=i<len(frames))
   before=frames[i]
   pin=before.get('edit',{'revision':1,'officialRequestId':oid})
   next_pin={'revision':basis['revision']+1,'officialRequestId':rid}
   raw=checked_png(path.read_bytes(),g[:2])
   digest=sha(raw)
   if pin==next_pin and receipt and before['sha256']==receipt['sha256']==digest:
    if stage=='inspect':return {'status':'prepared'}
    if stage not in ('publish','recover'):raise conflict('SpriteSheet redraw already published')
   else:
    if pin!=basis or before['sha256']!=c['sha256'] or digest not in (c['sha256'],receipt and receipt['sha256']):
     raise conflict('SpriteSheet redraw current source changed')
    previous=None
    if i:
     previous=checked_png(store.safe(f'{folder}/'+frame_name(v,i-1)).read_bytes(),g[:2])
     if sha(previous)!=c['previousSha256'] or frames[i-1]['sha256']!=c['previousSha256']:
      raise conflict('SpriteSheet redraw adjacent source changed')
    if stage=='inspect':
     # A receipt persisted before the write may be inspected without marking
     # a new workflow save until bytes actually exist to reconcile.
     if digest!=receipt['sha256']:raise FileNotFoundError('SpriteSheet redraw not yet written')
     return {'status':'prepared'}
    if stage in ('read','asset'):
     if digest!=c['sha256']:raise conflict('SpriteSheet redraw requires recovery')
     if stage=='read':return {'width':g[0],'height':g[1]}
     image=raw if p['source']=='current' else previous
     if image is None:raise FileNotFoundError('First frame has no preceding asset')
     return {'base64':base64.b64encode(image).decode('ascii')}
    if stage=='recover':
     if digest!=receipt['sha256']:raise FileNotFoundError('SpriteSheet redraw not yet written')
     output=raw
    else:
     output=verified_frame(p['artifact'],g)
     png(output)
    digest_out=sha(output)
    # A receipt with an unwritten candidate is replaceable by a subsequent
    # model attempt; a written candidate is never overwritten on recovery.
    if receipt and digest==receipt['sha256'] and digest!=c['sha256'] and digest_out!=digest:
     raise conflict('SpriteSheet redraw has already written candidate bytes')
    receipt={'inputSha256':fingerprint,'sha256':digest_out,'status':'prepared'}
    store.write(proof,canonical(receipt))
    if digest!=digest_out:store.write(path,output)
    frames[i]={**before,'sha256':digest_out,'bytes':len(output),'edit':next_pin}
    store.write(meta,canonical(record))
   done={**receipt,'status':'committed'}
   store.write(proof,canonical(done))
   return done
 return redraw
