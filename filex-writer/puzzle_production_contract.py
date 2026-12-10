"""Map-independent, authored puzzle recipes and their pinned graphics."""
import re

TARGET = 'puzzle-recipes'
SCHEMA = 'ngs.puzzle-production-catalog'
DESIGN = {'id':'binari.resonance-prologue','revision':1}
ROLES = ('bell','candle','relay','blocker','goal')
REQUIRED = ('bell','candle','blocker','goal')


def exact(v,keys):
    return type(v) is dict and set(v)==set(keys)


def id_valid(v):
    return type(v) is str and re.fullmatch(r'[a-z0-9-]{1,64}',v) is not None


def safe_revision(v):
    return type(v) is int and 0<v<2**53


def asset(v):
    return v is None or (exact(v,('propId','revision','sha256')) and id_valid(v['propId']) and
           safe_revision(v['revision']) and type(v['sha256']) is str and re.fullmatch(r'[a-f0-9]{64}',v['sha256']) is not None)


def recipe(v):
    return (exact(v,('id','title','design','resources')) and id_valid(v['id']) and type(v['title']) is str and
            1<=len(v['title'].encode('utf-16-le'))//2<=80 and v['title'].strip()==v['title'] and
            not re.search(r'[\x00-\x1f\x7f]',v['title']) and
            exact(v['design'],('id','revision')) and type(v['design']['revision']) is int and v['design']==DESIGN and
            exact(v['resources'],ROLES) and all(exact(s,('on','off')) and asset(s['on']) and asset(s['off']) and
            (r not in REQUIRED or s['on'] is not None) for r,s in v['resources'].items()))


def catalogue(v):
    return (exact(v,('recipes',)) and type(v['recipes']) is list and all(recipe(x) for x in v['recipes']) and
            len({x['id'] for x in v['recipes']})==len(v['recipes']))


def production(v):
    return (exact(v,('catalog','recipe')) and recipe(v['recipe']) and exact(v['catalog'],('revision','officialRequestId')) and
            safe_revision(v['catalog']['revision']) and type(v['catalog']['officialRequestId']) is str and
            re.fullmatch(r'request\.official\.[a-f0-9]{64}',v['catalog']['officialRequestId']) is not None)


def matches(v,head):
    return (production(v) and type(head) is dict and head.get('schemaVersion')==SCHEMA and catalogue(head.get('content')) and
            all(head.get(k)==v['catalog'][k] for k in ('revision','officialRequestId')) and
            any(r==v['recipe'] for r in head['content']['recipes']))


def graphics_match(assembly):
    p=assembly.get('production')
    if not p:
        return True
    for puzzle in assembly['puzzles']:
        if 'placement' not in puzzle:
            continue
        placement=puzzle['placement']
        expected=[]
        for item in placement['pieces']:
            slot=p['recipe']['resources'][item['kind']]
            if slot['on'] or slot['off']:
                expected.append({'node':item['id'],'on':slot['on'],'off':slot['off']})
        if placement['graphics']!=expected:
            return False
    return True
