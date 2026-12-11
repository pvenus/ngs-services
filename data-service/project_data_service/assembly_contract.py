from unicodedata import category
"""Exact Binari assembly metadata; mirrored by the PDS and Request Service."""
import json,re
V2='ngs.assembly-generate.v2'
V3='ngs.assembly-generate.v3'
V4='ngs.assembly-generate.v4'
KINDS={'assembly.generate':('ngs.assembly-generate.v1',V2,V3,V4),'assembly.update':('ngs.assembly-update.v1',)}
TYPE='binari.ritual-well-water-demo'
SPIRIT_TYPE='binari.ritual-spirit-manifestation'
STATE='ngs.assembly.v1'
ROLES=('table','bowl','well','lid')
LIMIT=65536
MAX_REV=2**53-2
OID=r'request\.official\.[a-f0-9]{64}'
SLUG=r'[a-z0-9]+(?:[-._][a-z0-9]+)*'
REGION=r'[a-z][a-z0-9-]{0,31}'
HASH=r'[a-f0-9]{64}'
PORTAL_STATES=('altar-empty','carried-empty','carried-filled','altar-filled')
FIELDS=('schemaVersion','projectId','assemblyId','revision','updatedAt','officialRequestId','title','map','puzzles')

def keys(v,fields):return type(v)is dict and set(v)==set(fields)
def match(v,pat):return type(v)is str and re.fullmatch(pat,v) is not None
def int_range(v,a,b):return type(v)is int and a<=v<=b
def clean(v,n):
    return type(v)is str and 1<=len(v.encode('utf-16-le'))//2<=n and v==v.strip().strip('\ufeff').strip() and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',v)
def slug(v):return match(v,SLUG) and 2<=len(v)<=80
def pin(v):
    return keys(v,('propId','revision','sha256')) and slug(v['propId']) and int_range(v['revision'],1,MAX_REV) and match(v['sha256'],HASH)
def image_scale(v):return type(v)is int and (v==5 or 10<=v<=100 and v%10==0)
def binding_pin(v):
    if type(v)is not dict:return False
    if 'imageScalePercent' not in v:return pin(v)
    return image_scale(v['imageScalePercent']) and pin({k:x for k,x in v.items() if k!='imageScalePercent'})
def xy(v,a,b):return int_range(v['x'],a,b) and int_range(v['y'],a,b)
def station(v):return keys(v,('regionId','x','y')) and match(v['regionId'],REGION) and xy(v,10,90)
def offset(v):return keys(v,('x','y')) and xy(v,-12,12)
def valid_conditions(v):
    if type(v)is not list or len(v)>16:return False
    ids=set()
    for c in v:
        if not (keys(c,('portalId','propRole','requiredState')) and match(c['portalId'],REGION) and c['portalId'] not in ids and
                c['propRole']=='bowl' and c['requiredState'] in PORTAL_STATES):return False
        ids.add(c['portalId'])
    return True

def condition_index(rows):
    return {(p['id'],c['portalId']):c for p in rows for c in p.get('portalConditions',())}

def affected_conditions_exist(previous,current,graph):
    prior=condition_index(previous)
    portals={e['id'] for e in graph['connections'] if 'id' in e}
    return all(c==prior.get(k) or c['portalId'] in portals for k,c in condition_index(current).items())

WATER_STATES={'bowl':{'altar-empty':(False,'empty'),'carried-empty':(True,'empty'),
                     'carried-filled':(True,'filled'),'altar-filled':(False,'filled')},
              'well':{'ready':(False,'ready')},'altar':{'ready':(False,'ready')},
              'lid':{'closed':(False,'closed'),'open':(False,'open')}}
