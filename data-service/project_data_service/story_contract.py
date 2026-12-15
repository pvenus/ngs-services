"""Strict Story requests, Codex scripts, and revision-guarded published metadata."""
import json
import re

PATH='/v1/stories/ownership/workflow-story'
CAP='workflow.story.v1'
WRITER='/v1/workflow/stories'
TASK='story_script'
REQUEST=('story.generate','story.update','story.revise','story.derive','character.design','prop.document')
MAP={'story.generate':'ngs.story-generate.v1','story.update':'ngs.story-update.v1','story.revise':'ngs.story-revise.v1','story.derive':'ngs.story-derive','character.design':'ngs.character-design','prop.document':'ngs.prop-document'}
STATE='ngs.story-metadata.v1'
OFFICIAL=r'request\.official\.[a-f0-9]{64}'
SLUG=r'[a-z][a-z0-9_-]{0,63}'
HASH=r'[a-f0-9]{64}'
SAFE_INT=2**53-1
LIMIT=64*1024
MARKDOWN_LIMIT=40*1024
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

def script(v):
    if not (exact(v,('roles','beats')) and type(v['roles'])is list and len(v['roles'])<=32 and
            type(v['beats'])is list and 1<=len(v['beats'])<=128):return False
    roles=set()
    for role in v['roles']:
        if not (exact(role,('id','label','description')) and match(role['id'],SLUG) and role['id'] not in roles and
                text(role['label'],100) and text(role['description'],1000)):return False
        roles.add(role['id'])
    beats=set()
    for beat in v['beats']:
        if not (exact(beat,('id','kind','roleId','text','direction')) and match(beat['id'],SLUG) and beat['id'] not in beats and
                beat['kind'] in ('dialogue','direction','cinematic') and text(beat['direction'],1000)):return False
        if beat['kind']=='dialogue':
            if not (match(beat['roleId'],SLUG) and beat['roleId'] in roles and text(beat['text'],4000)):return False
        elif beat['roleId'] is not None or beat['text']!='':return False
        beats.add(beat['id'])
    return len(wire(v))<=40*1024

def empty_bindings():return {'actors':[],'cinematics':[],'tts':[]}

def bindings(v,s):
    if not exact(v,('actors','cinematics','tts')):return False
    allowed={'actors':{x['id'] for x in s['roles']},
             'cinematics':{x['id'] for x in s['beats'] if x['kind']=='cinematic'},
             'tts':{x['id'] for x in s['beats'] if x['kind']=='dialogue'}}
    for name,owner,ref,ref_pattern in [('actors','roleId','actorId',OFFICIAL),('cinematics','beatId','cinematicId',OFFICIAL),('tts','beatId','voiceId',OFFICIAL)]:
        rows=v[name];extra=('sha256',) if name=='tts' else ();used=set()
        if type(rows)is not list or len(rows)>len(allowed[name]):return False
        for row in rows:
            if not (exact(row,(owner,ref,*extra)) and match(row[owner],SLUG) and row[owner] in allowed[name] and
                    row[owner] not in used and match(row[ref],ref_pattern) and (not extra or match(row['sha256'],HASH))):return False
            used.add(row[owner])
    return True

NPC=r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}'

def cast(v):
    if type(v)is not list or len(v)>16:return False
    ids=set()
    for row in v:
        if not (exact(row,('id','label','description','npcId')) and match(row['id'],SLUG) and row['id'] not in ids
                and text(row['label'],100) and text(row['description'],300) and
                (row['npcId'] is None or match(row['npcId'],NPC))):return False
        ids.add(row['id'])
    return True

def design_pin(v):
    return exact(v,('id','revision','officialRequestId')) and match(v['id'],OFFICIAL) and match(v['officialRequestId'],OFFICIAL) and revision(v['revision'])

def design(v):
    return exact(v,('kind','story','chapter')) and design_pin(v['story']) and (
        v['chapter'] is None if v['kind']=='chapter' else v['kind']=='dialogue' and design_pin(v['chapter']) and v['chapter']['id']!=v['story']['id'])

def references(v):
    return type(v)is list and 1<=len(v)<=16 and all(
        exact(r,('id','revision','officialRequestId','kind')) and r['kind'] in ('story','chapter','dialogue','character-overview','character-plan') and
        design_pin({k:r[k] for k in ('id','revision','officialRequestId')}) for r in v) and len({r['id'] for r in v})==len(v)

def character_link(v):
    return exact(v,('kind','id')) and v['kind'] in ('character-overview','character-plan') and match(v['id'],OFFICIAL)

