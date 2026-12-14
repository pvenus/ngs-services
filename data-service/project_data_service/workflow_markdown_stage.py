"""Private digest-bound staging shared by Markdown revisions."""
from contextlib import closing
import json
import os
import sqlite3
import stat
from .filex_read import canonical,digest

def require(condition,code):
    if not condition:raise ValueError(code)

def markdown_stage(path, upstream, artifact=None, ref=None):
    require(path is not None,'MARKDOWN_WORKFLOW_STAGE_UNAVAILABLE')
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and st.st_nlink==1 and
                stat.S_IMODE(st.st_mode)==0o600,'MARKDOWN_WORKFLOW_STAGE_UNAVAILABLE')
    finally:
        os.close(fd)
    with closing(sqlite3.connect(path)) as store,store:
        store.execute('CREATE TABLE IF NOT EXISTS staged (task TEXT PRIMARY KEY, result TEXT NOT NULL, artifact BLOB NOT NULL)')
        if artifact is not None:
            raw=canonical(artifact)
            ref='markdown.transient.'+digest(artifact)
            store.execute('INSERT OR IGNORE INTO staged VALUES (?,?,?)',(upstream,ref,raw))
            require(store.execute('SELECT result,artifact FROM staged WHERE task=?',(upstream,)).fetchone()==(ref,raw),
                    'MARKDOWN_WORKFLOW_STAGE_CONFLICT')
            return ref
        row=store.execute('SELECT artifact FROM staged WHERE task=? AND result=?',(upstream,ref)).fetchone()
        require(row is not None,'MARKDOWN_WORKFLOW_STAGE_MISSING')
        value=json.loads(row[0])
        require(ref=='markdown.transient.'+digest(value),'MARKDOWN_WORKFLOW_STAGE_INVALID')
        return value
