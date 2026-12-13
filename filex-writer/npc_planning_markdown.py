"""Role-scoped and standalone NPC Markdown, projected for old JSON readers."""
import hashlib
import re

from server import Conflict
from npc_store import encoded

FORMAT='markdown.v1'
PLANNING=re.compile(r'([A-Za-z0-9][A-Za-z0-9._-]{0,127})/planning/([A-Za-z0-9][A-Za-z0-9._-]{0,127})\.json')
SHA=re.compile(r'[a-f0-9]{64}')

def sha(data):return hashlib.sha256(data).hexdigest()
def markdown_path(path):return path.removesuffix('.json')+'/content.md'
def check_content(v):
    if (type(v)is not str or not 0<len(v)<=16000 or not v.strip() or '\0' in v or
        len(v.encode('utf-8'))>64000):
        raise ValueError('npc planning markdown content')
    return v.encode('utf-8')

def planning_write_bytes(path,row,*,raw=None):
    if raw is None:raw=check_content(row['content'])
    pointer={**{k:v for k,v in row.items()if k!='content'},
             'contentFormat':FORMAT,'contentSha256':sha(raw)}
    return {markdown_path(path):raw,path:encoded(pointer)}

def planning_projection(path,body,read):
    """Hydrate a stored Markdown pointer; role semantics belong to its consumer."""
    if not PLANNING.fullmatch(path):return body
    marked='contentFormat'in body or 'contentSha256'in body
    if not marked:return body
    if ('content'in body or body.get('contentFormat')!=FORMAT or type(body.get('contentSha256'))is not str or
        not SHA.fullmatch(body['contentSha256'])):
        raise Conflict('npc planning markdown index')
    raw=read(markdown_path(path))
    if type(raw)is not bytes or not 0<len(raw)<=64000 or sha(raw)!=body['contentSha256']:
        raise Conflict('npc planning markdown proof')
    content=raw.decode('utf-8')
    check_content(content)
    return {**{k:v for k,v in body.items() if k not in ('contentFormat','contentSha256')},'content':content}
