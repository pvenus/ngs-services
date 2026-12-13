"""Read-only PDS ownership planner. Never treats trace references as current slots."""
import hashlib,json,re
import native_pixel_direction as directional
from native_pixel_direction import named_animation
ITEM_ROOT,owned_slots=named_animation.ITEM_ROOT,named_animation.owned_slots
ASSET=re.compile(r'^[0-9a-f]{64}\.(png|jpg|webp|mp4)$')
SAFE=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
SPRITE_STAGES=('sprite-quarter','sprite-pixel')
def sprite_row(stages,stage,oid):
 row=stages[stage]
 sources=(stages.get('original',{}),stages.get(stage.removeprefix('sprite-'),{}))
 if (type(row)is not dict or set(row)!={'assetId','officialRequestId','sourceSha256','width','height'} or
     not isinstance(row['assetId'],str) or not re.fullmatch(r'[0-9a-f]{64}\.png',row['assetId']) or
     not isinstance(oid,str) or not re.fullmatch(r'request\.official\.[0-9a-f]{64}',oid) or row['officialRequestId']!=oid or
     not all(type(row[k])is int and 1<=row[k]<=1024 for k in ('width','height')) or
     not any(type(s)is dict and s.get('officialRequestId')==oid and type(s.get('assetId'))is str
             and s['assetId']==str(row['sourceSha256'])+'.png' for s in sources)):
  raise ValueError('sprite portrait stage lineage')
 size=(row['width'],row['height'])
 original=sources[0]
 if size!=(448,352) and (
     type(original)is not dict or original.get('assetId')!=row['sourceSha256']+'.png' or
     not all(type(original.get(k))is int and 4<=original[k]<=4096 for k in ('width','height')) or
     size!=tuple((original[k]+2)//4 for k in ('width','height'))):
  raise ValueError('sprite portrait quarter dimensions')
 return row['assetId']

def plan(character_id,documents):
 if not SAFE.fullmatch(character_id):raise ValueError('owner')
 slots={}
 def add(key,aid):
  if not aid:return
  if not isinstance(aid,str)or not ASSET.fullmatch(aid):raise ValueError('asset id')
  if any(not SAFE.fullmatch(p)for p in key.split('/')):raise ValueError('slot')
  path='assets/'+key+'.'+aid.rsplit('.',1)[1]
  if path in slots and slots[path]['assetId']!=aid:raise ValueError('slot collision')
  slots[path]={'assetId':aid,'sha256':aid.split('.')[0]}
 if 'design/metadata.json' in documents:
  from npc_design_manifest import design_manifest,slot
  for item in design_manifest(character_id,documents['design/metadata.json']):
   slots[slot(item['id'])]={'assetId':item['sha256']+'.png','sha256':item['sha256']}
 meta=documents['metadata.json']
 for pose,pair in meta.get('portraitSets',{}).items():
  for key,kind in [('portraitAssetId','portrait'),('pixelAssetId','pixel')]:add('portraits/'+pose+'/'+kind,pair.get(key))
  pipeline=pair.get('pixelProvenance',{}).get('pipeline',{})
  raw=pipeline.get('pixelSourceSha256')
  explicit=pair.get('pixelSourceAssetId')
  if explicit and raw and explicit!=raw+'.png':raise ValueError('pixel source lineage')
  if explicit or raw:add('portraits/'+pose+'/pixel-source',explicit or raw+'.png')
 named=meta.get('namedPortraits',{})
 if type(named) is not dict:raise ValueError('named portraits')
 for key,row in named.items():
  if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,47}',key) or not isinstance(row,dict) or set(row)!={'name','assetId','officialRequestId'} or not re.fullmatch(r'[0-9a-f]{64}\.png',row.get('assetId','')):raise ValueError('named portrait')
  add('portraits/'+key+'/image',row['assetId'])
 eight=meta.get('portraitEightWay',{})
 if type(eight)is not dict:raise ValueError('eight way portraits')
 for source,directions in eight.items():
  if not re.fullmatch(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',source) or type(directions)is not dict:raise ValueError('eight way source')
  for d,row in directions.items():
   if d not in ('n','ne','e','se','s','sw','w','nw') or type(row)is not dict or set(row)!={'sourceSha256','assetId','registeredAt','officialRequestId'} or not re.fullmatch(r'[0-9a-f]{64}\.png',row.get('assetId','')):raise ValueError('eight way direction')
   add('portraits/eight-way/'+source+'/'+d,row['assetId'])
 production=meta.get('portraitProduction',{})
 if type(production) is not dict:raise ValueError('portrait production')
 for key,directions in production.items():
  if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,47}',key) or type(directions)is not dict:raise ValueError('portrait production key')
  for d,stages in directions.items():
   if d not in ('center','n','ne','e','se','s','sw','w','nw') or type(stages)is not dict:raise ValueError('portrait production direction')
   for stage,row in stages.items():
    if stage in SPRITE_STAGES:
     center=meta.get('namedPortraits',{}).get(key,{})
     add('portraits/production/'+key+'/'+d+'/'+stage,sprite_row(stages,stage,center.get('officialRequestId')))
     continue
    if stage not in ('original','quarter','pixel-source','pixel') or (stage,d)==('original','center') or type(row)is not dict or set(row)!={'assetId','officialRequestId','sourceSha256','width','height'} or not re.fullmatch(r'[0-9a-f]{64}\.png',row.get('assetId','')):raise ValueError('portrait production stage')
    add('portraits/production/'+key+'/'+d+'/'+stage,row['assetId'])
 expansions=meta.get('portraitExpansions',{})
 if type(expansions) is not dict:raise ValueError('portrait expansions')
 for source,group in expansions.items():
  if (not re.fullmatch(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',source) or type(group)is not dict or
      set(group)!={'sourceSha256','officialRequestId','registeredAt','directions'} or
      not re.fullmatch(r'[0-9a-f]{64}',group['sourceSha256']) or not re.fullmatch(r'request\.official\.[0-9a-f]{64}',group['officialRequestId']) or
      type(group['registeredAt'])is not int or not 0<=group['registeredAt']<2**53 or type(group['directions'])is not dict):
   raise ValueError('portrait expansion source')
  for d,stages in group['directions'].items():
   if d not in ('center','n','ne','e','se','s','sw','w','nw') or type(stages)is not dict:raise ValueError('portrait expansion direction')
   order=('quarter','pixel-source','pixel') if d=='center' else ('original','quarter','pixel-source','pixel')
   ordinary=set(stages)-set(SPRITE_STAGES)
   if ordinary!=set(order[:len(ordinary)]):raise ValueError('portrait expansion stage order')
   expected=group['sourceSha256']
   for stage in order[:len(ordinary)]:
    row=stages[stage]
    if (type(row)is not dict or set(row)!={'assetId','officialRequestId','sourceSha256','width','height'} or row['officialRequestId']!=group['officialRequestId'] or
        row['sourceSha256']!=expected or not re.fullmatch(r'[0-9a-f]{64}\.png',row['assetId']) or
        not all(type(row[a])is int and 0<row[a]<=4096 for a in ('width','height'))):raise ValueError('portrait expansion stage')
    add('portraits/expansions/'+source+'/'+d+'/'+stage,row['assetId']);expected=row['assetId'][:-4]
   for stage in set(stages)&set(SPRITE_STAGES):
    add('portraits/expansions/'+source+'/'+d+'/'+stage,sprite_row(stages,stage,group['officialRequestId']))
 raw_expansions=meta.get('portraitRawExpansions',{})
 if type(raw_expansions) is not dict:raise ValueError('raw six-way portraits')
 for oid,sources in raw_expansions.items():
  if not re.fullmatch(r'request\.official\.[0-9a-f]{64}',oid) or type(sources)is not dict:raise ValueError('raw six-way request')
  for source,group in sources.items():
   if (not re.fullmatch(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',source) or
       type(group)is not dict or set(group)!={'sourceSha256','directions'} or
       not re.fullmatch(r'[0-9a-f]{64}',group['sourceSha256']) or type(group['directions'])is not dict):
    raise ValueError('raw six-way source')
   for d,row in group['directions'].items():
    if (d not in ('n','ne','se','s','sw','nw') or type(row)is not dict or set(row)!={'assetId','width','height'} or
        not re.fullmatch(r'[0-9a-f]{64}\.png',row['assetId']) or
        not all(type(row[k])is int and 0<row[k]<=4096 for k in ('width','height')) or row['width']*row['height']>8388608):
     raise ValueError('raw six-way direction')
    add('portraits/raw-expansions/'+oid+'/'+source+'/'+d,row['assetId'])
 slots.update(owned_slots(character_id,meta,documents))
 for path,obj in documents.items():
  if path.startswith(ITEM_ROOT):continue
  stem=path.removesuffix('.json')
  if isinstance(obj,dict) and obj.get('schemaVersion') in (directional.SCHEMA,directional.WORKFLOW_SCHEMA) and not path.startswith(directional.NAMESPACE):
   raise ValueError('direction pixel scope')
  if path.startswith('pose-views/'):
   add(stem+'/image',obj.get('assetId'));add(stem+'/source',obj.get('sourceArtifactId'))
  elif path.startswith('animations/') or path.startswith('animation-experiments/'):
   add(stem+'/video',obj.get('assetId'))
  elif path.startswith('animation-alpha/'):
   if obj.get('schemaVersion')!='ngs.animation-alpha-output.v1':raise ValueError('alpha sequence schema')
   frames=obj.get('frames')
   if not isinstance(frames,list)or type(obj.get('frameCount'))is not int or len(frames)!=obj['frameCount']or not frames:raise ValueError('alpha sequence count')
   for i,frame in enumerate(frames):
    if not isinstance(frame,dict)or type(frame.get('index'))is not int or frame['index']!=i:raise ValueError('alpha sequence order')
    for field,slot in (('rawAssetId','source'),('alphaAssetId','alpha')):
     aid=frame.get(field)
     if not isinstance(aid,str)or not re.fullmatch('[0-9a-f]{64}\\.png',aid):raise ValueError('alpha sequence asset')
     if field=='alphaAssetId':add(stem+'/'+slot+'-'+str(i),aid) # raw remains owned by its sequence manifest
  elif path.startswith('animation-sequences/'):
   # Explicit raw slots; not a video or a completed processed frame set.
   if obj.get('schemaVersion')!='ngs.animation-native-png-sequence.v1':raise ValueError('raw sequence schema')
   frames=obj.get('frames')
   if not isinstance(frames,list)or type(obj.get('frameCount'))is not int or len(frames)!=obj['frameCount']or not frames:raise ValueError('raw sequence count')
   for i,frame in enumerate(frames):
    if not isinstance(frame,dict)or type(frame.get('index'))is not int or frame['index']!=i:raise ValueError('raw sequence order')
    aid=frame.get('assetId')
    if not isinstance(aid,str)or not re.fullmatch('[0-9a-f]{64}\\.png',aid)or frame.get('sha256')!=aid[:-4]or frame.get('mimeType')!='image/png':raise ValueError('raw sequence asset')
    add(stem+'/raw-'+str(i),aid)
  elif path.startswith(directional.NAMESPACE):
   for i,frame in enumerate(directional.validate(character_id,path,obj,workflow=obj.get('schemaVersion')==directional.WORKFLOW_SCHEMA)):
    add(stem+'/pixel-'+str(i),frame['assetId'])
  elif path.startswith('animation-processed/'):
   # Native processed pixels own independent slots. Native raw/alpha inputs
   # already have their own immutable asset slots and remain lineage refs.
   if obj.get('schemaVersion')!='ngs.animation-pixel-set-candidate.v1':raise ValueError('processed sequence schema')
   directions=obj.get('directions')
   if not isinstance(directions,dict)or set(directions)!={'n','ne','e','se','s','sw','w','nw'}:raise ValueError('processed sequence directions')
   for direction,row in directions.items():
    frames=row.get('frames')if isinstance(row,dict)else None
    if not isinstance(frames,list)or not frames or type(row.get('frameCount'))is not int or len(frames)!=row['frameCount']:raise ValueError('processed sequence count')
    for i,frame in enumerate(frames):
     if not isinstance(frame,dict)or type(frame.get('index'))is not int or frame['index']!=i:raise ValueError('processed sequence order')
     if any(not isinstance(frame.get(k),str)or not re.fullmatch('[0-9a-f]{64}\\.png',frame[k])for k in ('assetId','rawAssetId','alphaAssetId')):raise ValueError('processed sequence asset')
     add(stem+'/'+direction+'/pixel-'+str(i),frame['assetId'])
  elif path.startswith('animation-frames/'):
   if obj.get('schemaVersion')=='ngs.animation-pixel-set-candidate.v1':raise ValueError('native processed scope')
   for direction,d in obj.get('directions',{}).items():
    for frame in d['frames']:
     i=frame['index']
     if type(i)is not int or i<0:raise ValueError('frame index')
     add(stem+'/'+direction+'/pixel-'+str(i),frame.get('assetId'))
     # Raw source belongs to the full frameset, not duplicated in half output.
     rawstem=stem.removesuffix('/half')
     add(rawstem+'/'+direction+'/rgba-'+str(i),frame.get('rawAssetId'))
     add(rawstem+'/'+direction+'/alpha-'+str(i),frame.get('alphaAssetId'))
 refs=set(re.findall(r'[0-9a-f]{64}\.(?:png|jpg|webp|mp4)',json.dumps(documents)))
 owned={x['assetId']for x in slots.values()}
 result={'schemaVersion':'npc-owned-assets.plan.v1','characterId':character_id,'basisHash':digest(documents),'slots':slots,'nonSlotReferences':sorted(refs-owned),'policy':'Non-slot references require explicit provenance/dependency classification; never silently discard.'}
 result['planHash']=digest(result)
 return result
