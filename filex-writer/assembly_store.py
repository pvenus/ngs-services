"""Atomic assembly publication on the existing cinematic store and lock."""
import base64,binascii,hashlib,json,os,re,stat
from assembly_contract import LIMIT,OID,V3,V4,SPIRIT_TYPE,payload,definitions_preserved,int_range,keys,match,playable,state,wire,MAX_REV,puzzles,story_targets,affected_conditions_exist,condition_index,milestone_index
from map_store import map_base,read_revision,REVISION,deletion_marker
from server import Conflict
from media_store import cinematic_item_get_catalog as get_catalog,cinematic_item_latest_only as latest_only,cinematic_item_updating as updating

ASSEMBLY='/v1/workflow/assemblies'
ASSEMBLY_DELETE_ROOT='canonical-files/binari/assemblies'

def need(ok):
    if not ok:raise ValueError('ASSEMBLY_STORAGE_INVALID')
def base(store,aid):
    need(match(aid,OID))
    root=store.layout_path('assemblies');p=root/aid
    need(not root.is_symlink() and not p.is_symlink())
    return p
def retirement(store,aid):
    need(match(aid,OID))
    root=store.root/'.assembly-deleted';p=root/(aid+'.json')
    need(not root.is_symlink() and not p.is_symlink())
    return p

def remove_assembly_folder(store,command):
    from types import SimpleNamespace
    from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
    try:
        need(keys(command,('operationId','target','expected')))
        t=validate_target(command['target']);pin=command['expected']
        need(t['root']==ASSEMBLY_DELETE_ROOT and t['kind']=='directory' and match(t['path'],OID) and
             match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}') and keys(pin,('revision','officialRequestId')) and
             int_range(pin['revision'],1,MAX_REV) and match(pin['officialRequestId'],OID))
    except (TypeError,ValueError,KeyError) as exc:raise PinnedDeleteRejected('assembly delete binding') from exc
    aid=t['path'];frozen_command=wire(command)+b'\n'
    with store.lock():
        try:
            p=base(store,aid);marker=retirement(store,aid)
            try:frozen=store._read(marker,4096)
            except FileNotFoundError:frozen=None
            if frozen is not None:need(frozen==frozen_command)
            if p.exists():
                need(head(store,p)==pin and revision(store,p,pin['revision'])['officialRequestId']==pin['officialRequestId'])
            else:need(frozen is not None)
        except (FileNotFoundError,NotADirectoryError,ValueError) as exc:
            raise PinnedDeleteRejected('stale assembly before moving') from exc
        with updating(store,'assemblies',aid):
            if frozen is None:store.write(marker,frozen_command)
            return SingleTargetDelete(SimpleNamespace(root=p.parent),ASSEMBLY_DELETE_ROOT).remove_locked(
                {'operationId':command['operationId'],'target':t})

def read(store,path,limit=LIMIT):
    need(not path.is_symlink())
    raw=store._read(path,limit)
    result=json.loads(raw)
    need(wire(result)+b'\n'==raw)
    return result
def head(store,p):
    try:v=read(store,p/'revision.json',1024)
    except FileNotFoundError:return None
    need(keys(v,('revision','officialRequestId')) and int_range(v['revision'],1,MAX_REV) and match(v['officialRequestId'],OID))
    return v
def revision(store,p,n):
    need(int_range(n,1,MAX_REV))
    row=read(store,p/f'{n}.json')
    need(state(row) and row['assemblyId']==p.name and row['revision']==n)
    return row
def map_state(store,v):
    need(keys(v,('mapId',)) or keys(v,('mapId','revision','officialRequestId')))
    mid=v['mapId'];p=map_base(store,mid)
    if deletion_marker(store,mid).exists():raise FileNotFoundError('map retired')
    catalog=get_catalog(store,'maps')
    recorded=None if catalog is None else catalog['entries'].get(mid)
    if 'revision' in v:
        need(int_range(v['revision'],1,MAX_REV) and match(v['officialRequestId'],OID))
        if latest_only(store,'maps') and (recorded is None or recorded['revision']!=v['revision']):
            raise FileNotFoundError('map revision not active')
        m=read_revision(store,p,v['revision']);need(m['officialRequestId']==v['officialRequestId'])
    elif catalog is not None:
        if recorded is None:raise FileNotFoundError('map absent')
        # The published marker, not whichever fragments happen to be present,
        # selects the current original. Never fall back to an older revision.
        m=read_revision(store,p,recorded['revision'])
    else:
        ns=[int(x.stem) for x in p.iterdir() if match(x.name,REVISION)]
        if not ns:raise FileNotFoundError('map absent')
        m=read_revision(store,p,max(ns))
    return m
def call(store,operation,body):
    need(type(body)is dict)
    expected=None; generation=None
    if operation=='publish' and keys(body,('generation','state')):
        generation=body['generation'];body=body['state']
        need(payload(generation,'assembly.generate') and generation['schemaVersion'] in (V3,V4) and state(body) and body['revision']==1 and
             body['title']==generation['title'] and body['map']['mapId']==generation['mapId'] and
             [(x['id'],x['type']) for x in body['puzzles']]==[(x['id'],x['type']) for x in generation['puzzles']] and
             all(x['type']!=SPIRIT_TYPE or (x['bindings']['spirit']==p['prop'] and 'scale' in x)
                 for x,p in zip(body['puzzles'],generation['puzzles'])) and
             all(('definition' in x)==(generation['schemaVersion']==V4) for x in body['puzzles']))
    if operation=='metadata-update':
        need(keys(body,('expected','state')) and keys(body['expected'],('revision','officialRequestId')) and
             int_range(body['expected']['revision'],1,MAX_REV-1) and match(body['expected']['officialRequestId'],OID))
        expected=body['expected'];body=body['state'];operation='publish'
        need(state(body) and body['revision']==expected['revision']+1)
    with store.lock():
        if operation=='map':return map_state(store,body)
        if operation=='list':
            need(not body)
            root=store.layout_path('assemblies');need(not root.is_symlink())
            rows=[]
            if root.is_dir():
                for p in root.iterdir():
                    if not match(p.name,OID):continue
                    if retirement(store,p.name).exists():continue
                    p=base(store,p.name);h=head(store,p)
                    if h:rows.append(revision(store,p,h['revision']))
            rows.sort(key=lambda x:(-x['updatedAt'],x['assemblyId']))
            return {'assemblies':rows}
        if operation in ('head','revision'):
            need(keys(body,('assemblyId',) if operation=='head' else ('assemblyId','revision')))
            if retirement(store,body['assemblyId']).exists():raise FileNotFoundError('assembly retired')
            p=base(store,body['assemblyId']);h=head(store,p)
            if h is None or operation=='revision' and (
                    not int_range(body['revision'],1,h['revision']) or
                    latest_only(store,'assemblies') and body['revision']!=h['revision']):
                raise FileNotFoundError('assembly absent')
            row=revision(store,p,h['revision'] if operation=='head' else body['revision'])
            if row['revision']==h['revision']:need(row['officialRequestId']==h['officialRequestId'])
            return row
        need(operation=='publish' and state(body))
        if retirement(store,body['assemblyId']).exists():raise Conflict('assembly retired')
        p=base(store,body['assemblyId']);h=head(store,p);n=body['revision']
        if expected is not None:
            if h is not None and h['revision']==n and latest_only(store,'assemblies'):
                old=revision(store,p,n)
                if {k:v for k,v in old.items() if k!='updatedAt'}=={k:v for k,v in body.items() if k!='updatedAt'}:return old
                raise Conflict('assembly revision changed')
            if h is None or h['revision']<expected['revision'] or revision(store,p,expected['revision'])['officialRequestId']!=expected['officialRequestId']:
                raise Conflict('assembly revision changed')
            if h['revision']>=n:
                old=revision(store,p,n)
                if {k:v for k,v in old.items() if k!='updatedAt'}=={k:v for k,v in body.items() if k!='updatedAt'}:return old
                raise Conflict('assembly revision changed')
            if h!=expected:raise Conflict('assembly revision changed')
        if h and n<=h['revision']:
            old=revision(store,p,n)
            if old==body:return old
            raise Conflict('assembly revision changed')
        if n!=(h['revision']+1 if h else 1):raise Conflict('assembly revision changed')
        if h:
            previous=revision(store,p,h['revision'])
            need(previous['officialRequestId']==h['officialRequestId'] and previous['title']==body['title'] and previous['map']==body['map'])
            if not definitions_preserved(previous['puzzles'],body['puzzles']):raise Conflict('assembly definition changed')
            # Check the current map while holding the same storage lock as publication.
            m=map_state(store,{'mapId':body['map']['mapId']})
            if expected is None:
                if not puzzles(previous['puzzles'],well_only=True) or not puzzles(body['puzzles'],well_only=True):
                    raise Conflict('assembly spirit edits require file.update')
                if condition_index(previous['puzzles'])!=condition_index(body['puzzles']):
                    raise Conflict('assembly portal conditions require file.update')
                if milestone_index(previous['puzzles'])!=milestone_index(body['puzzles']):
                    raise Conflict('assembly milestone edits require file.update')
            elif not affected_conditions_exist(previous['puzzles'],body['puzzles'],m['graph']):
                raise Conflict('assembly portal condition target changed')
        else:
            need(puzzles(body['puzzles'],well_only=generation is None) and not condition_index(body['puzzles']) and not milestone_index(body['puzzles']))
            need(body['assemblyId']==body['officialRequestId'] and (generation is not None or
                 all('definition' not in x for x in body['puzzles'])))
            m=map_state(store,{'mapId':body['map']['mapId']})
            if any(m[k]!=body['map'][k] for k in ('mapId','revision','officialRequestId')):raise Conflict('assembly map pin stale')
        need(playable(m['graph'],body['puzzles']) and story_targets(body.get('storyFlow'),m['graph'],body['puzzles']))
        if body.get('bgm') and (not h or previous.get('bgm')!=body['bgm']):
            from media_store import verify_published_bgm
            try:verify_published_bgm(store,store.root.parent,body['bgm'])
            except (ValueError,OSError) as exc:raise Conflict('ASSEMBLY_BGM_PIN_UNAVAILABLE') from exc
        outro=body.get('outro')
        if outro and (not h or previous.get('outro')!=outro):
            from media_store import verify_published_bgm,validate_folder_catalog,title_read,title_safe,seq_manifest
            try:
                verify_published_bgm(store,store.root.parent,outro['bgm'])
                catalog=validate_folder_catalog(title_read(store,title_safe(store.root,'meta','content.json'),1024*1024))
                for clip in outro['clips']:
                    oid=clip['sequenceId']
                    lane=catalog['sequenceLocations'].get(oid)
                    if not lane or lane['kind']!='scene' or oid in catalog['archiveSequenceIds']:raise ValueError('outro sequence unavailable')
                    path=title_safe(store.root,'scenes',lane['sourceSha256'],'sequences',oid,'manifest.json')
                    manifest=seq_manifest(title_read(store,path,65536))
                    if manifest['officialRequestId']!=oid or manifest['sourceSha256']!=lane['sourceSha256'] or manifest['masterFps']!=16 or manifest['frameCount']!=81:raise ValueError('outro sequence format')
            except (ValueError,OSError,Conflict) as exc:raise Conflict('ASSEMBLY_OUTRO_PIN_UNAVAILABLE') from exc
        raw=wire(body)+b'\n';need(len(raw)<=LIMIT)
        target=p/f'{n}.json';need(not target.is_symlink() and not (p/'revision.json').is_symlink())
        # The head is the commit point. A non-visible orphan may be rewritten.
        with updating(store,'assemblies',body['assemblyId']):
            store.write(target,raw)
            store.write(p/'revision.json',wire({k:body[k] for k in ('revision','officialRequestId')})+b'\n')
        return body

