"""Shape-only admission for supported aggregate envelopes; selection uses the workflow registry."""
import importlib.util
from pathlib import Path
import re
import unicodedata

_actor_spec=importlib.util.spec_from_file_location('ngs_shared_actor_contract',Path(__file__).with_name('actor_contract.py'))
_actor_contract=importlib.util.module_from_spec(_actor_spec)
_actor_spec.loader.exec_module(_actor_contract)
_story_spec=importlib.util.spec_from_file_location('ngs_shared_story_contract',Path(__file__).with_name('story_contract.py'))
_story_contract=importlib.util.module_from_spec(_story_spec)
_story_spec.loader.exec_module(_story_contract)

def valid_portrait_direction_repair(request):
 def m(pattern,value):return type(value) is str and re.fullmatch(pattern,value) is not None
 if type(request) is not dict or set(request)!={'schemaVersion','projectId','npcId','portrait','target'}:return False
 if request['projectId']!='binari' or request['schemaVersion']!='ngs.npc-portrait-regenerate-direction' or not m(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request['npcId']):return False
 pin=request['portrait']
 if type(pin)is not dict or set(pin)!={'sourceId','sourceSha256','officialRequestId'} or not m(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',pin['sourceId']) or not m(r'[0-9a-f]{64}',pin['sourceSha256']) or not m(r'request\.official\.[0-9a-f]{64}',pin['officialRequestId']):return False
 target=request['target']
 return (type(target)is dict and set(target)=={'direction','sha256'} and
         target['direction'] in ('n','ne','se','s','sw','nw') and m(r'[a-f0-9]{64}',target['sha256']))

def validate_aggregate(request,request_type):
 schema=request.get('schemaVersion')

 if request_type=='npc.design.generate':
  def match(pattern,value):return type(value)is str and re.fullmatch(pattern,value) is not None
  kind=request.get('kind');intent=request.get('intent')
  core={'schemaVersion','projectId','kind','intent'}
  if kind=='portrait' and 'name' in request:
   name=request['name']
   if (type(name)is not str or not 1<=len(name)<=100 or name.strip().strip('\ufeff')!=name or
       re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',name)):
    raise ValueError('NGS_NPC_DESIGN_INVALID')
   core.add('name')
  if kind=='variant' and 'propReference' in request:
   prop=request['propReference']
   if (type(prop)is not dict or set(prop)!={'propId','revision','sha256','imageSha256'} or
       not match(r'[a-z0-9]+(?:[-._][a-z0-9]+)*',prop['propId']) or not 2<=len(prop['propId'])<=80 or
       type(prop['revision'])is not int or not 1<=prop['revision']<=2**53-2 or
       not all(match(r'[a-f0-9]{64}',prop[k]) for k in ('sha256','imageSha256'))):
    raise ValueError('NGS_NPC_DESIGN_INVALID')
   core.add('propReference')
  if (schema!='ngs.npc-design-generate' or request.get('projectId')!='binari' or kind not in ('original','variant','portrait','representative') or
      set(request)!=(core if kind=='original' else core|{'npcId','source'}) or
      type(intent)is not str or not 1<=len(intent)<=2000 or intent.strip()!=intent or
      re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]',intent) or len(intent.encode())>6000):
   raise ValueError('NGS_NPC_DESIGN_INVALID')
  if kind!='original':
   source=request['source']
   allowed=r'(?:cutout|variant)-[a-f0-9]{64}'
   if kind=='portrait':allowed+=r'|named-portrait/[a-z0-9][a-z0-9_-]{0,47}|portrait/(?:representative|idle|combat)/portrait'
   elif kind=='representative':allowed=r'named-portrait/design-[a-f0-9]{40}'
   if (not match(r'(?:npc|character)[.][A-Za-z0-9][A-Za-z0-9._-]{0,120}',request['npcId']) or type(source)is not dict or
       set(source)!={'id','sha256'} or not match(allowed,source['id']) or
       not match(r'[a-f0-9]{64}',source['sha256'])):
    raise ValueError('NGS_NPC_DESIGN_INVALID')
  return

 if request_type=='cinematic.source.generate':
  def m(pattern,value):return type(value)is str and re.fullmatch(pattern,value) is not None
  def clean(v,n,k):return (type(v)is str and 1<=len(v)<=n and v.strip()==v and
       not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]|\bembedding:',v,re.I) and len(v.encode())<=k)
  if (schema!='ngs.cinematic-source-generate.v1' or request.get('projectId')!='binari' or
      set(request)-{'references'}!={'schemaVersion','projectId','title','prompt'} or
      not clean(request['title'],120,480) or not clean(request['prompt'],2000,4000)):
   raise ValueError('NGS_CINEMATIC_PAYLOAD_INVALID')
  if 'references' not in request:return
  v=request['references']; H=r'[a-f0-9]{64}'
  if type(v)is not dict or set(v)-{'images'}!={'backgroundSha256','characters','story'}:raise ValueError('NGS_CINEMATIC_PAYLOAD_INVALID')
  bg,chars,story=v['backgroundSha256'],v['characters'],v['story']
  if (bg is not None and not m(H,bg) or type(chars)is not list or len(chars)>4 or
      not all(type(c)is dict and set(c)=={'npcId','portraitSha256'} and m(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',c['npcId'])
              and m(H,c['portraitSha256']) for c in chars) or len({c['npcId'] for c in chars})!=len(chars) or
      bg is None and not chars and story is None):
   raise ValueError('NGS_CINEMATIC_PAYLOAD_INVALID')
  if story is not None and (type(story)is not dict or set(story)!={'storyId','revision','beatIds'} or
      not m(r'request\.official\.[a-f0-9]{64}',story['storyId']) or type(story['revision'])is not int or not 1<=story['revision']<2**53 or
      type(story['beatIds'])is not list or len(story['beatIds'])>24 or not all(m(r'[a-z][a-z0-9_-]{0,63}',b) for b in story['beatIds']) or
      len(set(story['beatIds']))!=len(story['beatIds'])):raise ValueError('NGS_CINEMATIC_PAYLOAD_INVALID')
  if 'images' in v:
   fields={'background-composite':('bundleId','revision','officialRequestId','sha256'),
           'prop':('propId','revision','sha256','assetSha256'),'portrait':('npcId','posePreset','sha256')}
   def valid_image(p):
    if type(p)is not dict or type(p.get('kind'))is not str or p['kind'] not in fields:return False
    k=p['kind']
    if set(p)!={'kind',*fields[k]} or not m(H,p['sha256']):return False
    if k=='portrait':
     return m(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',p['npcId']) and m(r'(?:representative|idle|combat|named-[a-z0-9][a-z0-9_-]{0,47})',p['posePreset'])
    if not (type(p['revision'])is int and 1<=p['revision']<2**53):return False
    if k=='prop':
     return m(r'[a-z0-9]+(?:[-._][a-z0-9]+)*',p['propId']) and 2<=len(p['propId'])<=80 and m(H,p['assetSha256'])
    return m(r'background[.]layers[.][a-f0-9]{64}',p['bundleId']) and m(r'request[.]official[.][a-f0-9]{64}',p['officialRequestId'])
   images=v['images']
   if not (bg is None and not chars and story is not None and len(story['beatIds'])==1 and
           type(images)is list and 1<=len(images)<=12 and all(valid_image(p) for p in images) and
           len({p.get('assetSha256',p['sha256']) for p in images})==len(images)):
    raise ValueError('NGS_CINEMATIC_PAYLOAD_INVALID')
  return

 if request_type=='npc.animation.spritesheet':
  def match(pattern,value):return type(value)is str and re.fullmatch(pattern,value) is not None
  name=request.get('name');prompt=request.get('motionPrompt');variants=request.get('variants')
  core={'schemaVersion','projectId','npcId','name','portraitName'}
  pose=request.get('portraitName')
  from_v2v='v2vItemId' in request
  if from_v2v:
   branch=(set(request)==core|{'v2vItemId'}|({'v2vFrameCount'} if 'v2vFrameCount' in request else set()) and type(request.get('v2vFrameCount',16)) is int and request.get('v2vFrameCount',16) in (9,12,16) and match(r'animation\.[a-f0-9]{64}',request['v2vItemId'])
           and match(r'(?:standard-representative|named-[a-z0-9][a-z0-9_-]{0,47})',pose))
  else:
   branch=(set(request)==core|{'variants','motionPrompt'} and match(r'(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',pose)
       and type(variants)is list and 1<=len(variants)<=2 and all(v in ('quarter','pixel') for v in variants)
       and len(set(variants))==len(variants) and type(prompt)is str and prompt and prompt.strip()==prompt
       and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]',prompt)
       and len(prompt.encode('utf-16-le'))<=2000 and len(prompt.encode())<=2000)
  if (not branch or schema!='ngs.npc-animation-spritesheet.v1' or request.get('projectId')!='binari'
      or not match(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request.get('npcId'))
      or type(name)is not str or not name or name.strip()!=name or re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]',name)
      or len(name.encode('utf-16-le'))>180):
   raise ValueError('NGS_NPC_SPRITESHEET_PAYLOAD_INVALID')
  return
 if request_type=='npc.animation.i2v':
  pin=request.get('portrait')
  def match(pattern,value):return type(value)is str and re.fullmatch(pattern,value) is not None
  path_pattern=r'npcs/([A-Za-z0-9][A-Za-z0-9._-]{0,127})/assets/portraits/(?:expansions/(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})|production/[a-z0-9][a-z0-9_-]{0,47})/(?:n|ne|se|s|sw|nw)/(?:original|quarter|pixel|sprite-quarter|sprite-pixel)\.png'
  ref=pin.get('referencePath') if type(pin)is dict else None
  path_match=re.fullmatch(path_pattern,ref) if type(ref)is str else None
  new_pin=path_match is not None and set(pin)=={'referencePath','sha256'} and path_match[1]==request.get('npcId')
  name=request.get('name');prompt=request.get('motionPrompt')
  if (schema!='ngs.npc-animation-i2v.v1' or (set(request)-{'seed','fps','steps','frameCount'})!={'schemaVersion','projectId','npcId','name','portrait','motionPrompt'} or
      ('frameCount' in request and (type(request['frameCount']) is not int or request['frameCount'] not in range(17,82,4))) or
      ('fps' in request and (type(request['fps']) is not int or request['fps'] not in (16,24))) or
      ('steps' in request and (type(request['steps']) is not int or request['steps'] not in (4,8,12,16,20))) or
      ('seed' in request and (type(request['seed']) is not int or not 0<=request['seed']<2**48)) or
      request.get('projectId')!='binari' or not match(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',request.get('npcId')) or
      not new_pin or not match(r'[0-9a-f]{64}',pin['sha256']) or
      type(name)is not str or not name or name.strip()!=name or re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',name) or len(name.encode('utf-16-le'))>180 or
      type(prompt)is not str or not prompt or prompt.strip()!=prompt or re.search(r'\bembedding:|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]',prompt,re.I) or
      len(prompt.encode('utf-16-le'))>2000 or len(prompt.encode())>2000):
   raise ValueError('NGS_NPC_I2V_PAYLOAD_INVALID')
  return
 if request_type=='npc.portrait.regenerate-direction':
  if not valid_portrait_direction_repair(request):raise ValueError('NPC_PORTRAIT_DIRECTION_REPAIR_INVALID')
  return
 if request_type in ('npc.animation.regenerate','npc.animation.generate-named'):
  named=request_type=='npc.animation.generate-named'
  pin=request.get('portrait');motions=request.get('motionSelection')
  has_presentations='presentations' in request
  if has_presentations:
   sources=request['presentations']
   if not (named and schema=='ngs.npc-animation.generate.v4' and type(sources)is list and 1<=len(sources)<=2
       and all(x in ('quarter','pixel') for x in sources) and len(set(sources))==len(sources)):
    raise ValueError('NPC_NAMED_ANIMATION_REQUEST_INVALID')
  if (schema not in (('ngs.npc-animation.generate.v1','ngs.npc-animation.generate.v2','ngs.npc-animation.generate.v3','ngs.npc-animation.generate.v4') if named else ('ngs.npc-animation.regenerate.v3',)) or set(request)!=({'schemaVersion','projectId','npcId','motionSelection','portrait'}|({'animationNames'} if named else set())|({'presentations'} if has_presentations else set())) or
      request.get('projectId')!='binari' or not isinstance(request.get('npcId'),str) or
      not re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request['npcId']) or
      type(pin)is not dict or set(pin)!={'sourceId','sourceSha256','officialRequestId'} or
      not all(isinstance(x,str) for x in pin.values()) or
      not re.fullmatch(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',pin['sourceId']) or
      not re.fullmatch(r'[a-f0-9]{64}',pin['sourceSha256']) or not re.fullmatch(r'request\.official\.[a-f0-9]{64}',pin['officialRequestId']) or
      type(motions)is not list or not motions or any(type(x)is not dict or set(x)!={'presetId','posePreset','assetSetSha256'}
       or not isinstance(x['presetId'],str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',x['presetId'])
       or x['posePreset'] not in ('idle','combat') or not isinstance(x['assetSetSha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',x['assetSetSha256']) for x in motions)
      or len({x['presetId'].lower() for x in motions})!=len(motions)):
   raise ValueError('NPC_EXPANSION_ANIMATION_REQUEST_INVALID')
  if named:
   names=request['animationNames'];seen=set()
   dual=schema in ('ngs.npc-animation.generate.v2','ngs.npc-animation.generate.v3','ngs.npc-animation.generate.v4')
   if dual and len(motions)!=1:raise ValueError('NPC_NAMED_ANIMATION_REQUEST_INVALID')
   if type(names)is not list or len(names)!=len(motions):raise ValueError('NPC_NAMED_ANIMATION_REQUEST_INVALID')
   for motion,item in zip(motions,names):
    if type(item)is not dict or set(item)!={'name','presetId'} or item['presetId']!=motion['presetId']:
     raise ValueError('NPC_NAMED_ANIMATION_REQUEST_INVALID')
    name=item['name']
    if (type(name)is not str or not name or re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\\/\ud800-\udfff]',name)
        or len(name.encode('utf-16-le'))>(180 if dual else 200) or name!=unicodedata.normalize('NFC',name.strip()) or name.lower() in seen):
     raise ValueError('NPC_NAMED_ANIMATION_REQUEST_INVALID')
    seen.add(name.lower())
  return
 if request_type=='background.vision.workflow':
  limits={'title':105,'timeOfDay':80,'season':80,'mood':160,'color':120,'location':160,'requirements':900,'additionalNotes':900,'spiritualRequirements':900}
  pin=request.get('sourceSceneSha256')
  if (schema!='ngs.background-vision-workflow.v1' or request.get('projectId')!='binari' or
      set(request)-{'sourceSceneSha256'}!={'schemaVersion','projectId',*limits} or
      any(type(request[k])is not str or not (0 if k=='additionalNotes' else 1)<=len(request[k])<=limit or
          request[k]!=request[k].strip() for k,limit in limits.items()) or
      'sourceSceneSha256' in request and (type(pin)is not str or not re.fullmatch('[a-f0-9]{64}',pin))):
   raise ValueError('BACKGROUND_GENERATION_REQUEST_INVALID')
  return
 if request_type=='background.pixel.workflow':
  limits={'title':105,'timeOfDay':80,'season':80,'mood':160,'color':120,'location':160,'requirements':900,'additionalNotes':900}
  optional={'sourceSceneSha256'} if schema=='ngs.background-pixel-workflow.v2' else set()
  actual=set(request)
  if (schema not in ('ngs.background-pixel-workflow.v1','ngs.background-pixel-workflow.v2') or
      request.get('projectId')!='binari' or actual-optional!={'schemaVersion','projectId',*limits} or
      any(type(request[k])is not str or not (0 if k=='additionalNotes' else 1)<=len(request[k])<=limit or
          request[k]!=request[k].strip() for k,limit in limits.items()) or
      'sourceSceneSha256' in request and (type(request['sourceSceneSha256'])is not str or not re.fullmatch('[a-f0-9]{64}',request['sourceSceneSha256']))):
   raise ValueError('BACKGROUND_GENERATION_REQUEST_INVALID')
  return
 if request_type=='background.animation.workflow':
  refs=request.get('references');anchor=request.get('backgroundSha256')
  split=schema=='ngs.background-animation-workflow.v4'
  permitted={'normal','spiritual'} if split else {'spiritual','pixel'} if schema=='ngs.background-animation-workflow.v3' else {'cinematic','pixel'}
  if (schema not in ('ngs.background-animation-workflow.v2','ngs.background-animation-workflow.v3','ngs.background-animation-workflow.v4') or
      set(request)!={'schemaVersion','projectId','backgroundSha256','references','motionPrompt','playback'} or request.get('projectId')!='binari' or
      type(anchor)is not str or not re.fullmatch('[a-f0-9]{64}',anchor) or type(refs)is not dict or not refs or split and len(refs)!=1 or not set(refs)<=permitted or
      any(type(x)is not str or not re.fullmatch('[a-f0-9]{64}',x) for x in refs.values()) or len(set(refs.values()))!=len(refs) or
      type(request['motionPrompt'])is not str or not request['motionPrompt'].strip() or type(request['playback'])is not dict):
   raise ValueError('BACKGROUND_ANIMATION_REQUEST_INVALID')
  if split and (request['playback']!={'durationFrames':17,'speedCurve':[{'frame':0,'rate':1}],'cameraCurve':[{'frame':0,'zoom':1,'x':.5,'y':.5}]} or
      not request['motionPrompt'].startswith('Continuous seamless ambient loop, static camera. ')):
   raise ValueError('BACKGROUND_ANIMATION_REQUEST_INVALID')
  return
 if request_type=='npc.workflow':
  char=request.get('character'); refs=request.get('sourceRefs')
  if (schema!='ngs.npc-one-stop.basic.v2' or set(request)!={'schemaVersion','projectId','intent','character','sourceRefs'} or
      request.get('projectId')!='binari' or not isinstance(request.get('intent'),str) or not 5<=len(request['intent'])<=3500 or
      not request['intent'].strip() or not isinstance(char,dict) or set(char)!={'npcId','name','slug','role','actId','chapterId'} or
      not all(isinstance(char[k],str) and char[k].strip() for k in char) or char['npcId']!='npc.'+char['slug'] or
      not re.fullmatch(r'[a-z0-9][a-z0-9._-]{1,79}',char['slug']) or char['actId'] not in ('act1','act01') or
      not re.fullmatch(r'(?:ch|chapter0)[1-5]',char['chapterId']) or len(char['name'])>60 or len(char['role'])>300 or
      not isinstance(refs,list) or not refs or any(not isinstance(x,str) or not 1<=len(x)<=300 or not x.strip() for x in refs)):
   raise ValueError('NPC_REPRESENTATIVE_ONLY_REQUEST_INVALID')
  return
 if request_type=='npc.portrait.add':
  auto=schema=='ngs.npc-portrait-add'
  fields={'schemaVersion','projectId','npcId','name','requirements'}|(set() if auto else {'key'})
  if (not auto or set(request)!=fields or
      request.get('projectId')!='binari' or not isinstance(request.get('npcId'),str) or not re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request['npcId']) or
      (not auto and (not isinstance(request.get('key'),str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,47}',request['key']) or
       re.fullmatch('con|prn|aux|nul|com[1-9]|lpt[1-9]',request['key']))) or
      any(not isinstance(request.get(k),str) or not 1<=len(request[k])<=limit or request[k]!=request[k].strip()
          for k,limit in (('name',100),('requirements',3500)))):
   raise ValueError('NPC_NAMED_PORTRAIT_REQUEST_INVALID')
  return
 if schema=='ngs.npc-portrait-cascade.v1':
  required={'schemaVersion','projectId','requestType','intent','characterRef','incarnation','resultCount','setActive','posePreset'}
  if ('includeCombat'in request and type(request['includeCombat'])is not bool) or set(request)-{'includeCombat'}!=required or request.get('requestType')!=request_type or request_type!='npc.regenerate-portrait-set' or request.get('projectId')!='binari' or request.get('posePreset')!='representative' or type(request.get('resultCount'))is not int or request['resultCount']!=1 or request.get('setActive')is not False or not isinstance(request.get('intent'),str) or len(request['intent'].strip())<5:raise ValueError('NPC_PORTRAIT_CASCADE_REQUEST_INVALID')
  if not isinstance(request.get('incarnation'),str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,180}',request['incarnation']):raise ValueError('NPC_PORTRAIT_CASCADE_INCARNATION_INVALID')
  ref=request.get('characterRef')
  if not isinstance(ref,dict) or set(ref)!={'npcId','npcRevision','snapshotId','characterHash','activePortraitId'}:raise ValueError('NPC_PORTRAIT_CASCADE_REFERENCE_INVALID')
  for field in ('npcId','snapshotId'):
   if not isinstance(ref.get(field),str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',ref[field]):raise ValueError('NPC_PORTRAIT_CASCADE_REFERENCE_INVALID')
  if type(ref.get('npcRevision'))is not int or ref['npcRevision']<0 or not isinstance(ref.get('characterHash'),str) or not re.fullmatch('[0-9a-f]{64}',ref['characterHash']) or (ref.get('activePortraitId')is not None and not isinstance(ref['activePortraitId'],str)):raise ValueError('NPC_PORTRAIT_CASCADE_REFERENCE_INVALID')
  return
 allowed={'schemaVersion','projectId','mode','intent','character','sourceRefs'}
 if set(request)-{'requestType'}!=allowed or ('requestType'in request and request['requestType']!=request_type) or request.get('mode')!='aggregate' or not isinstance(request.get('intent'),str) or not request['intent'].strip():raise ValueError('NPC_WORKFLOW_ACCEPTED_REQUEST_REQUIRED')

def validate_pose_selection(request, stages=None, mode='single'):
 """Structured pose is authoritative; legacy requests without it remain valid."""
 if 'posePreset' not in request:return
 pose=request['posePreset']
 if pose not in ('representative','combat','idle'):raise ValueError('NPC_PORTRAIT_POSE_INVALID')
 if request.get('schemaVersion')=='ngs.motion-preset-registration.v1':
  template=request.get('templateProof')
  if template is not None and (template!={'sourceHash': '69591853d817488edaa8fd9bf8fc1d821eaeaf789f8627b3cd23b41c4ed67997', 'rendererHash': '4b5407e0a5fa192c95fec5a1504b3608577a6f663c7ff89ce98f87d3cbb6cb32', 'templateId': 'quaternius-walk-loop-v1', 'requestHash': '4014365e0c7d1ce1a02709328625570f2323802cea2f358efe696846fe2000fc', 'sourceAction': 'Walk_Loop', 'sourceRange': [0, 32], 'cycleCount': 1, 'license': 'CC0-1.0', 'sourceUrl': 'https://quaternius.com/packs/universalanimationlibrary.html', 'visualQuality': 'requires-review-after-render', 'modelCalls': 0} or request.get('cycleConfirmed')is not False or request.get('presetId')!='walk' or pose!='idle'):raise ValueError('MOTION_TEMPLATE_PROOF_INVALID')
  fields={'schemaVersion','projectId','presetId','label','posePreset','intent','cycleConfirmed','directions'} | ({'templateProof'} if template is not None else set())
  if set(request)!=fields or request.get('projectId')!='binari' or pose not in ('combat','idle') or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',str(request.get('presetId',''))) or not isinstance(request.get('label'),str) or not request['label'].strip() or not isinstance(request.get('intent'),str) or not 3<=len(request['intent'].strip())<=4000 or (template is None and request.get('cycleConfirmed')is not True):raise ValueError('MOTION_PRESET_REGISTRATION_INVALID')
  rows=request['directions']
  if not isinstance(rows,list) or len(rows)!=8 or {v.get('direction')for v in rows if isinstance(v,dict)}!={'n','ne','e','se','s','sw','w','nw'}:raise ValueError('MOTION_PRESET_REGISTRATION_DIRECTIONS')
  for v in rows:
   if set(v)!={'direction','assetId','sha256','bytes','frameCount','fps','width','height','durationSeconds','cycleCount'} or not re.fullmatch('[a-f0-9]{64}',str(v.get('sha256',''))) or v['assetId']!=v['sha256']+'.mp4' or any(type(v[k])is not int or v[k]<=0 for k in ('bytes','frameCount','width','height')) or any(type(v[k])not in(int,float)or not v[k]>0 for k in ('fps','durationSeconds')) or type(v['cycleCount'])is not int or v['cycleCount']!=1:raise ValueError('MOTION_PRESET_REGISTRATION_CLIP')
  if template is not None and (len({v['sha256']for v in rows})!=8 or any(v['frameCount']!=33 or v['fps']!=24 or v['width']!=768 or v['height']!=432 or abs(v['durationSeconds']-33/24)>0.01 for v in rows)):raise ValueError('MOTION_TEMPLATE_TIMING_INVALID')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='motion-preset.register' or stages[0].get('workerId')!='motion-preset-registration'):raise ValueError('MOTION_PRESET_REGISTRATION_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-animation-frames-request.v1':
  if set(request)-{'scalePreset','sourceFrameSet'}!={'schemaVersion','projectId','npcId','posePreset','presetId','intent'} or request.get('scalePreset','full')not in ('full','half') or request.get('projectId')!='binari' or not isinstance(request.get('npcId'),str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',request['npcId']) or not isinstance(request.get('presetId'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',request['presetId']) or not isinstance(request.get('intent'),str) or len(request['intent'].strip())<3:raise ValueError('NPC_ANIMATION_FRAMES_REQUEST_INVALID')
  pin=request.get('sourceFrameSet')
  if request.get('scalePreset')=='half':
   if not isinstance(pin,dict) or set(pin)!={'slotKey','requestId','inputHash','contentHash'} or pin.get('slotKey')!=pose+'/'+request['presetId'] or not isinstance(pin.get('requestId'),str) or not pin['requestId'] or any(not re.fullmatch('[0-9a-f]{64}',str(pin.get(k,'')))for k in ('inputHash','contentHash')):raise ValueError('NPC_ANIMATION_FRAMES_SOURCE_SET_INVALID')
  elif pin is not None:raise ValueError('NPC_ANIMATION_FRAMES_SOURCE_SET_UNSUPPORTED')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='animation.extract-frames' or stages[0].get('workerId')!='npc-animation-frames'):raise ValueError('NPC_ANIMATION_FRAMES_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-pose-regeneration-request.v1':
  if set(request)!={'schemaVersion','projectId','npcId','posePreset','referenceType','intent','direction'} or request.get('projectId')!='binari' or not isinstance(request.get('npcId'),str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',request['npcId']) or request.get('referenceType')not in ('pixel','portrait') or request.get('direction')not in ('n','ne','e','se','s','sw','w','nw') or not isinstance(request.get('intent'),str) or not 3<=len(request['intent'].strip())<=2000:raise ValueError('NPC_POSE_REGENERATION_REQUEST_INVALID')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='pose.regenerate-one' or stages[0].get('workerId')!='npc-pose-expansion'):raise ValueError('NPC_POSE_REGENERATION_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-pose-expansion-request.v1':
  if set(request)!={'schemaVersion','projectId','npcId','posePreset','referenceType','intent'} or request.get('projectId')!='binari' or not isinstance(request.get('npcId'),str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',request['npcId']) or request.get('referenceType')not in ('pixel','portrait') or not isinstance(request.get('intent'),str) or not request['intent'].strip():raise ValueError('NPC_POSE_EXPANSION_REQUEST_INVALID')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='pose.expand-eight-directions' or stages[0].get('workerId')!='npc-pose-expansion'):raise ValueError('NPC_POSE_EXPANSION_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-animation-experiment-request.v1':
  if pose!='idle' or request.get('experimentId') not in ('eight-up-run-4x2','eight-up-run-4x2-matched-reference') or request.get('referenceType')!='pixel':raise ValueError('NPC_ANIMATION_EXPERIMENT_TARGET_INVALID')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='animation.experiment' or stages[0].get('workerId')!='npc-animation-experiment'):raise ValueError('NPC_ANIMATION_EXPERIMENT_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-animation-regeneration.v1':
  if request.get('referenceType')!='pixel':raise ValueError('ANIMATION_PIXEL_REFERENCE_REQUIRED')
  if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',str(request.get('presetId',''))) or request.get('direction')not in ('n','ne','e','se','s','sw','w','nw') or request.get('referenceType')not in ('pixel','portrait'):raise ValueError('NPC_ANIMATION_REGENERATION_TARGET_INVALID')
  if stages is not None and (mode!='single' or len(stages)!=1 or stages[0].get('id')!='animation.regenerate-from-pose' or stages[0].get('workerId')!='npc-animation'):raise ValueError('NPC_ANIMATION_REGENERATION_WORKER_MISMATCH')
  return
 if request.get('schemaVersion')=='ngs.npc-animation-request.v1':
  if request.get('referenceType')!='pixel':raise ValueError('ANIMATION_PIXEL_REFERENCE_REQUIRED')
  # Shape-only admission; the worker and PDS enforce the registered pose/preset binding.
  if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',str(request.get('presetId',''))) or request.get('direction') not in ('all','n','ne','e','se','s','sw','w','nw') or request.get('referenceType') not in ('pixel','portrait'):raise ValueError('NPC_ANIMATION_POSE_PRESET_INVALID')
  expected=('animation.generate-eight-directions','npc-animation-batch')if request.get('direction')=='all'else('animation.generate-from-pose','npc-animation')
  if stages is not None and (mode!='single' or len(stages)!=1 or (stages[0].get('id'),stages[0].get('workerId'))!=expected):raise ValueError('NPC_ANIMATION_POSE_WORKER_MISMATCH')
  return
 if stages is None:return
 portraits=[s for s in stages if s.get('workerId')=='npc-portrait']
 if mode=='single':
  if len(portraits)!=1:raise ValueError('NPC_PORTRAIT_POSE_WORKER_MISMATCH')
  if portraits[0].get('posePreset',pose)!=pose:raise ValueError('NPC_PORTRAIT_POSE_SELECTION_CONFLICT')
 elif request.get('schemaVersion')=='ngs.npc-portrait-cascade.v1':
  if [s.get('posePreset') for s in portraits]!=(['representative','combat','idle'] if request.get('includeCombat',True) else ['representative','idle']):raise ValueError('NPC_PORTRAIT_CASCADE_POSE_ORDER_INVALID')


def validate_route_request(request, contract):
 """Schema/target admission chosen by operator route metadata, never request prose.
 Source existence, authorization and CAS stay with PDS/the executing adapter.
 """
 if contract is None:return
 kind=contract.get('kind')
 def fail():raise ValueError('WORKFLOW_ROUTE_REQUEST_INVALID:'+str(kind))
 def ident(v):return isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',v) is not None
 def text(v,n=1):return isinstance(v,str) and n<=len(v.strip())<=4000
 if request.get('projectId')!='binari':fail()
 if kind in _story_contract.REQUEST:
  if not _story_contract.request(request,kind):fail()
 elif kind in _actor_contract.REQUEST:
  if not _actor_contract.request(request,kind):fail()
 elif kind in ('npc-animation-scale-up','npc-animation-scale-down'):
  pins=request.get('expected')
  def scale_match(pattern,value):return type(value) is str and re.fullmatch(pattern,value) is not None
  if (set(request)!={'schemaVersion','projectId','npcId','animationId','expected','pixelPostprocess'} or
      request.get('schemaVersion')!='ngs.npc-animation-scale.v1' or
      not scale_match(r'(?:npc|character|entity|enemy)\.[a-z0-9._-]{2,80}',request.get('npcId')) or
      not scale_match(r'animation\.[a-f0-9]{64}',request.get('animationId')) or type(pins)is not dict or
      set(pins)!={'officialRequestId','sha256'} or
      not scale_match(r'request\.official\.[a-f0-9]{64}',pins['officialRequestId']) or
      not scale_match(r'[a-f0-9]{64}',pins['sha256']) or type(request.get('pixelPostprocess')) is not bool or
      kind=='npc-animation-scale-up' and request['pixelPostprocess']):fail()
 elif kind=='npc-spritesheet-upscale':
  def match(pattern,value):return type(value) is str and re.fullmatch(pattern,value) is not None
  hashes=request.get('sourceFrameSha256')
  if (set(request)!=set('schemaVersion projectId npcId name sourceItemId direction sourceVariant sourceFrameSha256'.split())
      or request.get('schemaVersion')!='ngs.npc-animation-spritesheet-upscale'
      or not match(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request.get('npcId'))
      or not text(request.get('name')) or len(request['name'].encode('utf-16-le'))>180
      or request['name']!=request['name'].strip() or re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]',request['name'])
      or not match(r'request\.official\.[a-f0-9]{64}',request.get('sourceItemId'))
      or request.get('direction') not in ('n','ne','e','se','s','sw','w','nw') or request.get('sourceVariant')!='quarter'
      or type(hashes)is not list or len(hashes)!=16 or not all(match(r'[a-f0-9]{64}',h) for h in hashes)):fail()
 elif kind=='npc-spritesheet-frame-redraw':
  target,expected,content=(request.get(k) for k in ('target','expected','content'))
  def exact(value,fields):return type(value)is dict and set(value)==set(fields.split())
  def matches(pattern,value):return type(value)is str and re.fullmatch(pattern,value) is not None
  oid=r'request\.official\.[a-f0-9]{64}'
  if (not exact(request,'schemaVersion projectId target expected content') or request['schemaVersion']!='ngs.npc-spritesheet-frame-redraw.v1' or
      not exact(target,'root path kind') or target['root']!='canonical-files/binari/npcs' or target['kind']!='spritesheet' or
      not matches(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/'+oid+r'/(?:n|ne|e|se|s|sw|w|nw)/(?:(?:quarter|source)/frames/raw|pixel/frames/pixel)-(?:[0-9]|1[0-5])\.png',target['path']) or
      not exact(expected,'revision officialRequestId') or type(expected['revision'])is not int or not 1<=expected['revision']<2**53-1 or not matches(oid,expected['officialRequestId']) or
      not exact(content,'sha256 previousSha256 motionPrompt') or not matches(r'[a-f0-9]{64}',content['sha256']) or
      not (content['previousSha256'] is None if target['path'].endswith('-0.png') else matches(r'[a-f0-9]{64}',content['previousSha256']))):fail()
  prompt=content['motionPrompt']
  if (type(prompt)is not str or not 1<=len(prompt)<=1000 or prompt!=prompt.strip() or
      re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]',prompt) or len(prompt.encode())>2000):fail()
 elif kind=='portrait-direction-repair':
  if not valid_portrait_direction_repair(request):fail()
 elif kind=='eight-way-portrait':
  rows=request.get('portraits')
  if (set(request)!={'schemaVersion','projectId','npcId','portraits'} or request.get('schemaVersion')!='ngs.npc-portrait-six-way' or
      not isinstance(request.get('npcId'),str) or not re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',request['npcId']) or
      not isinstance(rows,list) or not 1<=len(rows)<=32 or
      any(type(x)is not dict or set(x)!={'id','sha256'} or not isinstance(x['id'],str) or
       not re.fullmatch(r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})',x['id']) or
       not isinstance(x['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',x['sha256']) for x in rows) or len({x['id'] for x in rows})!=len(rows)):
   fail()
 elif kind=='category':
  required={'schemaVersion','projectId','npcId','categoryId','baseRevision','intent'}
  optional={'operation','idempotencyKey','mode','incarnationId','candidateCount','resultMode','planningRole'}
  if not required<=set(request) or set(request)-required-optional or request['schemaVersion']!='npc-category-request.v1' or not ident(request['npcId']) or type(request['baseRevision'])is not int or request['baseRevision']<1 or not text(request['intent'],5):fail()
  mode=request.get('mode','add' if request['categoryId'] is None else 'modify')
  if mode!=contract['mode'] or (mode=='add' and request['categoryId'] is not None) or (mode=='modify' and not ident(request['categoryId'])):fail()
  if 'operation'in request and request['operation']!='npc-category-submit':fail()
  if 'candidateCount'in request and (type(request['candidateCount'])is not int or request['candidateCount']!=1):fail()
  if 'incarnationId'in request and not ident(request['incarnationId']):fail()
  if 'planningRole'in request and request['planningRole']not in ('portrait.representative','portrait.combat','portrait.idle'):fail()
 elif kind=='category-delete':
  if set(request)!={'schemaVersion','projectId','npcId','categoryId','baseRevision'} or request['schemaVersion']!='npc-category-delete.v1' or not ident(request['npcId']) or not ident(request['categoryId']) or type(request['baseRevision'])is not int or request['baseRevision']<1:fail()
 elif kind=='npc-field-edit':
  fields={'schemaVersion','projectId','requestId','npcId','field','value','baseRevision','expectedCharacterHash','incarnationId','userEvidence'}
  if set(request)!=fields or request['schemaVersion']!='ngs.npc-field-edit-request.v1' or not ident(request['requestId']) or not ident(request['npcId']) or request['field']not in contract.get('allowedFields',[]) or not isinstance(request['value'],str) or not request['value'].strip() or len(request['value'])>300 or type(request['baseRevision'])is not int or request['baseRevision']<1 or not isinstance(request['expectedCharacterHash'],str) or not re.fullmatch('[a-f0-9]{64}',request['expectedCharacterHash']) or not isinstance(request['incarnationId'],str) or not request['incarnationId'].strip() or not isinstance(request['userEvidence'],str) or not request['userEvidence'].strip():fail()
 elif kind=='portrait':
  required={'schemaVersion','projectId','characterRef','intent','setActive'}
  optional={'posePreset','resultCount','outputMode','regeneratePixelOnly','reprocessPixelOnly','portraitScope'}
  if 'portraitScope'in request and (request['portraitScope']!='single' or 'posePreset'not in request):fail()
  if not required<=set(request) or set(request)-required-optional or request['schemaVersion']not in ('npc-portrait-simple.v1','npc-portrait-simple.v2') or request['setActive']is not False or not text(request['intent'],5):fail()
  if 'resultCount'in request and (type(request['resultCount'])is not int or request['resultCount']!=1):fail()
  pixel=contract.get('pixelOnly',False);reprocess=contract.get('reprocess',False)
  if any(k in request and type(request[k])is not bool for k in ('regeneratePixelOnly','reprocessPixelOnly')):fail()
  if (request.get('regeneratePixelOnly')is True)!=pixel or (request.get('reprocessPixelOnly')is True)!=reprocess:fail()
  if 'posePreset'in request:
   if request['schemaVersion']!='npc-portrait-simple.v1' or request['posePreset']not in ('representative','combat','idle') or request.get('resultCount')!=1:fail()
  elif pixel or request.get('outputMode')!='request-candidates.v2':fail()
  ref=request['characterRef']
  if not isinstance(ref,dict) or set(ref)!={'npcId','npcRevision','snapshotId','characterHash','activePortraitId'} or not ident(ref['npcId']) or type(ref['npcRevision'])is not int or ref['npcRevision']<0 or not ident(ref['snapshotId']) or not isinstance(ref['characterHash'],str) or not re.fullmatch('[a-f0-9]{64}',ref['characterHash']) or (ref['activePortraitId']is not None and not ident(ref['activePortraitId'])):fail()
 else:raise ValueError('WORKFLOW_ROUTE_CONTRACT_UNKNOWN')