def character_links(v):
    return type(v)is list and len(v)<=16 and all(character_link(r) for r in v) and len({r['id'] for r in v})==len(v)

def story_link(v):
    return exact(v,('kind','id')) and v['kind']=='story' and match(v['id'],OFFICIAL)

def story_link_ids(v):
    return type(v)is list and len(v)<=16 and all(match(i,OFFICIAL) for i in v) and len(set(v))==len(v)

def stored_references(v):
    return (type(v)is list and 1<=len(v)<=16 and all(character_link(r) or story_link(r) or references([r]) for r in v) and
            len({r['id'] for r in v})==len(v))

def link_references(refs):
    return [({'kind':r['kind'],'id':r['id']} if r['kind']=='story' or r['kind'].startswith('character-') else r) for r in refs]

def markdown_filename(v):
    if 'propDocument' in v:return 'overview.md'
    if 'character' not in v:return v.get('design',{}).get('kind','story')+'.md'
    return 'overview.md' if v['character']['kind']=='overview' else 'plan.md'

def image_npc_ids(ids):
    return type(ids)is list and all(match(npc,NPC) for npc in ids) and len(set(ids))==len(ids) and len(wire(ids))<=32*1024

def character(v):
    return exact(v,('kind','category','base','sourceNpcId')+(('imageNpcIds',) if type(v)is dict and 'imageNpcIds' in v else ())) and (
        'imageNpcIds' not in v or v['kind']=='overview' and image_npc_ids(v['imageNpcIds']) and bool(v['imageNpcIds'])) and (v['sourceNpcId'] is None or match(v['sourceNpcId'],NPC)) and (
        v['category'] is None and v['base'] is None if v['kind']=='overview' else v['kind']=='plan' and (v['category'] is None or text(v['category'],100)) and design_pin(v['base']))

def prop_ids(v):
    return (type(v)is list and len(v)<=128 and all(type(x)is str and 2<=len(x)<=80 and
            match(x,r'[a-z0-9]+(?:[-._][a-z0-9]+)*') for x in v) and len(set(v))==len(v))

def prop_document_ids(v):
    return type(v)is list and len(v)<=128 and all(match(x,OFFICIAL) for x in v) and len(set(v))==len(v)

def background_ids(v):
    return (type(v)is list and len(v)<=128 and all(match(x,r'background\.layers\.[a-f0-9]{64}') for x in v)
            and len(set(v))==len(v))