_SCENE_GRAPH_ID=r'assembly\.scene\.[a-f0-9]{64}'
_SCENE_STATE_ID=r'state-[a-f0-9-]{36}'
def _warp_fade_fields(r):
    return ('fade',) if type(r) is dict and 'fade' in r else ()

def _valid_warp_fade(r):
    return 'fade' not in r or (keys(r['fade'],('outMs','inMs')) and
        all(type(r['fade'][k]) is int and 0<=r['fade'][k]<=30000 for k in ('outMs','inMs')))

_SCENE_PLAYER_FRAME_ID=r'actor-frame-[a-f0-9]{32}'

def _staging_keys(s):
    return tuple(k for k in ('movementLocked','onEnterActions','playerActorId','playerActorFrameId') if type(s) is dict and k in s)

def _valid_scene_staging(s):
    if 'playerActorFrameId' in s and not match(s['playerActorFrameId'],_SCENE_PLAYER_FRAME_ID):return False
    if 'playerActorId' in s and not match(s['playerActorId'],r'request[.]official[.][a-f0-9]{64}'):return False
    if 'movementLocked' in s and type(s['movementLocked']) is not bool:return False
    if 'onEnterActions' not in s:return True
    rows=s['onEnterActions']
    if type(rows) is not list or len(rows)>12:return False
    for a in rows:
        if type(a) is not dict:return False
        kind=a.get('type')
        if kind in ('align','dialogue'):
            if not keys(a,('type',)):return False
        elif kind in ('walk','fadeOut','fadeIn'):
            if not (keys(a,('type','durationMs','direction') if kind=='walk' else ('type','durationMs')) and
                    type(a['durationMs']) is int and 10<=a['durationMs']<=30000 and
                    (kind!='walk' or a['direction'] in ('n','ne','e','se','s','sw','w','nw'))):return False
        else:return False
    return True

def _scene_transition_shape(edge):
    if keys(edge,('from','to')):
        return True
    if not keys(edge,('from','to','trigger')):
        return False
    t=edge['trigger']
    shape={'prop-button':('slotId',),'prop-state':('propId','state'),
           'puzzle-signal':('puzzleId','signal'),'dialogue-complete':()}
    if type(t) is not dict or type(t.get('type')) is not str or t['type'] not in shape:
        return False
    params=shape[t['type']]
    return keys(t,('type',)+params) and all(match(t[k],r'[A-Za-z0-9_.-]{1,160}') and t[k] not in ('.','..') for k in params)


def scene_graph_layout_valid(v):
    def text(x,limit):
        return type(x) is str and 0<len(x.encode('utf-16-le',errors='surrogatepass'))//2<=limit and x==x.strip() and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',x)
    if not (keys(v,('title','initialStateId','states','transitions','references')) and text(v['title'],100) and
            type(v['states']) is list and len(v['states'])<=80 and type(v['transitions']) is list and len(v['transitions'])<=240):
        return False
    if not all(type(s) is dict and keys(s,('id','title','x','y')+tuple(k for k in ('parentId','entryStateId','exitStateId') if k in s)+_staging_keys(s)) and _valid_scene_staging(s) and match(s['id'],_SCENE_STATE_ID) and text(s['title'],80) and
               type(s['x']) is int and type(s['y']) is int and abs(s['x'])<=1_000_000 and abs(s['y'])<=1_000_000 for s in v['states']):
        return False
    by_id={s['id']:s for s in v['states']}
    ids=set(by_id)
    for s in v['states']:
        endpoint_keys=[k for k in ('entryStateId','exitStateId') if k in s]
        if 'parentId' in s:
            parent=s['parentId']
            if not match(parent,_SCENE_STATE_ID) or parent not in by_id or 'parentId' in by_id[parent] or endpoint_keys:
                return False
        elif any(not match(s[k],_SCENE_STATE_ID) or by_id.get(s[k],{}).get('parentId')!=s['id'] for k in endpoint_keys):
            return False
    if len(ids)!=len(v['states']) or (not ids and v['initialStateId'] is not None) or (ids and (type(v['initialStateId']) is not str or v['initialStateId'] not in ids or 'parentId' in by_id[v['initialStateId']])):
        return False
    refs=v['references']
    if type(refs) is not list or len(refs)>240 or not all(keys(r,('stateId','kind','id')) and type(r['stateId']) is str and
        r['stateId'] in ids and r['kind'] in ('scene','prop','cinematic','map','warp') and
        match(r['id'],r'[A-Za-z0-9][A-Za-z0-9._:-]{0,239}') for r in refs):
        return False
    if len({(r['stateId'],r['kind'],r['id']) for r in refs})!=len(refs):return False
    edges=set()
    for e in v['transitions']:
        if not _scene_transition_shape(e) or not all(type(e[k]) is str and e[k] in ids for k in ('from','to')) or e['from']==e['to'] or by_id[e['from']].get('parentId')!=by_id[e['to']].get('parentId') or (e['from'],e['to']) in edges:
            return False
        edges.add((e['from'],e['to']))
    return True