WATER_RULES=(
 ('inventory.move.v1','pickup','bowl',None,'bowl','altar-empty','carried-empty',()),
 ('switch.v1','activate','lid',None,'lid','closed','open',()),
 ('prop.interact.v1','drop','well','bowl','bowl','carried-empty','carried-filled',(('lid','open'),)),
 ('inventory.move.v1','drop','altar','bowl','bowl','carried-filled','altar-filled',()),
)
def checked_action(a):
    return (a['kind'],a['target'],a['item']) if keys(a,('kind','target','item')) else None
def valid_definition(v):
    if not (keys(v,('schemaVersion','entities','rules','goal','solution')) and v['schemaVersion']=='ngs.puzzle-definition.v1' and
            type(v['entities'])is list and len(v['entities'])==4 and type(v['rules'])is list and len(v['rules'])==4 and
            v['goal']=={'role':'bowl','state':'altar-filled'} and type(v['solution'])is list and len(v['solution'])==4):return False
    active={}
    for e in v['entities']:
        if not (keys(e,('role','initial','states')) and type(e['role'])is str and e['role'] in WATER_STATES and
                e['role'] not in active and type(e['states'])is list):return False
        expected=WATER_STATES[e['role']]
        if e['initial']!=next(iter(expected)) or len(e['states'])!=len(expected):return False
        seen=set()
        for s in e['states']:
            if not (keys(s,('id','held','payload')) and type(s['id'])is str and s['id'] in expected and s['id'] not in seen and
                    type(s['held'])is bool and (s['held'],s['payload'])==expected[s['id']]):return False
            seen.add(s['id'])
        active[e['role']]=e['initial']
    leftover=list(WATER_RULES)
    for r in v['rules']:
        if not (keys(r,('module','action','from','to','requires')) and keys(r['from'],('role','state')) and
                keys(r['to'],('role','state')) and r['to']['role']==r['from']['role'] and type(r['requires'])is list and
                all(keys(x,('role','state')) for x in r['requires'])):return False
        a=checked_action(r['action'])
        if a is None:return False
        t=(r['module'],*a,r['from']['role'],r['from']['state'],r['to']['state'],tuple((x['role'],x['state']) for x in r['requires']))
        if t not in leftover:return False
        leftover.remove(t)
    for a in v['solution']:
        step=checked_action(a)
        rule=next((r for r in WATER_RULES if r[1:4]==step),None)
        if not rule:return False
        _,_,_,_,role,before,after,conditions=rule
        if active[role]!=before or any(active[k]!=value for k,value in conditions):return False
        active[role]=after
    return active['bowl']=='altar-filled'

def definitions_preserved(prior,next_puzzles):
    before={p['id']:p['definition'] for p in prior if 'definition' in p}
    # A user may explicitly remove the entire row. Retained definitions cannot be rewritten or stripped.
    return all(p.get('definition')==before.get(p['id']) for p in next_puzzles)

def valid_z_order(v,roles):
    return type(v)is dict and bool(v) and all(k in roles and int_range(z,-1000,1000) for k,z in v.items())
def sprinkle(v):
    return (keys(v,('id','layout','binding')) and match(v['id'],r'[a-z][a-z0-9-]{0,63}') and
            station(v['layout']) and pin(v['binding']))

def generated_ground(v,style):
    return (keys(v,('id','layout','visual')) and v['visual']==style and
            match(v['id'],r'[a-z][a-z0-9-]{0,63}') and station(v['layout']))

def sprinkle_step(v):
    if type(v) is not dict:return False
    order='afterOfferingTriggerId' in v
    sight='requiresSpiritSight' in v
    generated=v.get('visual')=='spirit-trace'
    field='visual' if generated else 'binding'
    if not keys(v,('id','layout',field)+(('afterOfferingTriggerId',) if order else ())+(('requiresSpiritSight',) if sight else ())):return False
    if order and not match(v['afterOfferingTriggerId'],r'[a-z][a-z0-9-]{0,63}'):return False
    if sight and type(v['requiresSpiritSight']) is not bool:return False
    point={k:v[k] for k in ('id','layout',field)}
    return (v.get('requiresSpiritSight') is True and generated_ground(point,'spirit-trace')) if generated else sprinkle(point)

