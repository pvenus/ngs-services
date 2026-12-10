"""Typed placement/patch graph shared by the workflow and Filex boundaries."""
import math
import re
from .puzzle_production_contract import production as valid_production, graphics_match

TYPE = 'binari.ritual-assembly'
PUZZLE = 'binari.ritual-resonance'
EXTERNAL = 'binari.puzzle-result'
TARGET = 'ritual-assembly'
SCHEMA = 'ngs.ritual-assembly-placement'
KINDS = {'bell': ('heading', 'spread', 'strength', 'range'), 'candle': (),
         'relay': ('minInput', 'gain', 'phase'), 'goal': ('required',),
         'blocker': ('radius', 'bottom', 'propId', 'transmission')}
FROM = ('bell', 'candle', 'relay', 'in')
TO = ('candle', 'relay', 'goal', 'out')


def exact(v, keys):
    return type(v) is dict and set(v) == set(keys)


def match(v, pattern):
    return type(v) is str and re.fullmatch(pattern, v) is not None


def num(v, lo, hi):
    return type(v) in (int, float) and lo <= v <= hi and math.isfinite(v)


def oid(v):
    return match(v, r'request\.official\.[a-f0-9]{64}')


def pin(v):
    return (exact(v, ('revision', 'officialRequestId')) and type(v['revision']) is int
            and 0 < v['revision'] < 2**53-1 and oid(v['officialRequestId']))


def map_pin(v):
    return (exact(v, ('bundleId', 'placementRevision', 'placementOfficialRequestId')) and
            match(v['bundleId'], r'background\.layers\.[a-f0-9]{64}') and
            type(v['placementRevision']) is int and 0 < v['placementRevision'] < 2**53-1 and
            oid(v['placementOfficialRequestId']))


def short(v):
    return match(v, r'[a-z0-9-]{1,64}')


def acyclic(wires):
    degrees = {x: 0 for x in wires}
    for targets in wires.values():
        for t in targets:
            degrees[t] = degrees.get(t, 0) + 1
    queue = [x for x in degrees if degrees[x] == 0]
    for node in queue:
        for t in wires.get(node, ()):
            degrees[t] -= 1
            if degrees[t] == 0:
                queue.append(t)
    return len(queue) == len(degrees)


def valid_piece(p, regions, r):
    k = p.get('kind') if type(p) is dict else None
    if (type(k) is not str or k not in KINDS or
        not exact(p, ('id', 'kind', 'map', 'x', 'y', 'h', 'active', *KINDS[k])) or
        not short(p['id']) or type(p['map']) is not str or p['map'] not in regions or
        not num(p['x'], 0, 1000) or not num(p['y'], 0, 1000) or
        not num(p['h'], r['minHeight'], r['maxHeight']) or type(p['active']) is not bool):
        return False
    if k == 'bell':
        return (num(p['heading'], 0, 360) and type(p['spread']) is int and
                p['spread'] in (60, 120, 180, 240, 300, 360) and
                num(p['strength'], 0, 1000) and num(p['range'], .25, 100))
    if k == 'relay':
        return num(p['minInput'], 0, 10000) and num(p['gain'], 0, 8) and num(p['phase'], -180, 180)
    if k == 'blocker':
        return num(p['transmission'], 0, 1) and num(p['radius'], .05, 20) and num(p['bottom'], 0, p['h']) and match(p['propId'], r'[a-z0-9-]{0,64}')
    return k != 'goal' or num(p['required'], 0, 10000)


def valid(v, start=None, portals=None):
    try:
        return _valid(v, start, portals)
    except (TypeError, KeyError, ValueError, OverflowError):
        return False