def scene_actor_bindings_valid(rows):
    import re
    def label(v,limit):
        return (type(v) is str and v==v.strip() and 0<len(v.encode('utf-16-le',errors='surrogatepass'))//2<=limit and
                not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',v))
    if type(rows) is not list or len(rows)>80:return False
    speakers=set();total=0
    for row in rows:
        if not (keys(row,('speaker','characterId','portraits')) and label(row['speaker'],60) and
                row['speaker'] not in speakers and match(row['characterId'],r'request\.official\.[a-f0-9]{64}') and type(row['portraits']) is list):
            return False
        speakers.add(row['speaker']);total+=len(row['portraits'])
        if total>240:return False
        moods=set()
        for p in row['portraits']:
            if not (keys(p,('emotion','npcId','media','sha256')) and label(p['emotion'],80) and p['emotion'] not in moods and
                    match(p['npcId'],r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}') and
                    match(p['media'],r'(?:(?:portrait|named-portrait|portrait-production)(?:/[A-Za-z0-9][A-Za-z0-9_-]{0,63}){1,4}|design/(?:original|variant/(?:cutout|variant)-[a-f0-9]{64}))') and
                    match(p['sha256'],r'[a-f0-9]{64}')):
                return False
            moods.add(p['emotion'])
    return True

def scene_cinematic_bindings_valid(bindings, ids):
    import re
    if type(bindings) is not list or len(bindings)>32:return False
    seen=set()
    def number(v, lo, hi):return type(v) is int and lo<=v<=hi
    def sha(v):return match(v,r'[a-f0-9]{64}')
    def official(v):return match(v,r'request\.official\.[a-f0-9]{64}')
    for row in bindings:
        if type(row) is not dict:return False
        optional=tuple(k for k in ('bgm','effect') if k in row)
        if not (keys(row,('stateId','fadeInMs','fadeOutMs','crossfadeMs','cuts','subtitles')+optional) and
                type(row['stateId']) is str and row['stateId'] in ids and row['stateId'] not in seen and
                all(number(row[k],0,30000) for k in ('fadeInMs','fadeOutMs','crossfadeMs')) and
                type(row['cuts']) is list and 1<=len(row['cuts'])<=12 and
                type(row['subtitles']) is list and len(row['subtitles'])<=32):
            return False
        seen.add(row['stateId']);cut_ids=set();total=0
        for cut in row['cuts']:
            if not (keys(cut,('directionId','sha256','durationMs','framing','pushPercent')) and
                    official(cut['directionId']) and cut['directionId'] not in cut_ids and sha(cut['sha256']) and
                    number(cut['durationMs'],650,30000) and cut['framing'] in ('fit','cover-to-fit','push-in') and
                    number(cut['pushPercent'],0,24)):
                return False
            cut_ids.add(cut['directionId']);total+=cut['durationMs']
        cuts=row['cuts']
        if (row['fadeInMs']>cuts[0]['durationMs'] or row['fadeOutMs']>cuts[-1]['durationMs'] or
                row['fadeInMs']+row['fadeOutMs']>total or
                len(cuts)>1 and row['crossfadeMs']>min(c['durationMs'] for c in cuts)):
            return False
        previous_end=0
        for cue in row['subtitles']:
            if not (keys(cue,('startMs','endMs','text')) and number(cue['startMs'],previous_end,total) and
                    number(cue['endMs'],cue['startMs']+1,total) and type(cue['text']) is str and
                    cue['text']==cue['text'].strip() and 0<len(cue['text'].encode('utf-16-le',errors='surrogatepass'))//2<=240 and
                    not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',cue['text'])):
                return False
            previous_end=cue['endMs']
        if 'bgm' in row:
            b=row['bgm']
            if not (keys(b,('id','sha256','gainPercent','afterGainPercent','fadeInMs','fadeOutMs','loop','loopEndMs','loopBlendMs')) and
                    (official(b['id']) or match(b['id'],r'audio\.import\.[a-f0-9]{64}')) and sha(b['sha256']) and
                    number(b['gainPercent'],1,100) and number(b['afterGainPercent'],0,b['gainPercent']) and
                    all(number(b[k],0,10000) for k in ('fadeInMs','fadeOutMs')) and type(b['loop']) is bool and
                    (number(b['loopEndMs'],0,0) and number(b['loopBlendMs'],0,0) or b['loop'] and
                     number(b['loopBlendMs'],50,3000) and number(b['loopEndMs'],4*b['loopBlendMs']+1,9007199254740991))):
                return False
        if 'effect' in row:
            e=row['effect']
            if not (keys(e,('id','sha256','minGainPercent','maxGainPercent','cycleMs')) and official(e['id']) and
                    sha(e['sha256']) and number(e['minGainPercent'],0,100) and
                    number(e['maxGainPercent'],e['minGainPercent'],100) and number(e['cycleMs'],250,15000)):
                return False
    return True


def _puzzle_authored_key(value):
    return match(value,r'[A-Za-z0-9_.-]{1,160}') and value not in ('.','..')


def _puzzle_button_index(value):
    return type(value) is int and 1<=value<=9999


def _inspection_button_states_valid(plan, in_market=False):
    rows=plan.get('buttons') if type(plan) is dict else None
    if type(rows) is not list:return True
    for row in rows:
        if type(row) is not dict:continue
        a=row.get('action')
        set_state=type(a) is dict and a.get('type')=='set-button-state'
        if not set_state and 'initialState' not in row:continue
        if not (in_market and _puzzle_button_index(row.get('index')) and _puzzle_authored_key(row.get('initialState')) and
                set_state and keys(a,('type','stateId')) and _puzzle_authored_key(a['stateId']) and
                a['stateId']!=row['initialState']):
            return False
    return True


def _memory_button_states_valid(params):
    if type(params) is not dict:return True
    bridge=params.get('stateBridge'); unlock=bridge.get('unlock') if type(bridge) is dict else None
    children=params.get('props')
    return (_inspection_button_states_valid(params.get('inspection'),True) and
            (type(children) is not list or all(type(p) is not dict or
             _inspection_button_states_valid(p.get('inspection'),True) for p in children)) and
            (type(unlock) is not dict or 'buttonState' not in unlock or _puzzle_authored_key(unlock['buttonState'])))


def scene_playback_valid(v):
    """Bound plain JSON at this boundary; the Unity compiler owns semantics."""
    import math,re
    budgets={'actions':384,'propRecipes':160,'audioCues':160}
    if not keys(v,('schemaVersion',*budgets)) or v['schemaVersion']!='ngs.scene-playback.v1':
        return False
    nodes=0
    unsafe_key=re.compile(r'(?:__proto__|constructor|prototype|localFile|fileName|filename|.*(?:path|url|uri))',re.I|re.ASCII)
    key_shape=re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}')
    controls=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f/\\\ud800-\udfff]')
    scheme=re.compile(r'^(?:[a-z]:|(?:file|https?|ftps?|sftp|smb|data|blob|ipfs):|~(?:[.\s]|$))',re.I|re.ASCII)
    resource=re.compile(r'(?:%(?:2f|5c)|\.(?:json|xml|asset|unity|bundle|png|jpe?g|svg|webp|gif|ogg|mp3|mp4|wav|m4a|mov|webm|zip|txt|csv|md|sh|ps1|bat|exe|dll|so|dylib)\s*$)',re.I)
    def value(x,depth):
        nonlocal nodes
        nodes+=1
        if depth>14 or nodes>24000:return False
        if x is None or type(x) is bool:return True
        if type(x) is int:return abs(x)<=9007199254740991
        if type(x) is float:return math.isfinite(x) and abs(x)<=9007199254740991
        if type(x) is str:
            return (len(x.encode('utf-16-le',errors='surrogatepass'))//2<=2048 and
                    not controls.search(x) and not scheme.search(x.strip()) and not resource.search(x))
        if type(x) is list:return len(x)<=384 and all(value(y,depth+1) for y in x)
        if type(x) is dict:
            return len(x)<=384 and all(type(k) is str and key_shape.fullmatch(k) and not unsafe_key.fullmatch(k) and
                                        value(y,depth+1) for k,y in x.items())
        return False
    return (all(type(v[k]) is list and len(v[k])<=limit and
                all(type(row) is dict and value(row,2) for row in v[k]) for k,limit in budgets.items()) and
            all(type(row.get('params')) is not dict or
                _inspection_button_states_valid(row['params'].get('inspectionPuzzles')) for row in v['propRecipes']) and
            all(row.get('type')!='memory' or _memory_button_states_valid(row.get('params')) for row in v['actions']))


def _scene_player_frames_valid(graph,states):
    if 'playerActorFrames' not in graph:
        return 'defaultPlayerActorFrameId' not in graph and all('playerActorFrameId' not in s for s in states)
    rows=graph['playerActorFrames'];ids=set()
    if type(rows) is not list or len(rows)>160 or 'playerActorId' in graph:return False
    for row in rows:
        if not (keys(row,('id','title','actorId')) and match(row['id'],_SCENE_PLAYER_FRAME_ID) and row['id'] not in ids and
                type(row['title']) is str and 1<=len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=100 and
                row['title']==row['title'].strip('\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff') and not re.search(r'[\x00-\x1f\x7f\ud800-\udfff]',row['title']) and
                (row['actorId'] is None or match(row['actorId'],r'request[.]official[.][a-f0-9]{64}'))):return False
        ids.add(row['id'])
    default=graph.get('defaultPlayerActorFrameId')
    return (default is None or match(default,_SCENE_PLAYER_FRAME_ID) and default in ids) and all(
        'playerActorId' not in s and ('playerActorFrameId' not in s or
        match(s['playerActorFrameId'],_SCENE_PLAYER_FRAME_ID) and s['playerActorFrameId'] in ids) for s in states)