def epilogue(v):
    if type(v) is not dict:return False
    generated=v.get('visual')=='gate-puddle'
    field='visual' if generated else 'binding'
    if not keys(v,('id','layout',field,'afterTriggerId')) or not match(v['afterTriggerId'],r'[a-z][a-z0-9-]{0,63}'):return False
    point={k:v[k] for k in ('id','layout',field)}
    return generated_ground(point,'gate-puddle') if generated else sprinkle(point)

def trail(v):
    if type(v) is not dict:return False
    ep='epilogue' in v
    cinematic='encounter' in v
    extra=(('epilogue',) if ep else ())+(('encounter','encounterEndBeat') if cinematic else ())
    if not keys(v,('afterTriggerId','points')+extra) or not match(v['afterTriggerId'],r'[a-z][a-z0-9-]{0,63}'):return False
    if cinematic and (v['encounter']!='cinematic-skip' or not match(v['encounterEndBeat'],r'[a-z][a-z0-9-]{0,63}')):return False
    points=v['points']
    return (type(points) is list and 2<=len(points)<=8 and
            all(sprinkle(x) or generated_ground(x,'door-omen' if i==len(points)-1 else 'footprint') for i,x in enumerate(points)) and
            (not ep or epilogue(v['epilogue'])))

def milestone_index(rows):
    return {p['id']:{k:p[k] for k in ('sprinkle','trail') if k in p} for p in rows if 'sprinkle' in p or 'trail' in p}

def trail_links(flow,rows):
    cues=[] if flow is None else flow['triggers']
    by_id={t['id']:i for i,t in enumerate(cues)}
    for p in rows:
        unlock=p.get('sprinkle',{}).get('afterOfferingTriggerId')
        if unlock:
            oi=by_id.get(unlock)
            if oi is None or cues[oi]['kind']!='puzzle.completed' or cues[oi]['targetId']!=p['id']:return False
            def after_sprinkle(t):return t['kind']=='puzzle.completed' and t['targetId']==p['sprinkle']['id']
            if not any(map(after_sprinkle,cues[oi+1:])) or any(map(after_sprinkle,cues[:oi])):return False
        if 'trail' not in p:continue
        follow=p['trail']
        i=by_id.get(follow['afterTriggerId'])
        if i is None or cues[i]['kind']!='puzzle.completed' or cues[i]['targetId']!=p['sprinkle']['id']:return False
        final=follow['points'][-1]['id']
        if any(t['kind']=='puzzle.completed' and t['targetId']==final for t in cues[:i]):return False
        if 'epilogue' in follow:
            ep=follow['epilogue'];j=by_id.get(ep['afterTriggerId'])
            if j is None or j<=i or cues[j]['kind']!='puzzle.completed' or cues[j]['targetId']!=final:return False
            if any(t['kind']=='puzzle.completed' and t['targetId']==ep['id'] for t in cues[:j]):return False
    return True

