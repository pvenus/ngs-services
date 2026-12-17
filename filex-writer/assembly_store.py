"""Atomic assembly publication on the existing cinematic store and lock."""
import json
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

def _staging_keys(s):
    return tuple(k for k in ('movementLocked','onEnterActions','playerActorId') if type(s) is dict and k in s)

def _valid_scene_staging(s):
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

def scene_graph_layout_valid(v):
    def text(x,limit):
        return type(x) is str and 0<len(x.encode('utf-16-le',errors='surrogatepass'))//2<=limit and x==x.strip() and not __import__('re').search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',x)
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
        if not keys(e,('from','to')) or not all(type(e[k]) is str and e[k] in ids for k in ('from','to')) or e['from']==e['to'] or by_id[e['from']].get('parentId')!=by_id[e['to']].get('parentId') or (e['from'],e['to']) in edges:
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


def scene_graph_valid(v):
    fields=('title','initialMainStateId','mainStates','mainTransitions','references','dialogueBindings','storyId','actorBindings','mapBindings')
    if not (type(v) is dict and keys(v,fields+tuple(k for k in ('maps','mapArrivals','mapWarps','mapObjects','cinematicBindings','playerActorId') if k in v)) and
            scene_actor_bindings_valid(v['actorBindings']) and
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
        return all(keys(e,('from','to')) and all(type(e[k]) is str and e[k] in ids for k in ('from','to')) for e in edges)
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
                    row['title']==row['title'].strip() and not __import__('re').search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',row['title']) and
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
        if total>240 or not all(keys(l,('dialogueId','revision','officialRequestId','lineId')) and
                match(l['dialogueId'],r'request\.official\.[a-f0-9]{64}') and type(l['revision']) is int and
                1<=l['revision']<9007199254740991 and match(l['officialRequestId'],r'request\.official\.[a-f0-9]{64}') and
                match(l['lineId'],r'(?:line-[1-9][0-9]{0,4}|beat-[a-z][a-z0-9_-]{0,63})') for l in b['lines']):
            return False
        lines=b['lines'];first=lines[0]
        if len({l['lineId'] for l in lines})!=len(lines):return False
        for i,l in enumerate(lines):
            if any(l[k]!=first[k] for k in ('dialogueId','revision','officialRequestId')):return False
            if first['lineId'].startswith('line-'):
                if l['lineId']!='line-'+str(int(first['lineId'][5:])+i):return False
            elif not l['lineId'].startswith('beat-'):return False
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
            rows={None:graph.get('playerActorId')}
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
               'actor-bindings.json':{'actorBindings':content['actorBindings'], **({'playerActorId':content['playerActorId']} if 'playerActorId' in content else {})},
               'map-bindings.json':{k:content[k] for k in ('maps','mapBindings','mapArrivals','mapWarps') if k in content}}
        if 'mapObjects' in content:files['map-objects.json']={'mapObjects':content['mapObjects']}
        if 'cinematicBindings' in content:files['cinematic-bindings.json']={'cinematicBindings':content['cinematicBindings']}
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