def _valid(v, start, portals):
    if (not exact(v, ('type', 'mapStart', 'portals', 'puzzles', 'effects', *(('production',) if type(v) is dict and 'production' in v else ()))) or v['type'] != TYPE or ('production' in v and not valid_production(v['production'])) or
        not pin(v['mapStart']) or not pin(v['portals']) or type(v['puzzles']) is not list or
        not v['puzzles'] or type(v['effects']) is not list):
        return False
    if start is not None or portals is not None:
        if (not start or not portals or any(start[k] != v['mapStart'][k] or portals[k] != v['portals'][k]
                for k in ('revision', 'officialRequestId')) or portals['content']['startMap'] != v['mapStart']):
            return False
    puzzles, dependencies, effect_targets = {}, {}, set()
    for puzzle in v['puzzles']:
        if (not short(puzzle['id']) or puzzle['id'] in puzzles or type(puzzle['required']) is not bool):
            return False
        if puzzle['type'] == EXTERNAL:
            if not exact(puzzle, ('id','type','required','runtimeId')) or not short(puzzle['runtimeId']):
                return False
            puzzles[puzzle['id']] = {}
            dependencies[puzzle['id']] = set()
            continue
        if not exact(puzzle, ('id', 'type', 'required', 'placement')) or puzzle['type'] != PUZZLE:
            return False
        p = puzzle['placement']
        if (not exact(p, ('type', 'start', 'portals', 'maps', 'rules', 'pieces', 'links', 'modifiers', 'graphics')) or
            p['type'] != PUZZLE or p['start'] != v['mapStart'] or p['portals'] != v['portals'] or
            type(p['maps']) is not list or not p['maps'] or not all(map_pin(x) for x in p['maps']) or
            type(p['pieces']) is not list or type(p['links']) is not list or type(p['modifiers']) is not list or type(p['graphics']) is not list):
            return False
        regions = {x['bundleId'] for x in p['maps']}
        if len(regions) != len(p['maps']) or start and not regions.issubset({x['bundleId'] for x in start['content']['layers']}):
            return False
        r = p['rules']
        if (not exact(r, ('grid', 'loss', 'wavelength', 'minHeight', 'maxHeight')) or
            not num(r['grid'], .25, 5) or not num(r['loss'], 0, 1) or not num(r['wavelength'], .1, 100) or
            not num(r['minHeight'], 0, 6) or not num(r['maxHeight'], r['minHeight'], 20)):
            return False
        nodes, wires = {}, {}
        for n in p['pieces']:
            if not valid_piece(n, regions, r) or n['id'] in nodes:
                return False
            nodes[n['id']] = n
        if not any(n['kind'] == 'goal' and n['active'] for n in nodes.values()):
            return False
        if portals:
            for t in portals['content']['portals']:
                if t['from'] in regions and t['to'] in regions:
                    out, into = 'out:'+t['id'], 'in:'+t['id']
                    nodes[out], nodes[into] = {'kind': 'out', 'map': t['from']}, {'kind': 'in', 'map': t['to']}
                    wires[out] = (into,)
        for link in p['links']:
            if not exact(link, ('from', 'to')) or link['from'] == link['to'] or link['from'] in wires:
                return False
            a, b = nodes.get(link['from']), nodes.get(link['to'])
            if not portals:
                a = a or ({'kind':'in'} if match(link['from'], r'in:portal-[a-z0-9]{1,32}') else None)
                b = b or ({'kind':'out'} if match(link['to'], r'out:portal-[a-z0-9]{1,32}') else None)
            if not a or not b or a['kind'] not in FROM or b['kind'] not in TO or (a.get('map') and b.get('map') and a['map'] != b['map']):
                return False
            wires[link['from']] = (link['to'],)
        modified = set()
        for wire in p['modifiers']:
            if not exact(wire, ('from','to')) or wire['from'] in modified:
                return False
            a, b = nodes.get(wire['from']), nodes.get(wire['to'])
            if not a or not b or a['kind']!='blocker' or b['kind']!='bell' or a['map']!=b['map']:
                return False
            modified.add(wire['from'])
        illustrated = set()
        for row in p['graphics']:
            if (not exact(row, ('node','on','off')) or not short(row['node']) or row['node'] not in nodes or
                    row['node'] in illustrated or not (row['on'] or row['off'])):
                return False
            for slot in ('on','off'):
                value = row[slot]
                if value is not None and (not exact(value, ('propId','revision','sha256')) or not short(value['propId']) or
                    type(value['revision']) is not int or not 0 < value['revision'] < 2**53-1 or not match(value['sha256'],r'[a-f0-9]{64}')):
                    return False
            illustrated.add(row['node'])
        if not acyclic(wires):
            return False
        puzzles[puzzle['id']] = nodes
        dependencies[puzzle['id']] = set()
    if not any(p['required'] and p['type']==PUZZLE for p in v['puzzles']):
        return False
    for e in v['effects']:
        if (not exact(e, ('sources', 'mode', 'targetPuzzle', 'target', 'active')) or
            e['mode'] not in ('all', 'any') or type(e['active']) is not bool or
            type(e['sources']) is not list or not e['sources'] or not short(e['target']) or
            not puzzles.get(e['targetPuzzle'], {}).get(e['target']) or (e['targetPuzzle'],e['target']) in effect_targets):
            return False
        effect_targets.add((e['targetPuzzle'],e['target']))
        seen = set()
        for src in e['sources']:
            if (not exact(src, ('puzzle', 'goal')) or src['puzzle'] not in puzzles or
                src['puzzle'] == e['targetPuzzle'] or (src['puzzle'],src['goal']) in seen or
                (src['goal'] is not None and puzzles[src['puzzle']].get(src['goal'], {}).get('kind') != 'goal')):
                return False
            seen.add((src['puzzle'],src['goal']))
            dependencies[src['puzzle']].add(e['targetPuzzle'])
    return acyclic(dependencies) and graphics_match(v)