def puzzles(v,well_only=False):
    if type(v)is not list or not 0<=len(v)<=32:return False
    ids=set()
    fields=('id','type','layout','attachments','bindings')
    for p in v:
        optional=tuple(k for k in ('scale','portalConditions','definition','zOrder','sprinkle','trail') if type(p)is dict and k in p)
        if not (keys(p,fields+optional) and slug(p['id']) and p['id'] not in ids):return False
        if p['type']==SPIRIT_TYPE and not well_only:
            if any(k in optional for k in ('portalConditions','definition','sprinkle','trail')):return False
            if not (keys(p['layout'],('spirit',)) and station(p['layout']['spirit']) and
                    keys(p['attachments'],()) and keys(p['bindings'],('spirit',)) and binding_pin(p['bindings']['spirit']) and
                    ('scale' not in optional or keys(p['scale'],('spirit',)) and int_range(p['scale']['spirit'],10,300))):return False
        else:
            if 'sprinkle' in optional:
                step=p['sprinkle']
                if not sprinkle_step(step) or step['id'] in ids or step['id']==p['id']:return False
                ids.add(step['id'])
            if 'trail' in optional:
                if 'sprinkle' not in optional or not trail(p['trail']):return False
                for pt in p['trail']['points']+([p['trail']['epilogue']] if 'epilogue' in p['trail'] else []):
                    if pt['id'] in ids or pt['id']==p['id']:return False
                    ids.add(pt['id'])
            if 'definition' in optional and not valid_definition(p['definition']):return False
            if 'scale' in optional and not (keys(p['scale'],ROLES) and all(int_range(x,10,300) for x in p['scale'].values())):return False
            if 'portalConditions' in optional and not valid_conditions(p['portalConditions']):return False
            if not (p['type']==TYPE and
                    keys(p['layout'],('altar','well')) and all(station(x) for x in p['layout'].values()) and
                    keys(p['attachments'],('bowl','lid')) and all(offset(x) for x in p['attachments'].values()) and
                    keys(p['bindings'],ROLES) and all(binding_pin(x) for x in p['bindings'].values()) and
                    len({x['propId'] for x in p['bindings'].values()})==4):return False
        if 'zOrder' in optional and not valid_z_order(p['zOrder'],('spirit',) if p['type']==SPIRIT_TYPE else ROLES):return False
        ids.add(p['id'])
    return True

def story_warp(v):
    return (keys(v,('regionId','x','y','facing')) and match(v['regionId'],REGION) and xy(v,0,100) and
            v['facing'] in ('n','ne','e','se','s','sw','w','nw'))

SCENE_KEY=r'[a-z][a-z0-9-]{0,63}'
PROP_EVENT_TARGET=r'[a-z0-9][a-z0-9-]{0,63}:[a-z][a-z0-9-]{0,63}'
def scene_flags(v):
    return type(v) is list and 1<=len(v)<=16 and all(match(x,SCENE_KEY) for x in v) and len(set(v))==len(v)

def scene_state(v,cues):
    if (not keys(v,('rules','waypoints')) or type(v['rules']) is not list or len(v['rules'])>64 or
        type(v['waypoints']) is not list or len(v['waypoints'])>32):return False
    cue_ids={c['id'] for c in cues}
    events,flags,portals=set(),set(),set()
    for rule in v['rules']:
        prop=type(rule) is dict and rule.get('event')=='prop.state'
        if (not keys(rule,('event','targetId','set')+(('state',) if prop else ())) or
            rule['event'] not in ('prop.state','puzzle.completed','story.completed') or
            not scene_flags(rule['set']) or not match(rule['targetId'],PROP_EVENT_TARGET if prop else SCENE_KEY) or
            (prop and not match(rule['state'],SCENE_KEY)) or
            (rule['event']=='story.completed' and rule['targetId'] not in cue_ids)):return False
        key=(rule['event'],rule['targetId'],rule.get('state'))
        if key in events:return False
        events.add(key);flags.update(rule['set'])
    for w in v['waypoints']:
        if (not keys(w,('portalId','requires')) or not match(w['portalId'],REGION) or w['portalId'] in portals or
            not scene_flags(w['requires']) or not set(w['requires'])<=flags):return False
        portals.add(w['portalId'])
    return True

def completion_ids(rows):
    return ({r['id'] for r in rows}|{r['sprinkle']['id'] for r in rows if 'sprinkle' in r}|
            {r['trail']['points'][-1]['id'] for r in rows if 'trail' in r}|
            {r['trail']['epilogue']['id'] for r in rows if 'epilogue' in r.get('trail',{})})

