"""Current start-map composition in one CAS-controlled metadata file."""
import re
import time

from background_layer_store import (
    PLACEMENT_IDS, _placement_published, _placement_valid_content,
    bundle, digest, dump, exact, load, oid, placement_receipt_path, read_asset, sha,
)
from server import Conflict

ROUTE = '/v1/workflow/map-start'
META = 'map-start/placement.json'
ASSETS = 'map-start/images'
SCHEMA = 'ngs.map-start-placement'
LIMIT = 512 * 1024

def valid_start_content(v):
    if not exact(v, ('layers', 'start')) or type(v['layers']) is not list or len(v['layers']) > 24:
        return False
    ids=set()
    for pin in v['layers']:
        if not (exact(pin, ('bundleId', 'placementRevision', 'placementOfficialRequestId')) and
                bundle(pin['bundleId']) and pin['bundleId'] not in ids and
                type(pin['placementRevision']) is int and 0 < pin['placementRevision'] < 2**53-1 and
                oid(pin['placementOfficialRequestId'])):
            return False
        ids.add(pin['bundleId'])
    start = v['start']
    return (start is None if not ids else exact(start,('bundleId','x','y')) and bundle(start['bundleId']) and
            start['bundleId'] in ids and all(type(start[k]) is int and 0 <= start[k] <= 1000 for k in ('x','y')))

def valid_expected(pin):
    return exact(pin, ('revision','officialRequestId')) and type(pin['revision']) is int and (
        pin['revision'] == 0 and pin['officialRequestId'] is None or
        0 < pin['revision'] < 2**53-1 and oid(pin['officialRequestId']))

def need(ok):
    if not ok:
        raise ValueError('MAP_START_INVALID')

def capture(store, pin):
    bid=pin['bundleId']
    head=load(store, placement_receipt_path(bid))
    if not head or head.get('revision')!=pin['placementRevision'] or head.get('officialRequestId')!=pin['placementOfficialRequestId']:
        raise Conflict('MAP_START_PLACEMENT_STALE')
    row, source=_placement_published(store,bid)
    if row.get('depthGroup')!='detail-prop-sheet' or head.get('source')!=source:
        raise Conflict('MAP_START_PLACEMENT_STALE')
    placed=_placement_valid_content(head['content'],bid)['assets']
    known={a['id']:a for a in row['assets']+row.get('placementAssets',[])}
    files=[]
    for a in placed:
        f=known.get(a['id'])
        need(f and a['sha256']==f['sha256'])
        raw=read_asset(store,bid,f['sha256'])
        width=int.from_bytes(raw[16:20],'big');height=int.from_bytes(raw[20:24],'big')
        need(raw[:8]==b'\x89PNG\r\n\x1a\n' and width==f['width'] and height==f['height'] and len(raw)==f['bytes'])
        dst=store.layout_path(f"{ASSETS}/{f['sha256']}.png")
        try:
            old=store._read(dst,f['bytes'])
        except FileNotFoundError:
            store.write(dst,raw)
        else:
            need(sha(old)==f['sha256'])
        files.append({k:f[k] for k in ('id','sha256','width','height','bytes')})
    return {'binding':pin,'placement':head,'set':{**{k:row[k] for k in ('id','revision','officialRequestId','depthGroup')},
           'assets':files,'placementAssets':[]},'title':row['title']}

def call(store, op, packet):
    need(type(packet) is dict)
    with store.lock():
        head=load(store,META,LIMIT)
        if op=='revision':
            need(exact(packet,('revision',)) and type(packet['revision']) is int and packet['revision']>0)
            if head is None or head['revision']!=packet['revision']:
                raise FileNotFoundError('MAP_START_REVISION_NOT_FOUND')
            return head
        need(op=='metadata-update' and exact(packet,('expected','officialRequestId','content')) and
             valid_expected(packet['expected']) and oid(packet['officialRequestId']) and valid_start_content(packet['content']))
        expected=packet['expected']
        content=packet['content']
        official=packet['officialRequestId']
        revision=expected['revision']+1
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if expected!=current:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        available=(head or {}).get('snapshots',{})
        snapshots={}
        for pin in content['layers']:
            bid=pin['bundleId']
            existing=available.get(bid)
            snapshots[bid]=existing if existing and existing['binding']==pin else capture(store,pin)
        state={'schemaVersion':SCHEMA,'projectId':'binari','revision':revision,'officialRequestId':official,
               'content':content,'snapshots':snapshots}
        dump(store,META,state)
        return state