def request(v,kind,*,historical=False):
    if kind=='prop.document':
        if type(v)is not dict:return False
        mode=v.get('action')
        return (mode in ('generate','regenerate','link-images') and
                exact(v,('schemaVersion','projectId','action','title','intent','source')+(('imagePropIds',) if mode=='link-images' else ())) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and text(v['title'],100) and text(v['intent'],4000) and
                (v['source'] is None if mode=='generate' else design_pin(v['source'])) and
                (mode!='link-images' or prop_ids(v['imagePropIds'])))
    if type(v)is dict and 'propDocumentReferences' in v:
        refs=v['propDocumentReferences']
        return (kind=='story.update' and exact(v,('schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','propDocumentReferences')) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
                revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL) and
                prop_document_ids(refs))
    if kind=='character.design':
        if type(v)is not dict:return False
        mode=v.get('action')
        base=('schemaVersion','projectId','action','title','intent','source','sourceNpcId')
        return (exact(v,base+(('parentId',) if mode=='regenerate-plan' else ('imageNpcIds',) if mode=='link-npc' else ())) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and text(v['title'],100) and text(v['intent'],4000) and
                (v['sourceNpcId'] is None or match(v['sourceNpcId'],NPC)) and
                (v['source'] is None if mode=='generate' else
                 design_pin(v['source']) and v['sourceNpcId'] is None and image_npc_ids(v['imageNpcIds']) if mode=='link-npc' else
                 design_pin(v['source']) if mode=='regenerate' else
                 mode in ('plan','regenerate-plan') and design_pin(v['source']) and v['sourceNpcId'] is None and
                 (mode=='plan' or match(v['parentId'],OFFICIAL) and v['parentId']!=v['source']['id'])))
    if type(v)is dict and 'propReferences' in v:
        refs=v['propReferences']
        return (kind=='story.update' and exact(v,('schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','propReferences')) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
                revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL) and
                prop_ids(refs))
    if type(v)is dict and 'backgroundReferences' in v:
        refs=v['backgroundReferences']
        return (kind=='story.update' and exact(v,('schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','backgroundReferences')) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
                revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL) and
                background_ids(refs))
    if type(v)is dict and 'storyReferences' in v:
        refs=v['storyReferences']
        return (kind=='story.update' and exact(v,('schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','storyReferences')) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
                revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL) and
                story_link_ids(refs) and v['storyId'] not in refs)
    if type(v)is dict and 'characterReferences' in v:
        refs=v['characterReferences']
        return (kind=='story.update' and exact(v,('schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','characterReferences')) and
                v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
                revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL) and
                character_links(refs) and all(r['id']!=v['storyId'] for r in refs))
    if type(v)is dict and 'references' in v:
        refs=v['references']
        return kind!='story.update' and (historical or not isinstance(v.get('design'),dict)) and (references(refs) or kind=='story.revise' and refs==[]) and all(r['id']!=v.get('storyId') and (historical or kind not in ('story.generate','story.revise') or r['kind'] not in ('chapter','dialogue')) for r in refs) and len(wire(v))<=44*1024 and request({k:x for k,x in v.items() if k!='references'},kind,historical=historical)
    if kind=='story.derive':
        if type(v)is dict and type(v.get('design'))is dict and v['design'].get('kind')=='chapter' and (not historical or 'cast' not in v):
            editing='storyId' in v
            return (exact(v,('schemaVersion','projectId','title','intent','design')+(('storyId','expectedRevision','expectedOfficialRequestId') if editing else ())) and
                    v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and text(v['title'],100) and text(v['intent'],4000) and design(v['design']) and
                    (not editing or match(v['storyId'],OFFICIAL) and v['storyId']!=v['design']['story']['id'] and revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL)) and len(wire(v))<=44*1024)
        if type(v)is dict and type(v.get('design'))is dict and v['design'].get('kind')=='dialogue' and (not historical or 'cast' not in v):
            return (exact(v,('schemaVersion','projectId','title','intent','design')) and
                    v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and text(v['title'],100) and
                    text(v['intent'],4000) and design(v['design']) and len(wire(v))<=44*1024)
        return historical and exact(v,('schemaVersion','projectId','title','intent','design','cast')) and v['schemaVersion']==MAP[kind] and v['projectId']=='binari' and text(v['title'],100) and text(v['intent'],4000) and design(v['design']) and cast(v['cast']) and (
            (v['design']['kind']=='chapter' or bool(v['cast'])) and len({r['npcId'] for r in v['cast'] if r['npcId'] is not None})==sum(r['npcId'] is not None for r in v['cast'])) and len(wire(v))<=44*1024
    if type(v)is not dict or kind not in REQUEST:return False
    base=('schemaVersion','projectId')
    pin=('storyId','expectedRevision','expectedOfficialRequestId')
    extra=(('title','intent')+(('cast',) if 'cast' in v else ())) if kind==REQUEST[0] else pin+(('script','bindings') if kind==REQUEST[1] else ('instructions','cast')+(('title',) if 'title' in v else ()))
    if not (exact(v,base+extra) and v['schemaVersion']==MAP[kind] and v['projectId']=='binari'):return False
    if kind==REQUEST[0]:
        ok=text(v['title'],100) and text(v['intent'],4000) and ('cast' not in v or cast(v['cast']))
    else:
        ok=match(v['storyId'],OFFICIAL) and revision(v['expectedRevision'],SAFE_INT-1) and match(v['expectedOfficialRequestId'],OFFICIAL)
        ok=ok and (script(v['script']) and bindings(v['bindings'],v['script']) if kind==REQUEST[1] else text(v['instructions'],4000) and cast(v['cast']) and ('title' not in v or text(v['title'],100)))
    return ok and len(wire(v))<=44*1024

def markdown(v):
    return type(v)is str and bool(v.strip()) and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',v) and len(v.encode('utf-8'))<=MARKDOWN_LIMIT

def dialogue_markdown(v):
    return markdown(v) and all(re.fullmatch(r'- \*\*(?=\S)[^*|\[\]<>\r\n]{1,60}\*\* \[감정: (?=\S)[^*|\[\]<>\r\n]{1,80}\]: \S[^\r\n]*',line)
                               for line in v.strip().splitlines() if line.strip())