def scene_state_targets(flow,rows,graph=None):
    if not flow or 'sceneState' not in flow:return True
    config=flow['sceneState']
    origins={r['id'] for r in rows}
    complete=completion_ids(rows)
    if any((r['targetId'].split(':',1)[0] not in origins if r['event']=='prop.state' else
            r['event']=='puzzle.completed' and r['targetId'] not in complete) for r in config['rules']):return False
    if graph is not None:
        portals={c.get('id') for c in graph['connections']}
        if any(w['portalId'] not in portals for w in config['waypoints']):return False
    return True

def story_flow(v):
    if v is None:return True
    scene=('sceneState',) if type(v)is dict and 'sceneState' in v else ()
    finish=('finishAfterTriggerId',) if type(v)is dict and 'finishAfterTriggerId' in v else ()
    if not keys(v,('storyId','storyRevision','storyOfficialId','triggers')+scene+finish) or not all(match(v[k],OID) for k in ('storyId','storyOfficialId')) or not int_range(v['storyRevision'],1,MAX_REV):return False
    if type(v['triggers']) is not list or not 1<=len(v['triggers'])<=32:return False
    if finish and (type(v['triggers'][-1]) is not dict or v['triggers'][-1].get('id')!=v['finishAfterTriggerId']):return False
    seen=set()
    pat=r'[a-z][a-z0-9-]{0,63}'
    for t in v['triggers']:
        area=type(t) is dict and t.get('kind')=='area.enter'
        optional=tuple(k for k in ('warp','lockControls','playbackRate','cinematicFades','cinematicBgm') if type(t) is dict and k in t)
        if not keys(t,('id','kind','targetId','fromBeatId','toBeatId')+(('area',) if area else ())+optional) or t['kind'] not in ('region.enter','area.enter','puzzle.completed') or not all(match(t[k],pat) for k in ('id','targetId','fromBeatId','toBeatId')) or t['id'] in seen:return False
        if area and (not keys(t['area'],('x','y','radius')) or not all(int_range(t['area'][k],0,100) for k in ('x','y')) or not int_range(t['area']['radius'],1,35)):return False
        if 'warp' in optional and not story_warp(t['warp']):return False
        if 'lockControls' in optional and type(t['lockControls']) is not bool:return False
        if 'playbackRate' in optional and (type(t['playbackRate']) not in (int,float) or not 0.1<=t['playbackRate']<=2):return False
        if 'cinematicBgm' in optional:
            cuts=t['cinematicBgm']
            if type(cuts) is not dict or not 1<=len(cuts)<=32 or any(not match(beat,pat) or pin is None or not bgm_pin(pin) for beat,pin in cuts.items()):return False
        if 'cinematicFades' in optional:
            cuts=t['cinematicFades']
            if type(cuts) is not dict or not 1<=len(cuts)<=32:return False
            if any(not match(beat,pat) or not keys(cut,('inMs','outMs','overlap')) or
                   not int_range(cut['inMs'],0,10000) or not int_range(cut['outMs'],0,10000) or
                   type(cut['overlap']) is not bool for beat,cut in cuts.items()):return False
        seen.add(t['id'])
    return not scene or scene_state(v['sceneState'],v['triggers'])

def story_targets(flow,graph,rows):
    if not trail_links(flow,rows) or not scene_state_targets(flow,rows,graph):return False
    if flow is None:return True
    regions={r['id'] for r in graph['regions']}
    puzzles_ids=completion_ids(rows)
    return all(t['targetId'] in (puzzles_ids if t['kind']=='puzzle.completed' else regions) and
               ('warp' not in t or t['warp']['regionId'] in regions) for t in flow['triggers'])

def bgm_pin(v):
    return v is None or (keys(v,('id','sha256')) and match(v['id'],r'(?:request[.]official|audio[.]import)[.][a-f0-9]{64}') and match(v['sha256'],r'[a-f0-9]{64}'))