def _scene_dialogue_lines_valid(lines):
    if not (type(lines) is list and 1<=len(lines)<=240 and
            all(keys(l,('dialogueId','revision','officialRequestId','lineId')) and
                match(l['dialogueId'],r'request\.official\.[a-f0-9]{64}') and type(l['revision']) is int and
                1<=l['revision']<9007199254740991 and match(l['officialRequestId'],r'request\.official\.[a-f0-9]{64}') and
                match(l['lineId'],r'(?:line-[1-9][0-9]{0,4}|beat-[a-z][a-z0-9_-]{0,63})') for l in lines)):
        return False
    first=lines[0]
    if len({l['lineId'] for l in lines})!=len(lines):return False
    for i,l in enumerate(lines):
        if any(l[k]!=first[k] for k in ('dialogueId','revision','officialRequestId')):return False
        if first['lineId'].startswith('line-'):
            if l['lineId']!='line-'+str(int(first['lineId'][5:])+i):return False
        elif not l['lineId'].startswith('beat-'):return False
    return True


def _puzzle_scene_reactions_valid(scope, local, reaction_ids, key):
    rows=scope.get('reactions',[])
    if type(rows) is not list:return False
    inputs=set()
    for r in rows:
        if not (keys(r,('id','title','stateId','trigger','dialogue')) and key(r['id']) and
                r['id'] not in reaction_ids and type(r['title']) is str and 0<len(r['title'])<=100 and
                r['title'].strip()==r['title'] and not re.search(r'[\x00-\x1f\x7f\ud800-\udfff]',r['title']) and
                r['stateId'] in local and r['stateId']!=scope['completionStateId']):
            return False
        t=r['trigger'];d=r['dialogue']
        if type(t) is not dict or not key(t.get('propId')):return False
        fields=('type','propId','buttonIndex')
        if 'propState' in t: fields+=('propState',)
        if t.get('type')=='prop-state' and keys(t,('type','propId','state')) and key(t['state']):
            target=t['state']
        elif (t.get('type')=='prop-button' and keys(t,fields) and _puzzle_button_index(t['buttonIndex']) and
              ('propState' not in t or key(t['propState']))):
            target=(t['buttonIndex'],t.get('propState'))
        elif (t.get('type')=='prop-button-state' and keys(t,('type','propId','buttonIndex','state')) and
              _puzzle_button_index(t['buttonIndex']) and key(t['state'])):
            target=(t['buttonIndex'],t['state'])
        else:return False
        signature=(r['stateId'],t['type'],t['propId'],target)
        if (signature in inputs or not keys(d,('presentation','lines')) or d['presentation']!='portrait' or
                not _scene_dialogue_lines_valid(d['lines'])):
            return False
        inputs.add(signature);reaction_ids.add(r['id'])
    return True


def _valid_mechanics_scope(scope,local,placements,mechanic_ids):
    p=scope['puzzle']['params']
    if type(p) is not dict or not keys(p,('mechanics',)+tuple(k for k in ('propEffects','placements') if k in p)):return False
    if type(p['mechanics']) is not list or not 1<=len(p['mechanics'])<=64:return False
    effects=p.get('propEffects',[])
    overrides=p.get('placements',[])
    if type(overrides) is not list or len(overrides)>64:return False
    if type(effects) is not list or len(effects)>64:return False
    def values(v,depth=0):
        if depth>6:return False
        if v is None or type(v) is bool:return True
        if type(v) in (int,float):return abs(v)<=1000000
        if type(v) is str:return len(v.encode('utf-16-le',errors='surrogatepass'))//2<=1024 and not __import__('re').search(r'[\x00-\x1f\x7f\ud800-\udfff]',v)
        if type(v) is list:return len(v)<=64 and all(values(x,depth+1) for x in v)
        return type(v) is dict and len(v)<=32 and all(match(k,r'[A-Za-z][A-Za-z0-9_-]{0,63}') and
            k not in ('constructor','prototype') and values(x,depth+1) for k,x in v.items())
    key=_puzzle_authored_key
    local_mechanics={};locations=set();effect_keys=set()
    for m in p['mechanics']:
        failed=type(m) is dict and 'failedSignal' in m
        if not (keys(m,('id','stateId','placementId','kind','settings','completedSignal')+(('failedSignal',) if failed else ())) and
                key(m['id']) and m['id'] not in mechanic_ids and m['stateId'] in local and m['stateId']!=scope['completionStateId'] and
                m['placementId'] in placements and m['kind'] in ('cut','paint','assemble','connect','kite-flight') and
                type(m['settings']) is dict and values(m['settings']) and key(m['completedSignal']) and
                (not failed or key(m['failedSignal']) and m['failedSignal']!=m['completedSignal'])):return False
        location=(m['stateId'],m['placementId'])
        if location in locations:return False
        locations.add(location);mechanic_ids.add(m['id']);local_mechanics[m['id']]=m
    allowed_placements={m['placementId'] for m in p['mechanics']};statuses={}
    for placement in overrides:
        if not (keys(placement,('placementId','size','collision','initialState','states')) and
                placement['placementId'] in allowed_placements and placement['placementId'] not in statuses and
                keys(placement['size'],('width','height')) and all(type(x) in (int,float) and 0<x<=1000 for x in placement['size'].values()) and
                placement['collision'] in ('none','box') and key(placement['initialState']) and
                type(placement['states']) is list and 1<=len(placement['states'])<=32):return False
        known=set()
        for row in placement['states']:
            if not (keys(row,('id','disabled')) and key(row['id']) and row['id'] not in known and type(row['disabled']) is bool):return False
            known.add(row['id'])
        if placement['initialState'] not in known:return False
        statuses[placement['placementId']]=known
    for effect in effects:
        if not (keys(effect,('stateId','placementId','propState')) and effect['stateId'] in local and
            effect['placementId'] in placements and key(effect['propState']) and
            (effect['placementId'] not in statuses or effect['propState'] in statuses[effect['placementId']])):return False
        pair=(effect['stateId'],effect['placementId'])
        if pair in effect_keys:return False
        effect_keys.add(pair)
    supplied=set()
    for e in scope['transitions']:
        t=e['trigger']
        if t['type']=='dialogue-complete':continue
        m=local_mechanics.get(t.get('puzzleId'))
        if t['type']!='puzzle-signal' or not m or e['from']!=m['stateId'] or t.get('signal') not in (m['completedSignal'],m.get('failedSignal')):return False
        pair=(t['puzzleId'],t['signal'])
        if pair in supplied:return False
        supplied.add(pair)
    return all((m['id'],m['completedSignal']) in supplied and ('failedSignal' not in m or (m['id'],m['failedSignal']) in supplied)
               for m in p['mechanics'])


