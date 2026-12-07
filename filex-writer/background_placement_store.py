"""Durable QHD background layout receipts; generated images remain untouched."""
import time
from background_layer_store import (
    BASE, CATALOG, CATALOG_SCHEMA, assert_bundle_live, bundle, digest, dump,
    exact, load, oid, read_asset, sha, wire,
)
from server import Conflict

ROUTE = '/v1/workflow/background-placements'
SCHEMA = 'ngs.background-layer-placement.v1'
IDS = frozenset(('sky', 'distant-scenery', 'whole-ground', 'scene-props',
                 'left-foreground-props', 'right-foreground-props'))
MAX_REV = 2**53 - 1


def need(ok):
    if not ok:
        raise ValueError('BACKGROUND_PLACEMENT_INVALID')


def coord(v, low=-16384, high=16384):
    return type(v) is int and low <= v <= high


def pin(value):
    return exact(value, ('revision', 'officialRequestId')) and coord(value['revision'], 1, MAX_REV) and oid(value['officialRequestId'])


def valid_content(content, bid):
    need(exact(content, ('assets', 'canvas')) and exact(content['canvas'], ('width', 'height')) and
         all(type(n) is int for n in content['canvas'].values()) and content['canvas'] == {'width': 2560, 'height': 1440})
    assets = content['assets']
    need(type(assets) is list and len(assets) == len(IDS))
    seen = set()
    for asset in assets:
        need(exact(asset, ('id', 'sourceBundleId', 'sha256', 'x', 'y', 'scale', 'visible')))
        key = asset['id']
        need(type(key) is str and key in IDS and key not in seen and bundle(asset['sourceBundleId']) and
             asset['sourceBundleId'] == bid and
             digest(asset['sha256']) and coord(asset['x']) and coord(asset['y']) and
             coord(asset['scale'], 1, 400) and type(asset['visible']) is bool)
        seen.add(key)
    return content


def receipt_path(bid, revision=None):
    return f'{BASE}/{bid}/' + ('placement.json' if revision is None else f'placements/{revision}.json')


def published(store, bid):
    assert_bundle_live(store, bid)
    catalog = load(store, CATALOG)
    row = load(store, f'{BASE}/{bid}/source.json')
    entry = (catalog or {}).get('entries', {}).get(bid)
    if not row or not entry:
        raise FileNotFoundError('BACKGROUND_PLACEMENT_SOURCE_NOT_FOUND')
    need(catalog.get('schemaVersion') == CATALOG_SCHEMA and bid in catalog.get('itemIds', ()) and row.get('id') == bid and
         entry == {'revision': row.get('revision'), 'officialRequestId': row.get('officialRequestId'), 'sha256': sha(wire(row))} and
         pin({k: entry[k] for k in ('revision', 'officialRequestId')}))
    return row, {'bundleId': bid, **entry}


def verify_assets(store, row, assets):
    need(row.get('depthGroup') == 'detail-prop-sheet')
    available = {a['id']: a for a in [*row['assets'], *row.get('placementAssets', ())]}
    for asset in assets:
        member = available.get(asset['id'])
        need(member is not None and member['sha256'] == asset['sha256'])
        try:
            raw = read_asset(store, row['id'], member['sha256'])
        except FileNotFoundError:
            raise Conflict('BACKGROUND_PLACEMENT_ASSET_MISSING') from None
        need(len(raw) == member['bytes'])


def call(store, op, packet):
    fields = ('bundleId', 'revision') if op == 'revision' else ('bundleId', 'expected', 'officialRequestId', 'content')
    need(op in ('revision', 'metadata-update') and exact(packet, fields) and bundle(packet['bundleId']))
    bid = packet['bundleId']
    with store.lock():
        head = load(store, receipt_path(bid))
        if op == 'revision':
            rev = packet['revision']
            need(coord(rev, 1, MAX_REV))
            current = load(store, receipt_path(bid, rev)) if head and head['revision'] >= rev else None
            if current is None:
                raise FileNotFoundError('BACKGROUND_PLACEMENT_REVISION_NOT_FOUND')
            return current
        expected, official = packet['expected'], packet['officialRequestId']
        need(pin(expected) and expected['revision'] < MAX_REV and oid(official) and official != expected['officialRequestId'])
        content = valid_content(packet['content'], bid)
        row, source = published(store, bid)
        rev = expected['revision'] + 1
        current_pin = head or source
        next_path = receipt_path(bid, rev)
        prior_candidate = load(store, next_path)
        if head and head['source'] != source:
            raise Conflict('BACKGROUND_PLACEMENT_SOURCE_CHANGED')
        replay = prior_candidate is not None and all(prior_candidate.get(k) == v for k, v in
                   {'officialRequestId': official, 'content': content, 'source': source, 'revision': rev}.items())
        if replay and head and head['revision'] >= rev:
            return prior_candidate
        if any(current_pin[k] != expected[k] for k in ('revision', 'officialRequestId')) or prior_candidate and not replay:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        verify_assets(store, row, content['assets'])
        state = prior_candidate or {'schemaVersion': SCHEMA, 'projectId': 'binari', 'bundleId': bid,
                                    'revision': rev, 'officialRequestId': official, 'updatedAt': time.time_ns() // 1_000_000,
                                    'source': source, 'content': content}
        if not prior_candidate:
            dump(store, next_path, state)
        dump(store, receipt_path(bid), state)
        return state