def outro(v,flow):
    if type(v) is not dict or not flow or not flow.get('finishAfterTriggerId'):return False
    audio='audioFadeMs' in v
    if not keys(v,('clips','bgm')+(('audioFadeMs',) if audio else ())) or v['bgm'] is None or not bgm_pin(v['bgm']):return False
    if audio and not int_range(v['audioFadeMs'],0,10000):return False
    clips=v['clips']
    if type(clips) is not list or not 1<=len(clips)<=8:return False
    seen=set()
    for i,c in enumerate(clips):
        card=type(c) is dict and 'titleCard' in c
        if not keys(c,('sequenceId','playbackRate','fade')+(('titleCard',) if card else ())) or not match(c['sequenceId'],OID) or c['sequenceId'] in seen:return False
        if card and (i!=len(clips)-1 or not keys(c['titleCard'],('title','subtitle')) or
                     not all(clean(v,60) and not any(category(ch) in ('Cc','Cf','Cs','Zl','Zp') for ch in v) for v in c['titleCard'].values())):return False
        if type(c['playbackRate']) not in (int,float) or not .5<=c['playbackRate']<=.7:return False
        f=c['fade']
        if not keys(f,('inMs','outMs','overlap')) or not all(int_range(f[k],0,10000) for k in ('inMs','outMs')) or type(f['overlap']) is not bool:return False
        seen.add(c['sequenceId'])
    return True
def cinematic_transitions(v,flow,ending):
    if type(v)is not list or len(v)>128:return False
    scopes={r['id'] for r in (flow or {}).get('triggers',[])}
    clips=(ending or {}).get('clips',[])
    outro_edges={(a['sequenceId'],b['sequenceId']) for a,b in zip(clips,clips[1:])}
    seen=set()
    for row in v:
        if not keys(row,('scopeId','fromSequenceId','toSequenceId','mode','durationMs')):return False
        scope,a,b,mode,ms=(row[k] for k in ('scopeId','fromSequenceId','toSequenceId','mode','durationMs'))
        if (type(scope)is not str or (scope!='outro' and scope not in scopes) or
            not match(a,OID) or not match(b,OID) or mode not in ('fade','paperTurn','burnDissolve') or
            not (int_range(ms,0,0) if mode=='fade' else int_range(ms,100,1800))):return False
        if scope=='outro' and (a,b) not in outro_edges:return False
        key=(scope,a,b)
        if key in seen:return False
        seen.add(key)
    return True

def cinematic_story_edges(flow,story):
    beats=story['script']['beats']
    index={b['id']:i for i,b in enumerate(beats)}
    links={b['beatId']:b['cinematicId'] for b in story['bindings']['cinematics']}
    edges=set()
    for trigger in (flow or {}).get('triggers',[]):
        start,end=index.get(trigger['fromBeatId'],-1),index.get(trigger['toBeatId'],-1)
        if start<0 or end<start:continue
        section=beats[start:end+1]
        for a,b in zip(section,section[1:]):
            left,right=links.get(a['id']),links.get(b['id'])
            if a['kind']==b['kind']=='cinematic' and left and right:
                edges.add((trigger['id'],left,right))
    return edges

def content(v):
    return keys(v,('title','mapId','puzzles')+tuple(k for k in ('storyFlow','bgm','outro','cinematicTransitions') if type(v)is dict and k in v)) and bgm_pin(v.get('bgm')) and story_flow(v.get('storyFlow')) and ('outro' not in v or v['outro'] is None and 'storyFlow' in v and v['storyFlow'] is None or outro(v['outro'],v.get('storyFlow'))) and ('cinematicTransitions' not in v or cinematic_transitions(v['cinematicTransitions'],v.get('storyFlow'),v.get('outro'))) and clean(v['title'],100) and match(v['mapId'],OID) and puzzles(v['puzzles']) and ('storyFlow' not in v or (trail_links(v['storyFlow'],v['puzzles']) and scene_state_targets(v['storyFlow'],v['puzzles'])))