def _project_independent_puzzle_scenes(graph):
    from copy import deepcopy
    if type(graph) is not dict or type(graph.get('puzzleScenes')) is not list or len(graph['puzzleScenes'])>80:
        return None
    try:
        outer=deepcopy(graph)
        scopes=outer.pop('puzzleScenes')
        mounts=outer.pop('puzzleMounts',[])
        if type(mounts) is not list or len(mounts)>80:return None
        placements={p['id'] for p in outer.get('mapObjects',{}).get('props',[])}
        mechanic_ids=set()
        if not (type(outer['mainStates']) is list and type(outer['dialogueBindings']) is list and scene_playback_valid(outer['playback'])):
            return None
        main_states=outer['mainStates']
        ids={m['id'] for m in main_states};owners={}
        for m in main_states:
            for s in m['subStates']:
                if s['id'] in ids:return None
                ids.add(s['id']);owners[s['id']]=m
        for m in main_states:
            if not all(owners.get(e['from']) is m and owners.get(e['to']) is m for e in m['subTransitions']):return None
        catalog={};reaction_ids=set()
        key=_puzzle_authored_key
        for scope in scopes:
            if not (keys(scope,('id','title','entryStateId','completionStateId','states','transitions','dialogueBindings','puzzle')+
                         (('reactions',) if 'reactions' in scope else ())) and
                    key(scope['id']) and scope['id'] not in catalog and type(scope['title']) is str and 0<len(scope['title'])<=80 and
                    type(scope['states']) is list and len(scope['states'])<=80 and type(scope['transitions']) is list and
                    len(scope['transitions'])<=240 and type(scope['dialogueBindings']) is list and len(scope['dialogueBindings'])<=240 and
                    keys(scope['puzzle'],('type','params')) and scope['puzzle']['type'] in ('market','mechanics') and
                    (scope['puzzle']['type']!='market' or
                        keys(scope['puzzle']['params'],('graphControl','coins','props','inspection','stateBridge','noticeStates')) and
                        scope['puzzle']['params']['graphControl'] is True)):
                return None
            local=set()
            for s in scope['states']:
                if not match(s['id'],_SCENE_STATE_ID) or s['id'] in ids or 'parentId' in s:return None
                local.add(s['id']);ids.add(s['id'])
            if (scope['entryStateId']==scope['completionStateId'] or not {scope['entryStateId'],scope['completionStateId']}<=local or
                not all(_scene_transition_shape(e) and 'trigger' in e and {e['from'],e['to']}<=local for e in scope['transitions']) or
                not all(d['stateId'] in local for d in scope['dialogueBindings']) or
                not _puzzle_scene_reactions_valid(scope,local,reaction_ids,key)):
                return None
            if scope['puzzle']['type']=='mechanics' and ('reactions' in scope or not _valid_mechanics_scope(scope,local,placements,mechanic_ids)):return None
            catalog[scope['id']]=scope
        if reaction_ids & (ids|set(catalog)) or not all(d['stateId'] in owners for d in outer['dialogueBindings']):return None
        used=set()
        for action in outer['playback']['actions']:
            if action.get('type')!='memory' or 'puzzleSceneId' not in action.get('params',{}):continue
            p=action['params']; scope_id=p['puzzleSceneId'];scope=catalog.get(scope_id);main=owners.get(action['stateId'])
            fields=('id','puzzleSceneId','triggerProp','returnStateId','continuationStateId')
            if 'gatedPortals' in p:fields+=('gatedPortals',)
            if not (keys(action,('type','stateId','params')) and keys(p,fields) and scope and scope['puzzle']['type']=='market' and main and scope_id not in used and
                    p['id']==scope_id and key(p['triggerProp']) and owners.get(p['returnStateId']) is main and
                    owners.get(p['continuationStateId']) is main and len({action['stateId'],p['returnStateId'],p['continuationStateId']})==3 and
                    (any(e['from']==p['returnStateId'] and e['to']==p['continuationStateId'] for e in main['subTransitions']) or
                     any(type(m) is dict and m.get('stateId')==p['returnStateId'] and m.get('continuationStateId')==p['continuationStateId'] for m in mounts))):
                return None
            used.add(scope_id)
            main['subStates']+=scope['states']
            main['subTransitions']+=scope['transitions']+[{'from':action['stateId'],'to':scope['entryStateId']},
                {'from':scope['completionStateId'],'to':p['returnStateId']}]
            outer['dialogueBindings']+=scope['dialogueBindings']
            mount={k:v for k,v in p.items() if k!='puzzleSceneId'}
            action['params']={**mount,**scope['puzzle']['params'],'entryStateId':scope['entryStateId'],'completionStateId':scope['completionStateId']}
        mount_ids=set()
        for m in mounts:
            if not (keys(m,('id','puzzleSceneId','stateId','triggerProp','returnStateId','continuationStateId')) and
                    key(m['id']) and m['id'] not in mount_ids and m['triggerProp'] in placements):return None
            scope=catalog.get(m['puzzleSceneId']);main=owners.get(m['stateId'])
            if not (scope and scope['puzzle']['type']=='mechanics' and scope['id'] not in used and main and
                    owners.get(m['returnStateId']) is main and owners.get(m['continuationStateId']) is main and
                    len({m['stateId'],m['returnStateId'],m['continuationStateId']})==3 and
                    any(e['from']==m['returnStateId'] and e['to']==m['continuationStateId'] for e in main['subTransitions'])):return None
            mount_ids.add(m['id']);used.add(scope['id'])
            main['subStates']+=scope['states']
            main['subTransitions']+=scope['transitions']+[{'from':m['stateId'],'to':scope['entryStateId']},
                {'from':scope['completionStateId'],'to':m['returnStateId']}]
            outer['dialogueBindings']+=scope['dialogueBindings']
        return outer if used==set(catalog) else None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None


def valid_world_actor_frames(graph):
    rows=graph.get('worldActorFrames',[])
    if type(rows) is not list or len(rows)>160:return False
    ids=set()
    for row in rows:
        if not (keys(row,('id','title','actorId','placement')) and
                match(row['id'],r'world-actor-frame-[a-f0-9]{32}') and row['id'] not in ids and
                type(row['title']) is str and 1<=len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=100 and
                row['title']==row['title'].strip() and not __import__('re').search(r'[\x00-\x1f\x7f\ud800-\udfff]',row['title']) and
                (row['actorId'] is None or match(row['actorId'],r'request[.]official[.][a-f0-9]{64}'))):return False
        ids.add(row['id'])
        point=row['placement']
        if point is None:continue
        if not (keys(point,('mapId','x','y','facing','memoryId')) and
                match(point['mapId'],r'map[.]instance[.][a-f0-9]{64}') and
                all(type(point[k]) is int and 0<=point[k]<=1000 for k in ('x','y')) and
                point['facing'] in ('n','ne','e','se','s','sw','w','nw') and
                (point['memoryId'] is None or match(point['memoryId'],r'[-a-zA-Z0-9_.]{1,160}') and point['memoryId'] not in ('.','..'))):return False
    return True


