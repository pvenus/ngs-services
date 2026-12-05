"""Owner-only cancellation of one exact unpublished background-layer creation."""
from contextlib import closing
import hashlib
import json
import sqlite3
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from request_progress import WORKFLOW_DB, REQUEST_ID, _identity
from workflow_retry import REQUEST_DB, RetryConflict

CREATE='background.layer.workflow'
CHILD='background.layer.image'
REASON='WORKFLOW_CANCELLED_BY_OWNER'


def freeze(oid, planner=WORKFLOW_DB, requests=REQUEST_DB):
    if type(oid) is not str or not REQUEST_ID.fullmatch(oid):raise ValueError('BACKGROUND_LAYER_ID_INVALID')
    identities=(_identity(planner),_identity(requests))
    if identities[0][0]!=identities[1][0] or identities[0]==identities[1]:raise RetryConflict('BACKGROUND_LAYER_STORAGE_MISMATCH')
    with closing(sqlite3.connect(planner.as_uri()+'?mode=rw',uri=True,timeout=2,isolation_level=None)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('ATTACH DATABASE ? AS intake',(requests.as_uri()+'?mode=rw',))
        db.execute('PRAGMA main.synchronous=FULL')
        db.execute('PRAGMA intake.synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        if (_identity(planner),_identity(requests))!=identities:raise RetryConflict('BACKGROUND_LAYER_STORAGE_MISMATCH')
        rows=db.execute("""SELECT i.official_request_id,i.source_id,i.project_id,i.request_type,i.state,i.payload_json,
                r.state,r.reason,r.payload,r.payload_sha256,i.payload_sha256
              FROM intake.official_requests i LEFT JOIN workflow_runs r USING(official_request_id)
              WHERE i.official_request_id=? OR (i.source_id='local' AND i.project_id='binari'
               AND i.request_type=? AND json_extract(i.payload_json,'$.parentId')=?) LIMIT 9""",(oid,CHILD,oid)).fetchall()
        by_id={r[0]:r for r in rows}
        if len(rows)>8 or oid not in by_id:raise RetryConflict('BACKGROUND_LAYER_REQUEST_NOT_FOUND')
        parent=by_id[oid]
        if parent[1:4]!=('local','binari',CREATE) or parent[4] not in ('planned','failed','cancelled') or parent[6] not in ('planned','failed','not_claimable'):
            raise RetryConflict('BACKGROUND_LAYER_REQUEST_NOT_CANCELLABLE')
        if parent[7]=='RS_COMPLETED':raise RetryConflict('BACKGROUND_LAYER_ALREADY_PUBLISHED')
        task_summary=db.execute("SELECT count(*),sum(status='completed') FROM workflow_tasks WHERE official_request_id=?",(oid,)).fetchone()
        if parent[4]!='cancelled' and ((task_summary[0] and task_summary[1]==task_summary[0]) or
            (not task_summary[0] and len(rows)==len(json.loads(parent[5])['layers'])+2 and
             all(r[4]=='completed' for r in rows if r[0]!=oid))):
            raise RetryConflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
        bundle='background.layers.'+hashlib.sha256(json.dumps([CREATE,oid],separators=(',',':')).encode()).hexdigest()
        live=[]
        for rid,source,project,kind,official,payload,state,reason,stored,checksum,registered_checksum in rows:
            if hashlib.sha256(payload.encode()).hexdigest()!=registered_checksum or (state is not None and (stored!=payload or checksum!=registered_checksum)):
                raise RetryConflict('BACKGROUND_LAYER_LEDGER_MISMATCH')
            if rid!=oid:
                child=json.loads(payload)
                if kind!=CHILD or child.get('bundleId')!=bundle or child.get('parentId')!=oid:
                    raise RetryConflict('BACKGROUND_LAYER_LEDGER_MISMATCH')
            if official=='completed':
                if rid==oid or state!='planned' or reason!='RS_COMPLETED':raise RetryConflict('BACKGROUND_LAYER_ALREADY_PUBLISHED')
                continue
            if official not in ('registered','planned','failed','cancelled'):raise RetryConflict('BACKGROUND_LAYER_LEDGER_MISMATCH')
            if db.execute("""SELECT 1 FROM workflow_tasks WHERE official_request_id=? AND
                            (status='running' OR save_started_at IS NOT NULL) LIMIT 1""",(rid,)).fetchone():
                raise RetryConflict('BACKGROUND_LAYER_WORKER_ACTIVE')
            live.append(rid)
        now=time.time_ns()//1_000_000
        for rid in live:
            db.execute("UPDATE workflow_runs SET state='not_claimable',reason=?,updated_at=? WHERE official_request_id=? AND (reason IS NULL OR reason<>?)",
                      (REASON,now,rid,REASON))
            db.execute("UPDATE intake.official_requests SET state='cancelled' WHERE official_request_id=? AND state<>'cancelled'",(rid,))
        db.execute('COMMIT')
        return {'officialRequestId':oid,'bundleId':bundle,'status':'cancelled'}


def cleanup(oid):
    proof=freeze(oid)
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    try:
        opener=build_opener(NoRedirect(),ProxyHandler({}))
        request=Request('http://127.0.0.1:8030/v1/background-layers/ownership/workflow/archive',
                        data=json.dumps({'officialRequestId':oid}).encode(),headers={'Content-Type':'application/json'})
        with opener.open(request,timeout=12) as response:
            archived=json.loads(response.read(4097))
            if archived=={'ok':True,'parentId':oid,'bundleId':proof['bundleId'],'archived':True}:
                return {**proof,'archived':True}
    except (OSError,ValueError):pass
    return {**proof,'archived':False}