def state(v):
    return (keys(v,FIELDS+tuple(k for k in ('storyFlow','bgm','outro','cinematicTransitions') if type(v)is dict and k in v)) and bgm_pin(v.get('bgm')) and story_flow(v.get('storyFlow')) and ('outro' not in v or outro(v['outro'],v.get('storyFlow'))) and ('cinematicTransitions' not in v or cinematic_transitions(v['cinematicTransitions'],v.get('storyFlow'),v.get('outro'))) and v['schemaVersion']==STATE and v['projectId']=='binari' and
            all(match(v[k],OID) for k in ('assemblyId','officialRequestId')) and int_range(v['revision'],1,MAX_REV) and
            int_range(v['updatedAt'],1,2**53-1) and clean(v['title'],100) and
            keys(v['map'],('mapId','revision','officialRequestId')) and
            all(match(v['map'][k],OID) for k in ('mapId','officialRequestId')) and int_range(v['map']['revision'],1,MAX_REV) and puzzles(v['puzzles']) and trail_links(v.get('storyFlow'),v['puzzles']) and scene_state_targets(v.get('storyFlow'),v['puzzles']))
def puzzle_plan(v,allow_spirit=False):
    if type(v)is not list or not 1<=len(v)<=8:return False
    ids=set()
    for p in v:
        base=('id','type','intent')
        if not ((keys(p,base) and p['type']==TYPE or
                 allow_spirit and keys(p,base+('prop',)) and p['type']==SPIRIT_TYPE and pin(p['prop'])) and
                slug(p['id']) and p['id'] not in ids and (p['intent']=='' or clean(p['intent'],1000))):return False
        ids.add(p['id'])
    return True
def payload(v,kind):
    if type(v)is not dict or kind not in KINDS:return False
    gen=kind=='assembly.generate'
    base=('schemaVersion','projectId')
    batch=v.get('schemaVersion') in (V2,V3,V4)
    return (keys(v,base+(('title','mapId','intent','puzzles' if batch else 'puzzleType') if gen else
                         ('assemblyId','expectedRevision','puzzles'))) and
            v['schemaVersion'] in KINDS[kind] and v['projectId']=='binari' and
            ((clean(v['title'],100) and match(v['mapId'],OID) and clean(v['intent'],2000) and
              ((puzzle_plan(v['puzzles'],v['schemaVersion']==V3) and (v['schemaVersion']!=V4 or len(v['puzzles'])==1)) if batch else v['puzzleType']==TYPE)) if gen else
            (match(v['assemblyId'],OID) and int_range(v['expectedRevision'],1,MAX_REV-1) and puzzles(v['puzzles'],well_only=True))))
def graph_reaches(graph,start):
    seen={start};pending=[start]
    edges={}
    for e in graph['connections']:edges.setdefault(e['from'],[]).append(e['to'])
    while pending:
        for target in edges.get(pending.pop(),[]):
            if target not in seen:seen.add(target);pending.append(target)
    return seen
def playable(graph,rows):
    ids={r['id'] for r in graph['regions']}
    visit=graph_reaches(graph,graph['startRegionId'])
    for p in rows:
        if p['type']==SPIRIT_TYPE:
            if p['layout']['spirit']['regionId'] not in ids & visit:return False
            continue
        a,w=(p['layout'][k]['regionId'] for k in ('altar','well'))
        if a not in ids or w not in ids or a not in visit or w not in visit or w not in graph_reaches(graph,a) or a not in graph_reaches(graph,w):return False
        progression=([p['sprinkle']['layout']['regionId']] if 'sprinkle' in p else [])+[pt['layout']['regionId'] for pt in p.get('trail',{}).get('points',[])]
        if 'epilogue' in p.get('trail',{}):progression.append(p['trail']['epilogue']['layout']['regionId'])
        for target in progression:
            if target not in ids & graph_reaches(graph,a if p.get('sprinkle',{}).get('afterOfferingTriggerId') else w):return False
            w=target
    return True
def wire(v):return json.dumps(v,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False).encode()