def scene_graph_valid(v):
    if type(v) is dict and ('puzzleScenes' in v or 'puzzleMounts' in v):
        view=_project_independent_puzzle_scenes(v)
        return view is not None and scene_graph_valid(view)
    fields=('title','initialMainStateId','mainStates','mainTransitions','references','dialogueBindings','storyId','actorBindings','mapBindings')
    if not (type(v) is dict and keys(v,fields+tuple(k for k in ('maps','mapArrivals','mapWarps','mapObjects','cinematicBindings','playerActorId','playerActorFrames','defaultPlayerActorFrameId','worldActorFrames','playback') if k in v)) and
            scene_actor_bindings_valid(v['actorBindings']) and
            valid_world_actor_frames(v) and
            ('playback' not in v or scene_playback_valid(v['playback'])) and
            ('playerActorId' not in v or match(v['playerActorId'],r'request[.]official[.][a-f0-9]{64}')) and
            match(v['storyId'],r'request\.official\.[a-f0-9]{64}') and
            type(v['mainStates']) is list and len(v['mainStates'])<=80 and
            type(v['mainTransitions']) is list and len(v['mainTransitions'])<=240):
        return False
    mains=v['mainStates']
    if not all(keys(s,('id','title','x','y','entryStateId','exitStateId','subStates','subTransitions')+_staging_keys(s)) and
               match(s['id'],_SCENE_STATE_ID) for s in mains):
        return False
    def scoped(edges, ids):
        return all(_scene_transition_shape(e) and all(type(e[k]) is str and e[k] in ids for k in ('from','to')) for e in edges)
    states=[];edges=v['mainTransitions'].copy()
    if not scoped(edges,{s['id'] for s in mains}):return False
    for main in mains:
        subs,links=main['subStates'],main['subTransitions']
        if not (type(subs) is list and len(states)+len(subs)+1<=80 and type(links) is list and len(edges)+len(links)<=240 and
                all(keys(s,('id','title','x','y')+_staging_keys(s)) and match(s['id'],_SCENE_STATE_ID) for s in subs)):
            return False
        ids={s['id'] for s in subs}
        p={k:main[k] for k in ('id','title','x','y')+_staging_keys(main)}
        for k in ('entryStateId','exitStateId'):
            val=main[k]
            if val is not None:
                if type(val) is not str or val not in ids:return False
                p[k]=val
        if not scoped(links,ids):return False
        states.append(p);states.extend(dict(s,parentId=p['id']) for s in subs);edges.extend(links)
    if not _scene_player_frames_valid(v,states):return False
    logical='maps' in v
    field='mapId' if logical else 'backgroundId'
    map_pattern=r'map[.]instance[.][a-f0-9]{64}' if logical else r'background[.]layers[.][a-f0-9]{64}'
    art_fields=('backgroundId','bundleId','sourceSha256','placementRevision','placementOfficialRequestId')
    def valid_background(row):
        return (all(match(row[k],r'background[.]layers[.][a-f0-9]{64}') for k in ('backgroundId','bundleId')) and
                row['backgroundId']!=row['bundleId'] and match(row['sourceSha256'],r'[a-f0-9]{64}') and
                type(row['placementRevision']) is int and 1<=row['placementRevision']<9007199254740991 and
                match(row['placementOfficialRequestId'],r'request[.]official[.][a-f0-9]{64}'))
    if logical:
        definitions=v['maps'];seen=set()
        if type(definitions) is not list or len(definitions)>80:return False
        for row in definitions:
            if not (keys(row,('id','title','background')) and match(row['id'],map_pattern) and row['id'] not in seen and
                    type(row['title']) is str and 0<len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=80 and
                    row['title']==row['title'].strip('\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff') and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',row['title']) and
                    keys(row['background'],art_fields) and valid_background(row['background'])):return False
            seen.add(row['id'])
    bindings=v['mapBindings']
    if type(bindings) is not list or len(bindings)>80:return False
    ids={s['id'] for s in states};mapped=set()
    if 'cinematicBindings' in v and not scene_cinematic_bindings_valid(v['cinematicBindings'],ids):return False
    base=('stateId','mapId') if logical else ('stateId',)+art_fields
    for row in bindings:
        if not (keys(row,base) and type(row['stateId']) is str and row['stateId'] in ids and
                row['stateId'] not in mapped and
                (match(row['mapId'],map_pattern) if logical else valid_background(row))):return False
        mapped.add(row['stateId'])
    slots=set();has_start=False;arrivals=v.get('mapArrivals',[])
    if type(arrivals) is not list or len(arrivals)>80:return False
    for row in arrivals:
        if not (keys(row,('stateId',field,'kind','x','y','facing')+_warp_fade_fields(row)) and _valid_warp_fade(row) and
                (row['kind']!='start' or 'fade' not in row) and type(row['stateId']) is str and row['stateId'] in ids and
                match(row[field],map_pattern) and row['kind'] in ('start','travel') and
                row['facing'] in ('n','ne','e','se','s','sw','w','nw') and
                all(type(row[k]) is int and 0<=row[k]<=1000 for k in ('x','y'))):return False
        slot=(row['stateId'],row['kind'])
        if slot in slots or row['kind']=='start' and has_start:return False
        slots.add(slot);has_start=has_start or row['kind']=='start'
    if 'mapObjects' in v:
        obj=v['mapObjects']; kinds={'inspect':('interact','close'),'switch':('interact',),'puzzle':('complete',)}
        object_fields=('props','zones','events')+(('stateWarps',) if type(obj) is dict and 'stateWarps' in obj else ())
        if not keys(obj,object_fields) or not all(type(obj[k]) is list and len(obj[k])<=64 for k in object_fields):return False
        def xy(n):return type(n) is int and 0<=n<=1000
        def general(r):return match(r[field],map_pattern) and type(r['title']) is str and 0<len(r['title'])<=80 and r['title']==r['title'].strip() and xy(r['x']) and xy(r['y'])
        warp_ids=set()
        for r in obj.get('stateWarps',[]):
            snap=('snapFacing',) if type(r) is dict and 'snapFacing' in r else ()
            if not (keys(r,('id',field,'title','x','y','endsStateId')+_warp_fade_fields(r)+snap) and _valid_warp_fade(r) and
                    (not snap or r['snapFacing'] in ('n','ne','e','se','s','sw','w','nw')) and general(r) and
                    match(r['id'],r'state-warp-[a-f0-9]{32}') and r['id'] not in warp_ids and
                    match(r['endsStateId'],_SCENE_STATE_ID)):return False
            warp_ids.add(r['id'])
        sources={};end_keys=set()
        for r in obj['props']:
            boundaries=tuple(k for k in ('activationStateId','deactivationStateId') if type(r) is dict and k in r)
            ends=('endSceneOn',) if type(r) is dict and 'endSceneOn' in r else ()
            images=('images',) if type(r) is dict and 'images' in r else ()
            if not (keys(r,('id','propDocumentId',field,'title','x','y','behavior')+boundaries+ends+images+tuple(k for k in ('heightMm','collisionDisabled','collisionByState','scalePercent') if type(r) is dict and k in r)) and
                    ('collisionDisabled' not in r or type(r['collisionDisabled']) is bool) and
                    ('scalePercent' not in r or type(r['scalePercent']) is int and 25<=r['scalePercent']<=400) and
                    ('collisionByState' not in r or type(r['collisionByState']) is dict and r['collisionByState'] and
                     set(r['collisionByState'])<= {'start','complete'} and all(type(v) is bool for v in r['collisionByState'].values())) and
                    ('heightMm' not in r or type(r['heightMm']) is int and 0<=r['heightMm']<=10000) and
                    all(match(r[k],r'state-[a-f0-9-]{36}') for k in boundaries) and
                    ('activationStateId' not in r or r['activationStateId']!=r.get('deactivationStateId')) and general(r) and match(r['id'],r'prop-[a-f0-9]{32}') and r['id'] not in sources and
                    match(r['propDocumentId'],r'request[.]official[.][a-f0-9]{64}') and type(r['behavior']) is str and r['behavior'] in kinds):return False
            if images:
                slots=r['images']
                if not (type(slots) is dict and slots and set(slots)<= {'detail','start','complete','placement'} and
                        all(keys(p,('propId','revision','sha256','imageSha256')) and
                            type(p['propId']) is str and 2<=len(p['propId'])<=80 and match(p['propId'],r'[a-z0-9]+(?:[-._][a-z0-9]+)*') and
                            type(p['revision']) is int and 1<=p['revision']<9007199254740991 and
                            all(match(p[k],r'[a-f0-9]{64}') for k in ('sha256','imageSha256')) for p in slots.values())):return False
            if ends:
                trigger=r['endSceneOn']
                if not (keys(trigger,('stateId','when')) and match(trigger['stateId'],_SCENE_STATE_ID) and
                        trigger['when'] in kinds[r['behavior']]):return False
                end_keys.add((r['id'],trigger['stateId'],trigger['when']))
            sources[r['id']]=kinds[r['behavior']]
        for r in obj['zones']:
            if not (keys(r,('id',field,'title','x','y','width','height')) and general(r) and match(r['id'],r'zone-[a-f0-9]{32}') and r['id'] not in sources and
                    xy(r['width']) and xy(r['height']) and r['width']>0 and r['height']>0 and r['x']+r['width']<=1000 and r['y']+r['height']<=1000):return False
            sources[r['id']]=('enter',)
        available={(e['from'],e['to']) for e in edges};event_keys=set()
        for r in obj['events']:
            if not (keys(r,('sourceId','from','to','when')) and all(type(r[k]) is str for k in ('sourceId','from','to','when')) and
                    (r['from'],r['to']) in available and r['sourceId'] in sources and r['when'] in sources[r['sourceId']]):return False
            k=(r['sourceId'],r['from'],r['when'])
            if k in event_keys or k in end_keys:return False
            event_keys.add(k)
    warps=v.get('mapWarps',[]);warp_ids=set()
    if type(warps) is not list or len(warps)>96:return False
    def point(p):return keys(p,('x','y')) and all(type(p[k]) is int and 0<=p[k]<=1000 for k in ('x','y'))
    for row in warps:
        if not (keys(row,('id','from','to','point','arrival','range','facing')+_warp_fade_fields(row)) and _valid_warp_fade(row) and match(row['id'],r'portal-[a-z0-9]{1,32}') and row['id'] not in warp_ids and
                all(match(row[k],map_pattern) for k in ('from','to')) and row['from']!=row['to'] and
                point(row['point']) and point(row['arrival']) and type(row['range']) is int and 8<=row['range']<=360 and
                row['facing'] in ('n','ne','e','se','s','sw','w','nw')):return False
        warp_ids.add(row['id'])
    bindings=v['dialogueBindings']
    if type(bindings) is not list or len(bindings)>80:return False
    state_ids={s['id'] for s in states};seen=set();total=0
    for b in bindings:
        if not (keys(b,('id','stateId','trigger','presentation','lines')) and type(b['stateId']) is str and
                b['id']=='dialogue-'+b['stateId'] and
                b['stateId'] in state_ids and b['stateId'] not in seen and b['trigger']=='onEnter' and
                b['presentation'] in ('portrait','billboard') and type(b['lines']) is list and b['lines']):
            return False
        seen.add(b['stateId']);total+=len(b['lines'])
        if total>240 or not _scene_dialogue_lines_valid(b['lines']):return False
    return scene_graph_layout_valid({'title':v['title'],'initialStateId':v['initialMainStateId'],
                                     'states':states,'transitions':edges,'references':v['references']})

