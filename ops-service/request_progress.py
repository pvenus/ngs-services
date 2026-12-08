"""Exact owner-local, read-only projection of the dedicated workflow planner."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

WORKFLOW_DB = Path.home() / 'Workspaces/Workers/data/workflow-planner/workflow.sqlite'
# Retry eligibility for failed tasks is constrained by updated_at <= now - cooldown.
# A hold stamp leaves older workers unable to claim a zero-count row. The
# original display time and a stale-form revision are projected separately.
RETRY_HOLD = 8_000_000_000_000_000
REQUEST_ID = re.compile(r'request\.official\.[a-f0-9]{64}')
TASK_LABEL = re.compile(r'[a-z0-9][a-z0-9._-]{0,99}')
RUN_STATES = {'awaiting_rs', 'planned', 'failed', 'not_claimable'}
TASK_STATES = {'pending', 'running', 'saving', 'completed', 'failed'}
WORKERS = {'file', 'document', 'image', 'animation', 'postprocess', 'audio', 'upscale'}
# Upper bound implied by one accepted canonical payload, not a selection cap.
# A valid motion record always carries the exact keys, at least one byte of
# preset ID, the shortest pose ("idle"), and all 64 hash digits. Each adds 16
# tasks (animation + frames, eight directions). Full plans add at most 44
# setup tasks; older workflows fit inside the same projection.
CANONICAL_PAYLOAD_BYTES = 64 * 1024
MIN_MOTION_RECORD_BYTES = len(json.dumps(
    {'presetId':'a','posePreset':'idle','assetSetSha256':'a'*64},
    separators=(',',':')).encode('utf-8'))
MAX_TASKS = 44 + 16 * (CANONICAL_PAYLOAD_BYTES // MIN_MOTION_RECORD_BYTES)


class ProgressUnavailable(Exception):
    pass


def _image_conflict_prompt(raw, stamp):
    if type(raw) is not str or not 0 < len(raw) <= 96_000:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    if (type(value) is not dict or set(value) != {'stamp','plate','prompt','transparent','referenceCount'}
        or type(value['stamp']) is not int or value['stamp'] != stamp
        or type(value['plate']) is not str or not re.fullmatch(r'[a-z][a-z-]{0,31}',value['plate'])
        or type(value['transparent']) is not bool or type(value['referenceCount']) is not int
        or not 0 <= value['referenceCount'] <= 8):
        return None
    prompt = value['prompt']
    if prompt is not None and (type(prompt) is not str or not 0 < len(prompt) <= 48_000
                               or any(0xD800 <= ord(c) <= 0xDFFF for c in prompt)):
        return None
    return {k:value[k] for k in ('plate','prompt','transparent','referenceCount')}


def query_id(query):
    # One exact parameter; rejects absent, duplicated, encoded or extra tokens.
    prefix = 'requestId='
    if not query.startswith(prefix) or not REQUEST_ID.fullmatch(query[len(prefix):]):
        raise ValueError('INVALID_REQUEST_ID')
    return query[len(prefix):]


def _identity(path):
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ProgressUnavailable()
    parent = path.parent.lstat()
    entry = path.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) != 0o700
        or not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
        or parent.st_uid != os.getuid() or entry.st_uid != os.getuid() or entry.st_nlink != 1):
        raise ProgressUnavailable()
    for suffix in ('-wal', '-shm'):
        if os.path.lexists(str(path) + suffix):
            raise ProgressUnavailable()
    # Refuse WAL-format databases before opening SQLite; opening such a database
    # in read-only mode can still create a WAL/SHM sidecar in a writable folder.
    with path.open('rb') as db:
        header = db.read(20)
    if not header.startswith(b'SQLite format 3\0') or header[18:20] != b'\x01\x01':
        raise ProgressUnavailable()
    return entry.st_dev, entry.st_ino


LAYER_PARENT_TYPES = {'background.layer.workflow', 'background.layer.update'}
LAYER_ROLES = {'far', 'middle', 'near', 'occluder'}


def _layer_plan(db, request_id, run_fields, task_fields):
    if not {'request_type', 'payload'} <= run_fields:
        return None
    kind, raw = db.execute('SELECT request_type,payload FROM workflow_runs WHERE official_request_id=?', (request_id,)).fetchone()
    if kind not in LAYER_PARENT_TYPES:
        return None
    if type(raw) is not str or len(raw.encode('utf-8')) > CANONICAL_PAYLOAD_BYTES:
        raise ProgressUnavailable()
    value = json.loads(raw)
    specs = value.get('layers') if type(value) is dict else None
    if (type(specs) is not list or not 2 <= len(specs) <= 6 or
            any(type(spec) is not dict or spec.get('role') not in LAYER_ROLES or
                not TASK_LABEL.fullmatch(spec.get('id', '')) for spec in specs)):
        raise ProgressUnavailable()
    result = []
    def digest(fields):
        return sha256(json.dumps(fields, separators=(',', ':')).encode('utf-8')).hexdigest()
    for index, spec in enumerate([{'role':'original','id':'original'}, *specs]):
        key = 'background.layer.' + digest(['background.layer.workflow', request_id, index])
        oid = 'request.official.' + digest(['request.official.v1','local','binari',key])
        prev = result[-1]['role'] if result else None
        child = db.execute('SELECT request_type,payload,state FROM workflow_runs WHERE official_request_id=?', (oid,)).fetchone()
        item={'index':index,'role':spec['role'],'layerId':spec['id'],'dependsOn':prev,'requestId':None,'status':'not_registered'}
        if child is not None:
            child_kind, raw_child, child_state = child
            actual = json.loads(raw_child)
            if (child_kind!='background.layer.image' or child_state not in RUN_STATES or
                    actual.get('parentId')!=request_id or actual.get('index')!=index or
                    actual.get('role')!=spec['role'] or actual.get('id')!=spec['id']):
                raise ProgressUnavailable()
            item.update(requestId=oid,status='registered')
            save = 'save_started_at' if 'save_started_at' in task_fields else 'NULL'
            retry = 'retry_count' if 'retry_count' in task_fields else 'NULL'
            limit = 'retry_limit' if 'retry_limit' in task_fields else 'NULL'
            rows=db.execute(f'SELECT status,{save},{retry},{limit} FROM workflow_tasks WHERE official_request_id=? AND task_key=? LIMIT 2',
                            (oid,'background_layer_render')).fetchall()
            if len(rows)!=1 or rows[0][0] not in TASK_STATES:
                raise ProgressUnavailable()
            status, saving, count, retry_limit = rows[0]
            item.update(status='saving' if status=='running' and saving is not None else status, retryCount=count, retryLimit=retry_limit)
        result.append(item)
    return result


def read_progress(request_id, path=WORKFLOW_DB):
    if not REQUEST_ID.fullmatch(request_id):
        raise ValueError('INVALID_REQUEST_ID')
    try:
        identity = _identity(path)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=1, isolation_level=None)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            run = db.execute('SELECT state FROM workflow_runs WHERE official_request_id=?', (request_id,)).fetchone()
            if run is None:
                payload = {'workflowState': None, 'tasks': []}
            else:
                if run[0] not in RUN_STATES:
                    raise ProgressUnavailable()
                fields = {r[1] for r in db.execute('PRAGMA table_info(workflow_tasks)')}
                # Select only fixed expressions; old Planner schemas remain readable.
                retry = 't.retry_count' if 'retry_count' in fields else 'NULL'
                limit = 't.retry_limit' if 'retry_limit' in fields else '3' if 'retry_count' in fields else 'NULL'
                saving = "CASE WHEN t.status='running' AND t.save_started_at IS NOT NULL THEN 'saving' ELSE t.status END" if 'save_started_at' in fields else 't.status'
                blocked = 't.blocked_at' if 'blocked_at' in fields else 'NULL'
                blocked_detail = 't.blocked_detail' if 'blocked_detail' in fields else 'NULL'
                blocked_prompt = ("CASE WHEN t.task_type='background.layer.image' AND t.status='failed' "
                                  "AND length(t.blocked_image_prompt)<=96000 THEN t.blocked_image_prompt END"
                                  if 'blocked_image_prompt' in fields else 'NULL')
                layer_input = "CASE WHEN t.task_type='background.layer.image' AND length(t.task_input)<=800 THEN t.task_input ELSE NULL END" if 'task_input' in fields else 'NULL'
                extra = ','.join(f't.depends_on_task_id_{n}' if f'depends_on_task_id_{n}' in fields else 'NULL'
                                 for n in range(2,6))
                rows = db.execute(f'''
                    SELECT t.task_id,t.task_key,t.task_type,t.worker_type,{saving},t.updated_at,
                           {retry},{limit},{blocked},{blocked_detail},{blocked_prompt},{layer_input},t.depends_on_task_id,{extra}
                    FROM workflow_tasks AS t
                    WHERE t.official_request_id=?
                    ORDER BY t.rowid
                    LIMIT ?
                ''', (request_id, MAX_TASKS + 1)).fetchall()
                if len(rows) > MAX_TASKS:
                    raise ProgressUnavailable()
                tasks = []
                labels = {row[0]: row[1] for row in rows}
                independent_details = any(isinstance(row[11],str) and '"near-background"' in row[11] for row in rows)
                for task_id, key, task_type, worker, status, updated_at, count, retry_limit, blocked_at, blocked_detail, blocked_prompt, stage_input, *parents in rows:
                    ids = [p for p in parents if p is not None]
                    if (any(not isinstance(v, str) or not TASK_LABEL.fullmatch(v) for v in (key, task_type))
                        or [*ids, *([None]*(5-len(ids)))] != parents
                        or len(set(ids)) != len(ids) or task_id in ids
                        or any(not isinstance(labels.get(parent), str) or
                               not TASK_LABEL.fullmatch(labels[parent]) for parent in ids)
                        or worker not in WORKERS or status not in TASK_STATES or type(updated_at) is not int
                        or not 0 <= updated_at <= 2**53-1
                        or any(v is not None and (type(v) is not int or not 0 <= v <= 2**53-1) for v in (count,retry_limit))):
                        raise ProgressUnavailable()
                    tasks.append({'key':key, 'type':task_type, 'workerType':worker,
                                  'status':status, 'dependsOn':labels[ids[0]] if ids else None,
                                  'updatedAt':updated_at,'retryCount':count, 'retryLimit':retry_limit})
                    if type(stage_input) is str and re.fullmatch(r'background_layer_render_[0-9]+',key):
                        try: stage=json.loads(stage_input)
                        except ValueError: stage=None
                        if (type(stage) is dict and (set(stage)=={'id','role','index'} or
                            (set(stage)=={'id','role','index','direction'} and stage['id']=='near-background') or
                            set(stage)=={'id','role','index','batch'} and stage['batch'] is True and stage['id'] in ('far','middle','near','middle-path','middle-background','middle-props')) and
                            type(stage['index']) is int and key==f"background_layer_render_{stage['index']}" and
                            stage['id'] in ('original','far','middle','near','sky','distant-scenery','near-backdrop',
                                            'middle-background','middle-path','middle-props','near-background','near-path','near-props','whole-ground','whole-props','prop-sheet')):
                            tasks[-1]['backgroundLayerStage']=('detail-' if stage.get('batch') is True or independent_details else '')+stage['id']
                    if task_type=='background.layer.image' and type(blocked_detail) is str:
                        phase_stamp, _, phase = blocked_detail.partition(':')
                        if phase_stamp==str(updated_at):
                            if status=='completed' and phase in ('no_architecture','no_nature','no_props'):
                                tasks[-1]['resultDetail']=phase
                            if status=='running' and phase in ('separation_preflight','separation_render'):
                                tasks[-1]['executionPhase']=phase
                    if status=='failed' and count==0 and updated_at>=RETRY_HOLD:
                        tasks[-1].update(retryHeld=True,retryRevision=updated_at,updatedAt=updated_at-RETRY_HOLD)
                    if (status=='failed' and worker in {'document','image'} and
                        type(blocked_at) is int and blocked_at==updated_at and not tasks[-1].get('retryHeld')):
                        tasks[-1]['displayStatus']='blocked'
                        reason='unspecified'
                        if type(blocked_detail) is str:
                            stamp, sep, code=blocked_detail.partition(':')
                            if sep and stamp==str(blocked_at) and code in {
                                'source_conflict','tool_unavailable','tool_denied','output_unverified','policy_blocked','unspecified'}:
                                reason=code
                        tasks[-1]['blockedReason']=reason
                        if reason == 'source_conflict' and worker == 'image' and task_type == 'background.layer.image':
                            detail = _image_conflict_prompt(blocked_prompt, blocked_at)
                            if detail is not None:
                                tasks[-1]['blockedPrompt'] = detail
                    if len(ids)>1:
                        tasks[-1]['dependencies']=[labels[parent] for parent in ids]
                payload = {'workflowState':run[0], 'tasks':tasks}
                run_fields = {r[1] for r in db.execute('PRAGMA table_info(workflow_runs)')}
                layer_plan = None if tasks else _layer_plan(db, request_id, run_fields, fields)
                if layer_plan is not None:
                    payload['layerPlan'] = layer_plan
            if _identity(path) != identity:
                raise ProgressUnavailable()
            return payload
    except (OSError, RuntimeError, ValueError, TypeError, sqlite3.Error) as exc:
        raise ProgressUnavailable() from exc


MAX_ALARMS = 200


def read_alarms(path=WORKFLOW_DB):
    """Project only exhausted failures. Older ledgers may lack retry_count."""
    try:
        identity = _identity(path)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=1, isolation_level=None)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            names={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name IN ('workflow_tasks','workflow_runs')")}
            fields={r[1] for r in db.execute('PRAGMA table_info(workflow_tasks)')}
            if names!={'workflow_tasks','workflow_runs'} or not {
                'task_id','official_request_id','task_key','task_type','worker_type','status','updated_at'
            } <= fields:
                raise ProgressUnavailable()
            # Keep missing-column migration compatibility distinct from a broken
            # ledger or any other read error. Validate the parent lookup even then.
            db.execute('SELECT official_request_id FROM workflow_runs LIMIT 0')
            result=[]
            if 'retry_count' in fields:
                retry_limit = 't.retry_limit' if 'retry_limit' in fields else '3'
                rows=db.execute(f'''
                    SELECT t.official_request_id,t.task_key,t.task_type,t.worker_type,t.retry_count,t.updated_at,
                           EXISTS(SELECT 1 FROM workflow_runs r WHERE r.official_request_id=t.official_request_id)
                    FROM workflow_tasks t
                    WHERE t.status='failed' AND t.retry_count >= {retry_limit}
                    ORDER BY t.updated_at DESC,t.rowid DESC
                    LIMIT ?
                ''',(MAX_ALARMS+1,)).fetchall()
                for request_id,key,kind,worker,retry_count,updated_at,has_request in rows:
                    if (not isinstance(request_id,str) or not REQUEST_ID.fullmatch(request_id)
                        or any(not isinstance(v,str) or not TASK_LABEL.fullmatch(v) for v in (key,kind))
                        or worker not in WORKERS or type(retry_count) is not int or not 3<=retry_count<=2**53-1
                        or type(updated_at) is not int or not 0<=updated_at<=2**53-1):
                        raise ProgressUnavailable()
                    result.append({'officialRequestId':request_id,'key':key,'type':kind,'workerType':worker,
                                   'retryCount':retry_count,'updatedAt':updated_at,'hasRequest':bool(has_request)})
            if _identity(path)!=identity:
                raise ProgressUnavailable()
            return {'alarms':result[:MAX_ALARMS],'hasMore':len(result)>MAX_ALARMS}
    except (OSError,RuntimeError,sqlite3.Error) as exc:
        raise ProgressUnavailable() from exc
