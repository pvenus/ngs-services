"""Owner-local, exact-task reset and restart using the two live workflow ledgers."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time

from request_progress import WORKFLOW_DB, REQUEST_ID, TASK_LABEL, RETRY_HOLD, _identity

REQUEST_DB = Path.home() / 'Workspaces/OPS/data/official-requests/official-requests.sqlite'
EXHAUSTED = 'WORKFLOW_TASK_RETRIES_EXHAUSTED'


class RetryConflict(Exception):
    pass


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