def scene_graph_call(store,operation,body):
    # Keep authored graph IDs and files independent of the old published puzzle catalog.
    fields=('id','revision') if operation=='revision' else ('id','expected','officialRequestId','content')
    need(keys(body,fields) and match(body['id'],_SCENE_GRAPH_ID))
    root=store.layout_path('assemblies');folder=root/body['id'];history=folder/'data';target=folder/'metadata.json'
    with store.lock():
        need(not any(p.is_symlink() for p in (root,folder,history,target)))
        if operation=='revision':
            n=body['revision'];need(int_range(n,1,MAX_REV))
            head=read(store,target)
            if head['revision']<n:raise FileNotFoundError('unpublished scene graph revision')
            return scene_graph_revision(store,history,n)
        expected=body['expected'];oid=body['officialRequestId'];content=body['content']
        need(match(oid,OID) and scene_graph_valid(content) and keys(expected,('revision','officialRequestId')) and
             (expected=={'revision':0,'officialRequestId':None} or
              int_range(expected['revision'],1,MAX_REV-1) and match(expected['officialRequestId'],OID)))
        if expected['revision']==0:need(body['id']=='assembly.scene.'+oid[-64:])
        try:current=read(store,target)
        except FileNotFoundError:current=None
        n=expected['revision']+1
        if current and current.get('revision',0)>=n:
            try:saved=scene_graph_revision(store,history,n)
            except FileNotFoundError:raise Conflict('scene graph revision changed')
            if saved.get('officialRequestId')==oid and saved.get('content')==content:return saved
            raise Conflict('scene graph revision changed')
        if (current is None and expected['revision']!=0 or current is not None and
            {k:current[k] for k in ('revision','officialRequestId')}!=expected):
            raise Conflict('scene graph revision changed')
        def actor_links(graph):
            rows={f['id']:f['actorId'] for f in graph.get('worldActorFrames',[])}
            if 'playerActorFrames' in graph:
                rows.update({frame['id']:frame['actorId'] for frame in graph['playerActorFrames']})
                return rows
            rows[None]=graph.get('playerActorId')
            for main in graph.get('mainStates',[]):
                for state in (main,*main['subStates']):
                    if state.get('playerActorId'):rows[state['id']]=state['playerActorId']
            return rows
        prior=current and scene_graph_revision(store,history,current['revision']) or {}
        prior_actors=actor_links(prior.get('content',{}))
        changed={aid for sid,aid in actor_links(content).items() if aid and prior_actors.get(sid)!=aid}
        if changed:
            from actor_store import read as actor_read
            try:
                for aid in changed:
                    if actor_read(store,store.layout_path(f'actors/{aid}/metadata.json'),aid) is None:
                        raise FileNotFoundError
            except (OSError,ValueError,TypeError,KeyError) as exc:
                raise Conflict('SCENE_PLAYER_ACTOR_UNAVAILABLE') from exc
        if content.get('mapObjects',{}).get('props'):
            from story_store import story_path
            old=current and scene_graph_revision(store,history,current['revision']) or {}
            previous={p['id']:p['propDocumentId'] for p in old.get('content',{}).get('mapObjects',{}).get('props',[])} if old.get('content',{}).get('storyId')==content['storyId'] else {}
            added={p['propDocumentId'] for p in content['mapObjects']['props'] if previous.get(p['id'])!=p['propDocumentId']}
            if added:
                try:story=read(store,story_path(store,content['storyId'],'overview','metadata.json'))
                except FileNotFoundError:raise Conflict('SCENE_STORY_PROP_SCOPE_CHANGED')
                if story.get('storyId')!=content['storyId'] or not added <= set(story.get('propDocumentReferences',[])):
                    raise Conflict('SCENE_STORY_PROP_SCOPE_CHANGED')
            old_props={p['id']:p for p in old.get('content',{}).get('mapObjects',{}).get('props',[])}
            try:
                for prop in content['mapObjects']['props']:
                    prev=old_props.get(prop['id'],{})
                    # Placement and detail pins use the same exact Story-owned prop PNG proof.
                    new_pins=[image for slot,image in prop.get('images',{}).items() if
                              prev.get('propDocumentId')!=prop['propDocumentId'] or prev.get('images',{}).get(slot)!=image]
                    if not new_pins:continue
                    from prop_package_store import PropPackageStore
                    from story_store import prop_document_path
                    media=PropPackageStore(store.root.parent/'props')
                    doc=read(store,prop_document_path(store,prop['propDocumentId'],'overview','metadata.json'))
                    need(doc.get('storyId')==prop['propDocumentId'])
                    roots=set(doc.get('propDocument',{}).get('imagePropIds',[]))
                    for image in new_pins:
                        q={k:image[k] for k in ('propId','revision','sha256')}
                        with media._item_lock(q['propId']):
                            manifest=media.release_locked(q,media.head_locked(q['propId']))
                            need(q['propId'] in roots or any((manifest.get(key) or {}).get('propId') in roots for key in ('sourceProp','familyProp')))
                            detail=manifest['media']['detail']
                            need(detail['sha256']==image['imageSha256'] and detail['mediaType']=='image/png')
                            media.asset_locked(q['propId'],manifest,detail['assetId'])
            except (OSError,ValueError,TypeError,KeyError,Conflict) as exc:
                raise Conflict('SCENE_PROP_DETAIL_VARIANT_UNAVAILABLE') from exc
        if content.get('cinematicBindings'):
            from story_store import story_path
            from media_store import source_entry,source_image,CINEMATIC_MAX
            previous=(current and scene_graph_revision(store,history,current['revision'])['content']) or {}
            def cinematic_pins(graph):
                return {(row['stateId'],cut['directionId'],cut['sha256'])
                        for row in graph.get('cinematicBindings',[]) for cut in row['cuts']}
            added=cinematic_pins(content)
            if previous.get('storyId')==content['storyId']:added-=cinematic_pins(previous)
            owner=content['storyId']
            try:
                for direction,digest in sorted({(direction,digest) for _,direction,digest in added}):
                    path=story_path(store,owner,'directions',direction,'metadata.json')
                    try:raw=store._read(path,8192)
                    except FileNotFoundError:
                        path=story_path(store,'directions',direction,'metadata.json')
                        raw=store._read(path,8192)
                    manifest=source_entry(json.loads(raw))
                    need(manifest.get('storyOwnerId')==owner and 'storyDirection' in manifest and
                         manifest['officialRequestId']==direction and manifest['sha256']==digest)
                    image=path.with_name('source.png')
                    need(not image.is_symlink())
                    source_image(store._read(image,CINEMATIC_MAX),manifest)
            except (OSError,ValueError,TypeError,KeyError,Conflict) as exc:
                raise Conflict('SCENE_STORY_CINEMATIC_PIN_UNAVAILABLE') from exc
        import time
        value={'schemaVersion':'ngs.scene-assembly','projectId':'binari','id':body['id'],'revision':n,
               'officialRequestId':oid,'updatedAt':int(time.time()*1000),'content':content}
        directory=history/str(n);need(not directory.is_symlink())
        meta={k:v for k,v in value.items() if k!='content'}
        meta['title']=content['title']
        import hashlib
        files={'scene-states.json':{k:content[k] for k in ('initialMainStateId','mainStates','mainTransitions')},
               'references.json':{'references':content['references']},
               'dialogue-bindings.json':{'storyId':content['storyId'],'dialogueBindings':content['dialogueBindings']},
               'actor-bindings.json':{k:content[k] for k in ('actorBindings','playerActorId','playerActorFrames','defaultPlayerActorFrameId','worldActorFrames') if k in content},
               'map-bindings.json':{k:content[k] for k in ('maps','mapBindings','mapArrivals','mapWarps') if k in content}}
        if 'mapObjects' in content:files['map-objects.json']={'mapObjects':content['mapObjects']}
        if 'cinematicBindings' in content:files['cinematic-bindings.json']={'cinematicBindings':content['cinematicBindings']}
        if 'playback' in content:files['playback.json']=content['playback']
        if 'puzzleScenes' in content:files['puzzle-scenes.json']={k:content[k] for k in ('puzzleScenes','puzzleMounts') if k in content}
        meta['files']={}
        for name,data in files.items():
            raw=wire(data)+b'\n'
            meta['files'][name]=hashlib.sha256(raw).hexdigest()
            path=directory/name;need(not path.is_symlink());store.write(path,raw)
        receipt=directory/'.receipt.json';need(not receipt.is_symlink());store.write(receipt,wire(value)+b'\n')
        store.write(target,wire(meta)+b'\n') # Single public commit point.
        return value


def scene_graph_revision(store,history,n):
    directory=history/str(n)
    need(not directory.is_symlink())
    return read(store,directory/'.receipt.json',2*1024*1024+8192)

