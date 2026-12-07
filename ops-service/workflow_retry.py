"""Owner-local, exact-task reset and restart using the two live workflow ledgers."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from request_progress import WORKFLOW_DB, REQUEST_ID, TASK_LABEL, RETRY_HOLD, _identity

REQUEST_DB = Path.home() / 'Workspaces/OPS/data/official-requests/official-requests.sqlite'
EXHAUSTED = 'WORKFLOW_TASK_RETRIES_EXHAUSTED'
NAMED_PORTRAIT_TYPE = 'npc.portrait.add'
NAMED_PORTRAIT_KEY = 'npc_portrait_add'
NAMED_PORTRAIT_SCHEMA = 'ngs.npc-portrait-add'
DIRECT_PORTRAIT_INPUTS = {NAMED_PORTRAIT_SCHEMA+'.v3', NAMED_PORTRAIT_SCHEMA+'.v4'}
PORTRAIT_FIELDS = ('npcId','name','requirements')


class RetryConflict(Exception):
    pass


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _portrait_text(value, max_len, single_line=False):
    return (type(value) is str and 1 <= len(value) <= max_len and value == value.strip()
            and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]', value)
            and (not single_line or not re.search(r'[\r\n\t\u2028\u2029]', value)))


def _portrait_projection(db, oid):
    # The old accepted request is immutable. Only the Planner's execution
    # projection changes, after proving both ledgers describe this exact job.
    pair = db.execute("""SELECT r.state,r.reason,i.state,r.schema_version,r.payload,r.payload_sha256,
            i.schema_version,i.payload_json,i.payload_sha256
        FROM workflow_runs r JOIN intake.official_requests i
          ON i.official_request_id=r.official_request_id AND r.request_type=i.request_type
            AND r.project_id=i.project_id AND r.registered_at=i.registered_at
        WHERE r.official_request_id=? AND r.request_type=? AND r.project_id='binari'""",
        (oid,NAMED_PORTRAIT_TYPE)).fetchone()
    if pair is None or pair[6] not in DIRECT_PORTRAIT_INPUTS:
        return None
    state,reason,official_state,schema,payload,digest,accepted_schema,accepted,accepted_digest=pair
    try:
        p=json.loads(accepted)
        fields=set(PORTRAIT_FIELDS)|{'projectId','schemaVersion'}
        if accepted_schema.endswith('.v3'):
            fields.add('key')
        if (type(p) is not dict or set(p)!=fields or p['projectId']!='binari'
            or p['schemaVersion']!=accepted_schema or _canonical(p)!=accepted or _digest(accepted)!=accepted_digest
            or type(p['npcId']) is not str or not re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}',p['npcId'])
            or not _portrait_text(p['name'],100,True) or not _portrait_text(p['requirements'],3500)):
            raise ValueError
    except (ValueError,TypeError,UnicodeError) as exc:
        raise RetryConflict('WORKFLOW_RETRY_PORTRAIT_BINDING_CHANGED') from exc
    canonical_input={k:p[k] for k in PORTRAIT_FIELDS}
    canonical_payload=_canonical({**canonical_input,'projectId':'binari','schemaVersion':NAMED_PORTRAIT_SCHEMA})
    canonical_digest=_digest(canonical_payload)
    original=(accepted_schema,accepted,accepted_digest)
    projected=(NAMED_PORTRAIT_SCHEMA,canonical_payload,canonical_digest)
    if (schema,payload,digest) not in (original,projected):
        raise RetryConflict('WORKFLOW_RETRY_PORTRAIT_BINDING_CHANGED')
    if (state,reason,official_state)!=('failed',EXHAUSTED,'failed'):
        raise RetryConflict('WORKFLOW_RETRY_PARENT_CHANGED')

    expected_input={**canonical_input,**({'key':p['key']} if schema==accepted_schema and 'key' in p else {})}
    task_id='workflow.task.'+_digest(_canonical([oid,NAMED_PORTRAIT_KEY]))
    graph=db.execute("""SELECT task_id,task_key,task_type,worker_type,task_input,
            depends_on_task_id,depends_on_task_id_2,depends_on_task_id_3,depends_on_task_id_4,depends_on_task_id_5,map_part_json
        FROM workflow_tasks WHERE official_request_id=? LIMIT 2""",(oid,)).fetchall()
    if graph!=[(task_id,NAMED_PORTRAIT_KEY,NAMED_PORTRAIT_TYPE,'image',_canonical(expected_input),None,None,None,None,None,None)]:
        raise RetryConflict('WORKFLOW_RETRY_PORTRAIT_GRAPH_CHANGED')
    return canonical_payload,canonical_digest,_canonical(canonical_input)


def workflow_retry(value, planner=WORKFLOW_DB, requests=REQUEST_DB, clock=lambda: time.time_ns() // 1_000_000):
    if (type(value) is not dict or set(value) != {'action', 'requestId', 'taskKey', 'revision'}
        or value['action'] not in ('reset', 'restart')
        or not isinstance(value['requestId'], str) or not REQUEST_ID.fullmatch(value['requestId'])
        or not isinstance(value['taskKey'], str) or not TASK_LABEL.fullmatch(value['taskKey'])
        or type(value['revision']) is not int or not 0 <= value['revision'] < 2**53):
        raise ValueError('INVALID_RETRY_REQUEST')
    planner_id, request_db_id = _identity(planner), _identity(requests)
    # Both database files are owner-private, on the same device, and use a
    # rollback journal. ATTACH makes the restart change atomic across ledgers.
    if planner_id[0] != request_db_id[0] or planner_id == request_db_id:
        raise RetryConflict('WORKFLOW_RETRY_STORAGE_MISMATCH')
    oid, key = value['requestId'], value['taskKey']
    try:
        with closing(sqlite3.connect(planner.as_uri()+'?mode=rw', uri=True, timeout=2, isolation_level=None)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('ATTACH DATABASE ? AS intake', (requests.as_uri()+'?mode=rw',))
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA main.synchronous=FULL')
            db.execute('PRAGMA intake.synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            if (_identity(planner), _identity(requests)) != (planner_id, request_db_id):
                raise RetryConflict('WORKFLOW_RETRY_STORAGE_MISMATCH')
            run=db.execute('''SELECT r.state,r.reason,i.state FROM workflow_runs r
                JOIN intake.official_requests i ON i.official_request_id=r.official_request_id
                    AND i.payload_sha256=r.payload_sha256 AND i.project_id=r.project_id
                    AND i.request_type=r.request_type AND i.schema_version=r.schema_version
                WHERE r.official_request_id=?''', (oid,)).fetchone()
            portrait = _portrait_projection(db, oid) if key==NAMED_PORTRAIT_KEY else None
            if portrait is not None:
                run=('failed',EXHAUSTED,'failed')
            if run not in (('planned',None,'planned'), ('failed',EXHAUSTED,'failed')):
                raise RetryConflict('WORKFLOW_RETRY_PARENT_CHANGED')
            tasks=db.execute('''SELECT task_id,updated_at,retry_count,retry_limit,status,result_ref,save_started_at
                FROM workflow_tasks WHERE official_request_id=? AND task_key=? LIMIT 2''', (oid,key)).fetchall()
            if len(tasks)!=1:
                raise RetryConflict('WORKFLOW_RETRY_TASK_CHANGED')
            task_id,revision,count,limit,status,result,save=tasks[0]
            if status!='failed' or result is not None or save is not None or revision!=value['revision']:
                raise RetryConflict('WORKFLOW_RETRY_TASK_CHANGED')
            if value['action']=='reset':
                if revision>=RETRY_HOLD or not 1<=limit<=count:
                    raise RetryConflict('WORKFLOW_RETRY_NOT_EXHAUSTED')
                db.execute('UPDATE workflow_tasks SET retry_count=0,updated_at=? WHERE task_id=?',
                           (RETRY_HOLD+max(clock(),revision+1),task_id))
                state='held'
            else:
                if revision<RETRY_HOLD or count!=0:
                    raise RetryConflict('WORKFLOW_RETRY_NOT_HELD')
                now=max(clock(),revision-RETRY_HOLD+1)
                if portrait is not None:
                    body,digest,task_input=portrait
                    db.execute("UPDATE workflow_runs SET schema_version=?,payload=?,payload_sha256=? WHERE official_request_id=?",
                               (NAMED_PORTRAIT_SCHEMA,body,digest,oid))
                    db.execute("UPDATE workflow_tasks SET task_input=?,portrait_read_owner_pid=NULL WHERE task_id=?",
                               (task_input,task_id))
                # Pending does not increment retry_count at first claim. All
                # dependency checks, publication fences and claims remain normal.
                db.execute("UPDATE workflow_tasks SET status='pending',updated_at=? WHERE task_id=?",(now,task_id))
                if run[0]=='failed':
                    db.execute("UPDATE workflow_runs SET state='planned',reason=NULL,updated_at=? WHERE official_request_id=?",(now,oid))
                    db.execute("UPDATE intake.official_requests SET state='planned' WHERE official_request_id=?",(oid,))
                state='pending'
            db.execute('COMMIT')
            return {'ok':True,'taskKey':key,'state':state,'retryCount':0}
    except sqlite3.IntegrityError as exc:
        raise RetryConflict('WORKFLOW_RETRY_PARENT_CONFLICT') from exc
