"""Pinned archival deletion for published historical assembly-prop assets."""
from types import SimpleNamespace
import json

from background_layer_store import exact,match,sha,oid,load,dump

BASE='assembly-props'
CATALOG=f'{BASE}/meta/content.json'
SCHEMA='ngs.assembly-prop-folder-catalog.v1'
ROOT='canonical-files/binari/cinematics/assembly-props'

def need(ok):
    if not ok:raise ValueError('ASSEMBLY_PROP_STORAGE_INVALID')

def valid_id(v):return match(v,r'prop\.assembly\.[0-9a-f]{64}')

def head(asset):return f'{BASE}/{asset}/source.json'
def marker(asset):return f'{BASE}/.deleted/{asset}.json'

def load_catalog(store):
    v=load(store,CATALOG) or {'schemaVersion':SCHEMA,'itemIds':[],'entries':{}}
    need(exact(v,('schemaVersion','itemIds','entries')) and v['schemaVersion']==SCHEMA and type(v['itemIds'])is list and type(v['entries'])is dict and len(v['itemIds'])<=512 and len(set(v['itemIds']))==len(v['itemIds']) and set(v['itemIds'])==set(v['entries']))
    return v

def read_head(store,item):
    catalog=load_catalog(store)
    entry=catalog['entries'].get(item)
    if entry is None:raise FileNotFoundError('ASSEMBLY_PROP_HEAD_MISSING')
    raw=store._read(store.layout_path(head(item)),64*1024)
    need(entry['sha256']==sha(raw))
    row=json.loads(raw)
    need(row['id']==item and row['revision']==entry['revision'] and row['officialRequestId']==entry['officialRequestId'])
    return row

def remove_assembly_prop_folder(store,command):
    from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);item=target['path'];expected=command['expected'];op=command['operationId']
        need(target['root']==ROOT and target['kind']=='directory' and valid_id(item) and match(op,r'workflow\.task\.[a-f0-9]{64}')
             and exact(expected,('revision','officialRequestId')) and oid(expected['officialRequestId']))
    except (ValueError,KeyError,TypeError) as exc:raise PinnedDeleteRejected('assembly prop delete binding') from exc
    with store.lock():
        try:
            frozen=load(store,marker(item),4096);need(frozen is None or frozen==command)
            cat=load_catalog(store);entry=cat['entries'].get(item)
            if entry is not None:need(all(read_head(store,item).get(k)==v for k,v in expected.items()))
            else:need(frozen is not None)
        except (KeyError,ValueError,FileNotFoundError,TypeError) as exc:raise PinnedDeleteRejected('stale assembly prop before move') from exc
        if frozen is None:dump(store,marker(item),command)
        if entry is not None:
            entries={k:v for k,v in cat['entries'].items() if k!=item}
            dump(store,CATALOG,{**cat,'entries':entries,'itemIds':sorted(entries)})
        return SingleTargetDelete(SimpleNamespace(root=store.layout_path(BASE)),ROOT).remove_locked({'operationId':op,'target':target})