# Sealed formal Unity playback; scoped access is enforced by the writer.
RUNTIME_ROUTE = '/v1/workflow/assemblies/runtime'
PRELOAD_SCHEMA = 'ngs.unity-assembly-preload.v1'
PIN_FIELDS = {'assemblyId', 'revision', 'officialRequestId'}
MAX_OBJECT = 32 * 1024 * 1024
MAX_TOTAL = 768 * 1024 * 1024
MAX_FILES = 8192
MAX_MANIFEST = 2 * 1024 * 1024
MAX_UPLOAD = 4 * ((MAX_OBJECT + 2) // 3) + 4096
HEX = r'[a-f0-9]{64}'
ROOT_FILES = {
    'actors-runtime.json', 'assembly-package.json', 'dialogue-runtime.json',
    'scene-runtime.json', 'Map/route.json',
}
ASSET_PATH = re.compile(rf'(?:Actor/)?Media/({HEX})\.(?:png|wav)|Map/(?:art-|background[.]layers[.]){HEX}/({HEX})\.png')
OTHER_PATH = re.compile(
    rf'Actor/(?:PointRouteActor|request[.]official[.]{HEX})\.json'
    rf'|Map/(?:art-|background[.]layers[.]){HEX}/(?:placement-render-plan|map-spatial-placement)\.json'
    r'|Memory/[A-Za-z0-9_.-]{1,160}(?:-dialogue)?\.json'
)


def require(condition):
    if not condition:
        raise ValueError('ASSEMBLY_RUNTIME_INVALID')


def matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def pin_valid(packet):
    return (matches(packet.get('assemblyId'), rf'assembly[.]scene[.]{HEX}') and
            type(packet.get('revision')) is int and 0 < packet['revision'] < 2**53 and
            matches(packet.get('officialRequestId'), rf'request[.]official[.]{HEX}'))


def manifest_objects(manifest):
    require(type(manifest) is dict and set(manifest) == {'schemaVersion', 'files'} and
            manifest['schemaVersion'] == PRELOAD_SCHEMA and type(manifest['files']) is list and
            1 <= len(manifest['files']) <= MAX_FILES)
    files, objects = {}, {}
    for row in manifest['files']:
        require(type(row) is dict and set(row) == {'path', 'sha256', 'bytes'})
        path, digest, size = (row[x] for x in ('path', 'sha256', 'bytes'))
        require(type(path) is str and path not in files and matches(digest, HEX) and
                type(size) is int and 0 < size <= MAX_OBJECT)
        asset = ASSET_PATH.fullmatch(path)
        require(path in ROOT_FILES or path == 'Map/self-portals.json' or OTHER_PATH.fullmatch(path) or asset)
        require(not path.startswith('Memory/') or path.removeprefix('Memory/').removesuffix('.json') not in ('.','..'))
        if asset:
            require(digest == next(x for x in asset.groups() if x))
        require(digest not in objects or objects[digest] == size)
        files[path], objects[digest] = row, size
    require(ROOT_FILES <= files.keys() and 'Actor/PointRouteActor.json' in files and
            sum(row["bytes"] for row in files.values()) <= MAX_TOTAL and list(files) == sorted(files))
    map_objects = {p.rsplit('/', 1)[0] for p in files if p.startswith('Map/') and p.endswith('/placement-render-plan.json')}
    require(map_objects and all(f'{p}/map-spatial-placement.json' in files for p in map_objects))
    # Art and spatial geometry must live inside the same authored map resource.
    require(all(p.rsplit('/', 1)[0] in map_objects for p in files
                if p.startswith('Map/') and p.count('/') == 2))
    return files, objects


def _sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _verify_object(store, path, digest, size):
    # No trust in staged bytes on retry or at the publish boundary.
    raw = store._read(path, size)
    require(len(raw) == size and hashlib.sha256(raw).hexdigest() == digest)
    return raw


def _location(store, packet):
    aid, n = packet['assemblyId'], packet['revision']
    parent = store.layout_path(f'assemblies/{aid}')
    revision = store.layout_path(f'assemblies/{aid}/data/{n}')
    current = read(store, parent / 'metadata.json')
    if any(current.get(k) != v for k, v in {'id': aid, 'revision': n, 'officialRequestId': packet['officialRequestId'],
                                            'projectId': 'binari', 'schemaVersion': 'ngs.scene-assembly'}.items()):
        raise Conflict('ASSEMBLY_RUNTIME_HEAD_CHANGED')
    pin = current.get('files', {}).get('playback.json')
    if not matches(pin, HEX):
        raise Conflict('ASSEMBLY_RUNTIME_FORMAL_PLAYBACK_REQUIRED')
    raw = store._read(revision / 'playback.json', 2 * 1024 * 1024 + 8192)
    need = hashlib.sha256(raw).hexdigest() == pin and scene_playback_valid(json.loads(raw))
    if not need:
        raise Conflict('ASSEMBLY_RUNTIME_FORMAL_PLAYBACK_REQUIRED')
    return revision


def _regular_dir(path):
    if path.exists() or path.is_symlink():
        require(path.is_dir() and not path.is_symlink())


def _staging_budget(folder, incoming):
    total, count = 0, 0
    if folder.exists():
        for entry in os.scandir(folder):
            require(matches(entry.name, HEX) and entry.is_file(follow_symlinks=False))
            row = entry.stat(follow_symlinks=False)
            require(stat.S_ISREG(row.st_mode) and row.st_nlink == 1 and 0 < row.st_size <= MAX_OBJECT)
            total += row.st_size
            count += 1
    require(count < MAX_FILES and total + incoming <= MAX_TOTAL)


def _verify_package(store, object_dir, files, packet):
    for logical, row in files.items():
        if not logical.endswith('.json'):
            continue
        raw = store._read(object_dir / row['sha256'], row['bytes'])
        doc = json.loads(raw)
        require(type(doc) is dict)
        if logical == 'assembly-package.json':
            require(doc.get('schemaVersion') == 'ngs.unity-assembly-package.v2' and
                    doc.get('assemblyId') == packet['assemblyId'] and doc.get('revision') == packet['revision'])


def runtime_call(store, operation, packet):
    fields = {'sha256', 'bytes', 'base64'} if operation == 'object' else {'manifest'}
    require(type(packet) is dict and set(packet) == PIN_FIELDS | fields and pin_valid(packet))
    if operation == 'object':
        size, digest = packet['bytes'], packet['sha256']
        require(matches(digest, HEX) and type(size) is int and 0 < size <= MAX_OBJECT and
                type(packet['base64']) is str and len(packet['base64']) == 4 * ((size + 2) // 3))
        try:
            raw = base64.b64decode(packet['base64'], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError('ASSEMBLY_RUNTIME_INVALID') from exc
        require(len(raw) == size and hashlib.sha256(raw).hexdigest() == digest)
    else:
        require(operation == 'seal')
        files, objects = manifest_objects(packet['manifest'])
        seal = wire(packet) + b'\n'
        require(len(seal) <= MAX_MANIFEST)

    with store.lock():
        revision = _location(store, packet)
        live, stage = revision / 'runtime', revision / '.runtime-stage'
        _regular_dir(live)
        _regular_dir(stage)
        if live.exists():
            stored = read(store, live / 'manifest.json', MAX_MANIFEST)
            require(all(stored.get(k) == packet[k] for k in PIN_FIELDS))
            if operation == 'seal':
                if stored != packet:
                    raise Conflict('ASSEMBLY_RUNTIME_ALREADY_SEALED')
                return {'sealed': True, **{k:packet[k] for k in PIN_FIELDS}, 'files': len(files)}
            _, live_objects = manifest_objects(stored['manifest'])
            if live_objects.get(digest) != size:
                raise Conflict('ASSEMBLY_RUNTIME_ALREADY_SEALED')
            _regular_dir(live / 'objects')
            _verify_object(store, live / 'objects' / digest, digest, size)
            return {'sha256': digest, 'bytes': size}
        object_dir = stage / 'objects'
        _regular_dir(object_dir)
        if operation == 'object':
            path = object_dir / digest
            if path.exists() or path.is_symlink():
                _verify_object(store, path, digest, size)
            else:
                _staging_budget(object_dir, size)
                store.write(path, raw)
            return {'sha256': digest, 'bytes': size}
        # Verify all requested objects, and never publish abandoned staging objects.
        for digest, size in objects.items():
            _verify_object(store, object_dir / digest, digest, size)
        _verify_package(store, object_dir, files, packet)
        for entry in os.scandir(object_dir):
            if entry.name not in objects:
                require(matches(entry.name, HEX) and entry.is_file(follow_symlinks=False))
                os.unlink(entry.path)
        _sync_directory(object_dir)
        staged_manifest = stage / 'manifest.json'
        require(not staged_manifest.is_symlink())
        store.write(staged_manifest, seal)
        # Every public reader and replication walk sees only the complete directory.
        # A failed rename never exposes any runtime files in the public namespace.
        os.rename(stage, live)
        _sync_directory(revision)
        return {'sealed': True, **{k:packet[k] for k in PIN_FIELDS}, 'files': len(files)}
