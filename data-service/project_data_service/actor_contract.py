"""Typed Actor metadata and request boundary; workspace settings are immutable to Codex."""
import json
import re

PATH='/v1/actors/ownership/workflow-actor'
CAP='workflow.actor.v1'
WRITER='/v1/workflow/actors'
TASK='actor_metadata'
REQUEST=('actor.generate','actor.update')
MAP={'actor.generate':'ngs.actor-generate.v1','actor.update':'ngs.actor-update.v1'}
STATE='ngs.actor-metadata.v1'
OFFICIAL=r'request\.official\.[a-f0-9]{64}'
SAFE_ID=r'[a-zA-Z0-9][a-zA-Z0-9._:-]{0,159}'
DIRECTIONS=('nw','n','ne','w','e','sw','s','se')
SAFE_INT=2**53-1
LIMIT=64*1024
TRIM='\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'

def exact(v,fields):
    return type(v)is dict and set(v)==set(fields)

def match(v,pattern):
    return type(v)is str and re.fullmatch(pattern,v) is not None

def text(v,limit):
    return (type(v)is str and bool(v) and len(v.encode('utf-16-le','surrogatepass'))<=limit*2 and
            v==v.strip(TRIM) and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',v))

def revision(v,maximum=SAFE_INT):
    return type(v)is int and 1<=v<=maximum

def wire(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def valid_folder(v,npc):
    if type(v)is not str or len(v)>700:return False
    p=v.split('/')
    if len(p)!=7 or p[0]!='npcs' or p[1]!=npc or not all(match(x,r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}') for x in p):return False
    if p[2]=='spritesheets':
        return match(p[3],OFFICIAL) and p[4] in DIRECTIONS and p[5] in ('quarter','pixel','source') and p[6]=='frames'
    if p[6] not in DIRECTIONS:return False
    if p[2]=='animation-items':return match(p[3],r'animation\.[a-f0-9]{64}') and p[4:6]==['assets','raw']
    return p[2]=='assets' and p[3] in ('animation-sequences','animation-alpha','animation-processed-directions','animation-frames') and p[4] in ('idle','combat','representative')

def settings(v):
    has_movement=type(v)is dict and 'movement' in v
    extra=tuple(key for key in ('movement','displayScalePercent') if type(v)is dict and key in v)
    if not exact(v,('name','npcId','tts','motions',*extra)) or not text(v['name'],100) or not match(v['npcId'],SAFE_ID):return False
    if 'displayScalePercent' in v:
        scale=v['displayScalePercent']
        if type(scale) not in (int,float) or not 1<=scale<=400 or int(scale)!=scale:return False
    if has_movement:
        movement=v['movement']
        if (not exact(movement,('walkSpeed','runSpeed')) or
                not all(type(n) in (int,float) and 1<=n<=2000 and int(n)==n for n in movement.values()) or
                movement['runSpeed']<movement['walkSpeed']):return False
    t=v['tts'];m=v['motions']
    if t is not None and not (exact(t,('id','sha256')) and match(t['id'],SAFE_ID) and match(t['sha256'],r'[a-f0-9]{64}')):return False
    if type(m)is not list or len(m)>24:return False
    used=set()
    def slots(lane):
        return exact(lane,DIRECTIONS) and all(pin is None or exact(pin,('folderPath',)) and valid_folder(pin['folderPath'],v['npcId']) for pin in lane.values())
    for row in m:
        extra=tuple(key for key in ('framePercent','durationMs') if type(row)is dict and key in row)
        if 'framePercent' in extra and (type(row['framePercent']) is not int or not 0<=row['framePercent']<=100):return False
        if 'durationMs' in extra:
            ms=row['durationMs']
            if type(ms) not in (int,float) or not 100<=ms<=10000 or int(ms)!=ms:return False
        if not ((exact(row,('key','slots',*extra)) and slots(row['slots']) or
            exact(row,('key','variants',*extra)) and exact(row['variants'],('pixel','quarter')) and all(slots(lane) for lane in row['variants'].values()))
                and match(row['key'],r'[a-zA-Z][a-zA-Z0-9_-]{0,63}')):return False
        key=row['key'].lower()
        if key in used:return False
        used.add(key)
    return True

def request(v,kind):
    base=('schemaVersion','projectId','settings')
    extra=('intent',) if kind==REQUEST[0] else ('actorId','expectedRevision','expectedOfficialRequestId','characterNotes')
    return (kind in REQUEST and exact(v,base+extra) and v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and settings(v['settings']) and
            (text(v['intent'],4000) if kind==REQUEST[0] else match(v['actorId'],OFFICIAL) and revision(v['expectedRevision'],SAFE_INT-1) and
             match(v['expectedOfficialRequestId'],OFFICIAL) and text(v['characterNotes'],4000)) and len(wire(v))<=44*1024)

def state(v):
    return (exact(v,('schemaVersion','projectId','actorId','officialRequestId','revision','settings','intent','characterNotes')) and
         v['schemaVersion']==STATE and v['projectId']=='binari' and match(v['actorId'],OFFICIAL) and match(v['officialRequestId'],OFFICIAL) and
         revision(v['revision']) and (v['revision']!=1 or v['actorId']==v['officialRequestId']) and settings(v['settings']) and
         text(v['intent'],4000) and text(v['characterNotes'],4000) and len(wire(v))<LIMIT-1)

def result_ref(aid):return f'binari/cinematics/actors/{aid}/metadata.json'