def markdown_state(v,*,stored=False):
    field='markdownSha256' if stored else 'markdown'
    keys=('schemaVersion','projectId','storyId','officialRequestId','revision','title','intent',field)
    return (exact(v,keys+tuple(k for k in ('references','character','design','propReferences','backgroundReferences','propDocument','propDocumentReferences') if type(v)is dict and k in v)) and
            v['schemaVersion']==STATE and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and
            match(v['officialRequestId'],OFFICIAL) and revision(v['revision']) and
            (v['revision']!=1 or v['storyId']==v['officialRequestId']) and text(v['title'],100) and text(v['intent'],4000) and
            ('references' not in v or 'character' not in v and stored_references(v['references']) and all(r['id']!=v['storyId'] for r in v['references'])) and
            ('backgroundReferences' not in v or 'character' not in v and 'design' not in v and background_ids(v['backgroundReferences'])) and
            ('propReferences' not in v or 'character' not in v and 'design' not in v and prop_ids(v['propReferences'])) and
            ('propDocument' not in v or exact(v['propDocument'],('imagePropIds',)) and prop_ids(v['propDocument']['imagePropIds']) and
             not any(k in v for k in ('character','design','references','propReferences','backgroundReferences','propDocumentReferences'))) and
            ('propDocumentReferences' not in v or not any(k in v for k in ('character','design','propDocument')) and prop_document_ids(v['propDocumentReferences'])) and
            ('character' not in v or character(v['character'])) and
            ('design' not in v or design(v['design']) and v['design']['story']['id']!=v['storyId'] and 'character' not in v and 'references' not in v) and
            (match(v[field],HASH) if stored else (dialogue_markdown(v[field]) if v.get('design',{}).get('kind')=='dialogue' else markdown(v[field]))) and len(wire(v))<LIMIT-1)

def legacy_main_markdown(v):
    lines=['# '+v['title']]
    if v['script']['roles']:
        lines.append('## 등장인물\n'+'\n'.join('- '+r['label']+': '+re.sub(r'\n+',' ',r['description']) for r in v['script']['roles']))
    lines.extend(b['direction'] for b in v['script']['beats'] if b['kind']!='dialogue')
    return '\n\n'.join(lines)

def legacy_character_markdown(v):
    return '\n\n'.join(b['direction'] for b in v['script']['beats'])

def state(v):
    if type(v)is dict and 'markdown' in v:return markdown_state(v)
    return (exact(v,('schemaVersion','projectId','storyId','officialRequestId','revision','title','intent','script','bindings')+(('cast',) if type(v)is dict and 'cast' in v else ())+(('design',) if type(v)is dict and 'design' in v else ())+(('references',) if type(v)is dict and 'references' in v else ())+(('character',) if type(v)is dict and 'character' in v else ())) and
         v['schemaVersion']==STATE and v['projectId']=='binari' and match(v['storyId'],OFFICIAL) and match(v['officialRequestId'],OFFICIAL) and
         revision(v['revision']) and (v['revision']!=1 or v['storyId']==v['officialRequestId'] and v['bindings']==empty_bindings()) and
         ('character' not in v or 'design' not in v and character(v['character'])) and ('references' not in v or (references(v['references']) if 'design' in v or 'character' in v else stored_references(v['references'])) and all(r['id']!=v['storyId'] for r in v['references'])) and ('design' not in v or design(v['design']) and v['design']['story']['id']!=v['storyId']) and text(v['title'],100) and text(v['intent'],4000) and script(v['script']) and bindings(v['bindings'],v['script']) and ('cast' not in v or cast(v['cast']) and {r['id'] for r in v['cast']}<={r['id'] for r in v['script']['roles']}) and len(wire(v))<LIMIT-1)

def result_ref(sid,is_character=False,parent=None,design=None,is_prop=False):
    if is_prop:return f'binari/prop-documents/{sid}/overview/metadata.json'
    if not is_character:
        return 'binari/stories/'+ '/'.join(story_parts(sid,design))
    return f"binari/character-plans/{parent}/plans/{sid}/metadata.json" if parent else f"binari/character-plans/{sid}/overview/metadata.json"

def character_parent(p):
    if p['schemaVersion']!=MAP['character.design']:return None
    if p['action']=='plan':return p['source']['id']
    if p['action']=='regenerate-plan':return p['parentId']
    return None

def request_identity(p,oid):
    is_character=p['schemaVersion']==MAP['character.design']
    is_prop=p['schemaVersion']==MAP['prop.document']
    editing=(is_prop or is_character) and p['action'] in ('regenerate','regenerate-plan','link-npc','link-images')
    return is_character,p['source']['id'] if editing else p.get('storyId',oid),p['source']['revision'] if editing else p.get('expectedRevision',0)

def story_parts(sid,design=None):
    if design is None:return (sid,'overview','metadata.json')
    return (design['story']['id'],design['kind']+'s',sid,'metadata.json')

# The Markdown contains the creative text exactly once. Invisible block markers
# store only stable scene/role identities and byte lengths for lossless readback.
SCRIPT_MARKER=b'<!-- ngs:story-source -->\n'
SCRIPT_SOURCE_LIMIT=80*1024

def script_markdown(v):
    rows=[SCRIPT_MARKER,b'# '+v['title'].encode()+b'\n\n']
    def entry(kind,ident,role,*parts):
        pieces=[p.encode() for p in parts]
        sizes=' '.join(str(len(piece)) for piece in pieces)
        rows.append(f'<!-- ngs:{kind} {ident} {role} {sizes} -->\n'.encode())
        rows.extend(piece+b'\n\n' for piece in pieces)
    for r in v['script']['roles']:entry('role',r['id'],'-',r['label'],r['description'])
    for b in v['script']['beats']:entry(b['kind'],b['id'],b['roleId'] or '-',b['direction'],b['text'])
    return b''.join(rows)

def decode_script_markdown(raw,meta):
    if not raw.startswith(SCRIPT_MARKER) or len(raw)>SCRIPT_SOURCE_LIMIT:raise ValueError('story source format')
    prefix=SCRIPT_MARKER+b'# '+meta['title'].encode()+b'\n\n'
    if not raw.startswith(prefix):raise ValueError('story source title')
    pos=len(prefix);roles=[];beats=[]
    while pos<len(raw):
        m=re.match(rb'<!-- ngs:(role|direction|cinematic|dialogue) ([a-z][a-z0-9_-]{0,63}) (-|[a-z][a-z0-9_-]{0,63}) ([0-9]{1,5}) ([0-9]{1,5}) -->\n',raw[pos:])
        if not m:raise ValueError('story source block')
        kind,ident,rid=map(bytes.decode,m.groups()[:3])
        pos+=m.end();parts=[]
        for n in map(int,m.groups()[3:]):
            end=pos+n
            if raw[end:end+2]!=b'\n\n':raise ValueError('story source length')
            parts.append(raw[pos:end].decode());pos=end+2
        if kind=='role':roles.append(dict(id=ident,label=parts[0],description=parts[1]))
        else:beats.append(dict(id=ident,kind=kind,roleId=None if rid=='-' else rid,direction=parts[0],text=parts[1]))
    return {'roles':roles,'beats':beats}

def restore_story_source(meta,raw):
    import hashlib
    if hashlib.sha256(raw).hexdigest()!=meta.get('markdownSha256'):raise ValueError('story source hash')
    row={k:v for k,v in meta.items() if k!='markdownSha256'}
    if 'bindings' in row:
        if 'script' in row or 'markdown' in row:raise ValueError('duplicate story source')
        row['script']=decode_script_markdown(raw,meta)
        if script_markdown(row)!=raw:raise ValueError('noncanonical story source')
    else:
        if not markdown_state(meta,stored=True):raise ValueError('story source metadata')
        row['markdown']=raw.decode()
    if not state(row):raise ValueError('story source state')
    return row

def read_story_source(fetch,sid,*,with_metadata=False):
    # Legacy published results remain readable; no legacy write route.
    base='canonical-files/binari/stories/'
    def get(path,limit):
        try:return fetch(base+path,limit)
        except FileNotFoundError:return None
    raw=get(sid+'/overview/metadata.json',LIMIT)
    location=sid+'/overview/'
    if raw is None:
        idx=get('.story-parents/'+sid+'.json',4096)
        if idx is not None:
            pin=json.loads(idx)
            if not exact(pin,('parentId','kind')) or not match(pin['parentId'],OFFICIAL) or pin['parentId']==sid or pin['kind'] not in ('chapter','dialogue'):
                raise ValueError('invalid story parent')
            location=pin['parentId']+'/'+pin['kind']+'s/'+sid+'/'
            raw=get(location+'metadata.json',LIMIT)
    if raw is None:
        location=sid+'/'
        raw=get(location+'metadata.json',LIMIT)
    if raw is None:raise FileNotFoundError(sid)
    row=json.loads(raw)
    if 'markdownSha256' in row:
        content=get(location+markdown_filename(row),SCRIPT_SOURCE_LIMIT)
        if content is None:raise FileNotFoundError('story Markdown')
        row=restore_story_source(row,content)
    if not state(row) or row['storyId']!=sid or 'character' in row:raise ValueError('invalid story source')
    if location not in (sid+'/', '/'.join(story_parts(sid,row.get('design'))[:-1])+'/'):raise ValueError('invalid story source owner')
    return (row,raw) if with_metadata else row
