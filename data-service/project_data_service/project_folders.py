"""Opt-in owner-local reads of two named canonical project files. No writes."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
import zlib
from contextlib import contextmanager

PREFIX='/v1/project-folders'
PROJECT=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
SHA=re.compile(r'[a-f0-9]{64}')
HEADER_NAMES=('project.json','icon.png')
PROJECT_JSON_LIMIT=64*1024
STREAM_CHUNK=64*1024
MAX_TRANSFER_INTEGER=2**53-1
TYPES={'project.json':'application/json','icon.png':'image/png'}
MAX_GROUPS=64
MAX_COMPARE_BODY=32*1024
DIR_FLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
FILE_FLAGS=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK


class FolderError(ValueError):
    def __init__(self,status,code):
        self.status=status
        super().__init__(code)


def validate_project_icon(read, size):
    """Validate the existing PNG profile without retaining encoded/decoded data."""
    consumed=0

    def take(n):
        nonlocal consumed
        if consumed+n>size:raise ValueError('png chunk length')
        data=read(n)
        if len(data)!=n:raise ValueError('png truncated')
        consumed+=n
        return data

    try:
        if take(8)!=b'\x89PNG\r\n\x1a\n':raise ValueError('png signature')
        before=None;palette=False;seen_idat=False;offset=0;stride=expected=None
        inflater=zlib.decompressobj()
        while consumed<size:
            n,kind=struct.unpack('>I4s',take(8))
            if (n+4>size-consumed or not re.fullmatch(b'[A-Za-z]{4}',kind) or
                not (kind[0]&32 or kind in (b'IHDR',b'PLTE',b'IDAT',b'IEND')) or
                before is None and kind!=b'IHDR'):
                raise ValueError('png chunk')
            crc=zlib.crc32(kind)
            if kind==b'IHDR':
                if before is not None or n!=13:raise ValueError('png header')
                data=take(13);crc=zlib.crc32(data,crc)
                w,h,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',data)
                if (not 0<w<=8192 or not 0<h<=8192 or w*h>16777216 or color not in (2,6) or
                    depth not in (8,16) or compression or filtering or interlace):
                    raise ValueError('png profile')
                stride=w*(3 if color==2 else 4)*depth//8+1
                expected=stride*h
                if expected>128*1024*1024:raise ValueError('png decoded size')
            else:
                if kind==b'PLTE':
                    if palette or seen_idat or not 0<n<=768 or n%3:raise ValueError('png palette')
                    palette=True
                if kind==b'IDAT':
                    if seen_idat and before!=kind:raise ValueError('png idat order')
                    seen_idat=True
                remaining=n
                while remaining:
                    data=take(min(remaining,STREAM_CHUNK));remaining-=len(data);crc=zlib.crc32(data,crc)
                    if kind==b'IDAT':
                        while data:
                            block=inflater.decompress(data,STREAM_CHUNK)
                            if offset+len(block)>expected or inflater.unused_data:
                                raise ValueError('png compression')
                            if any(block[index]>4 for index in range((-offset)%stride,len(block),stride)):
                                raise ValueError('png scanline filter')
                            offset+=len(block)
                            tail=inflater.unconsumed_tail
                            if len(tail)==len(data) and not block:raise ValueError('png compression stalled')
                            data=tail
            if (crc&0xffffffff)!=struct.unpack('>I',take(4))[0]:raise ValueError('png crc')
            if kind==b'IEND':
                if n or consumed!=size or not seen_idat or offset!=expected or not inflater.eof:
                    raise ValueError('png structure')
                return
            before=kind
        raise ValueError('png end')
    except (ValueError,OverflowError,zlib.error,struct.error) as exc:
        raise FolderError(409,'PROJECT_FILE_INVALID') from exc


def validate_project_header(name,raw):
    if name not in HEADER_NAMES or not raw or name=='project.json' and len(raw)>PROJECT_JSON_LIMIT:
        raise FolderError(409,'PROJECT_FILE_UNSAFE')
    if name=='icon.png':
        validate_project_icon(io.BytesIO(raw).read,len(raw))
        return
    try:
        if not isinstance(json.loads(raw.decode('utf-8')),dict):raise ValueError()
    except (ValueError,UnicodeError,OverflowError,RecursionError) as exc:
        raise FolderError(409,'PROJECT_FILE_INVALID') from exc


class ProjectFolders:
    def __init__(self,root,*,validate_mount=True):
        path=Path(root)
        if not path.is_absolute() or path.name!='canonical-files' or path.resolve()!=path:
            raise ValueError('PROJECT_FOLDERS_ROOT_INVALID')
        self.root=path
        if validate_mount:
            with self._root():pass

    @contextmanager
    def _root(self):
        try:
            # Resolve all components without following a link at any level.
            fd=os.open('/',DIR_FLAGS)
            try:
                for part in self.root.parts[1:]:
                    child=os.open(part,DIR_FLAGS,dir_fd=fd)
                    os.close(fd);fd=child
                yield fd
            finally:os.close(fd)
        except OSError as exc:
            raise FolderError(503,'PROJECT_FOLDERS_ROOT_UNAVAILABLE') from exc

    @contextmanager
    def _project(self,root,project):
        if not isinstance(project,str) or not PROJECT.fullmatch(project):
            raise FolderError(400,'PROJECT_ID_INVALID')
        try:fd=os.open(project,DIR_FLAGS,dir_fd=root)
        except FileNotFoundError as exc:raise FolderError(404,'PROJECT_FOLDER_NOT_FOUND') from exc
        except OSError as exc:raise FolderError(409,'PROJECT_FOLDER_UNSAFE') from exc
        try:
            yield fd
            try:current=os.stat(project,dir_fd=root,follow_symlinks=False)
            except FileNotFoundError as exc:raise FolderError(409,'PROJECT_FOLDER_CHANGED') from exc
            before=os.fstat(fd)
            if (before.st_dev,before.st_ino)!=(current.st_dev,current.st_ino):
                raise FolderError(409,'PROJECT_FOLDER_CHANGED')
        finally:os.close(fd)

    @contextmanager
    def _project_info(self,project):
        # Prefer the current folder as a pair. When a transfer has not yet
        # written project.json, the previous complete location is readable.
        for name in ('projectMeta','info'):
            try:fd=os.open(name,DIR_FLAGS,dir_fd=project)
            except FileNotFoundError:continue
            except OSError as exc:raise FolderError(409,'PROJECT_FOLDER_UNSAFE') from exc
            try:
                before=os.fstat(fd)
                if before.st_dev!=os.fstat(project).st_dev:
                    raise FolderError(409,'PROJECT_FOLDER_UNSAFE')
                try:os.stat('project.json',dir_fd=fd,follow_symlinks=False)
                except FileNotFoundError:continue
                yield fd
                try:current=os.stat(name,dir_fd=project,follow_symlinks=False)
                except FileNotFoundError as exc:raise FolderError(409,'PROJECT_FOLDER_CHANGED') from exc
                if self._identity(before)!=self._identity(current):
                    raise FolderError(409,'PROJECT_FOLDER_CHANGED')
                return
            finally:os.close(fd)
        yield project

    def projects(self):
        with self._root() as root:
            found=[]
            for project in sorted(os.listdir(root)):
                if not PROJECT.fullmatch(project):continue
                try:
                    with self._project(root,project) as folder,self._project_info(folder) as info:
                        s=os.stat('project.json',dir_fd=info,follow_symlinks=False)
                        valid=stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=PROJECT_JSON_LIMIT
                    if valid:found.append(project)
                except FileNotFoundError:continue
                except FolderError as exc:
                    if exc.status not in (404,409):raise
            return found

    @staticmethod
    def _identity(s):
        return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink)

    def _file(self,fd,name,*,output=None):
        if name not in HEADER_NAMES:raise FolderError(400,'PROJECT_FILE_NAME_INVALID')
        try:raw_fd=os.open(name,FILE_FLAGS,dir_fd=fd)
        except FileNotFoundError:return None
        except OSError as exc:raise FolderError(409,'PROJECT_FILE_UNSAFE') from exc
        with os.fdopen(raw_fd,'rb')as f:
            before=os.fstat(f.fileno())
            limit=PROJECT_JSON_LIMIT if name=='project.json' else MAX_TRANSFER_INTEGER
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_dev!=os.fstat(fd).st_dev
                    or not 0<before.st_size<=limit):
                raise FolderError(409,'PROJECT_FILE_UNSAFE')
            digest=hashlib.sha256()
            def read(size):
                data=f.read(size);digest.update(data)
                if output is not None:output.write(data)
                return data
            if name=='icon.png':validate_project_icon(read,before.st_size)
            else:
                raw=read(before.st_size+1)
                if len(raw)!=before.st_size:raise FolderError(409,'PROJECT_FILE_CHANGED')
                validate_project_header(name,raw)
            try:current=os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError as exc:raise FolderError(409,'PROJECT_FILE_CHANGED') from exc
            if self._identity(before)!=self._identity(current) or self._identity(before)!=self._identity(os.fstat(f.fileno())):
                raise FolderError(409,'PROJECT_FILE_CHANGED')
        return before.st_size,digest.hexdigest()

    @staticmethod
    def _files(files):
        if type(files) is not list or len(files)>len(HEADER_NAMES):
            raise FolderError(400,'PROJECT_COMPARE_INVALID')
        present={}
        for item in files:
            if (type(item) is not dict or set(item)!={'name','sha256'} or not isinstance(item['name'],str)
                    or item['name'] not in HEADER_NAMES or item['name'] in present
                    or not isinstance(item['sha256'],str) or not SHA.fullmatch(item['sha256'])):
                raise FolderError(400,'PROJECT_COMPARE_INVALID')
            present[item['name']]=item['sha256']
        return present

    def _compare(self,root,project,present):
        with self._project(root,project) as fd,self._project_info(fd) as info:
            result=[]
            for name in HEADER_NAMES:
                value=self._file(info,name)
                if name=='project.json' and value is None:
                    raise FolderError(404,'PROJECT_FOLDER_NOT_FOUND')
                if value is not None and value[1]!=present.get(name):
                    result.append({'name':name,'sha256':value[1]})
            return result

    def compare(self,value):
        if (set(value)!={'groups'} or type(value['groups']) is not list
                or len(value['groups'])>MAX_GROUPS):
            raise FolderError(400,'PROJECT_COMPARE_INVALID')
        requests={}
        for group in value['groups']:
            if (type(group) is not dict or set(group)!={'projectId','files'}
                    or not isinstance(group['projectId'],str) or not PROJECT.fullmatch(group['projectId'])
                    or group['projectId'] in requests):
                raise FolderError(400,'PROJECT_COMPARE_INVALID')
            requests[group['projectId']]=self._files(group['files'])
        changed=[];unavailable=[]
        if requests:
            try:
                with self._root() as root:
                    for project,present in requests.items():
                        try:files=self._compare(root,project,present)
                        except (FolderError,OSError):unavailable.append(project);continue
                        if files:changed.append({'projectId':project,'files':files})
            except FolderError:
                # Canonical mount unavailable, so none can be declared unchanged.
                return {'groups':[],'unavailable':list(requests)}
        return {'groups':changed,'unavailable':unavailable}

    @contextmanager
    def fetch(self,project,name,expected):
        # The outgoing bytes are the same snapshot whose PNG/JSON and SHA
        # were validated, even if the canonical file is replaced during HTTP.
        with tempfile.TemporaryFile() as snapshot:
            with self._root() as root,self._project(root,project) as fd,self._project_info(fd) as info:
                value=self._file(info,name,output=snapshot)
            if value is None or value[1]!=expected:raise FolderError(409,'PROJECT_FILE_CHANGED')
            snapshot.seek(0)
            yield snapshot,value[0]


def configured(root,host,*,validate_mount=True):
    if host!='127.0.0.1':raise ValueError('PROJECT_FOLDERS_LOOPBACK_REQUIRED')
    return ProjectFolders(root,validate_mount=validate_mount)


def route(handler,parsed,folders):
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
            or handler.headers.get('Host')!='127.0.0.1:'+str(handler.server.server_port)
            or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None):
        return handler.respond(403,{'error':'PROJECT_FOLDERS_LOOPBACK_REQUIRED'})
    if folders is None:return handler.respond(404,{'error':'not_found'})
    method=handler.command
    try:
        if parsed.path==PREFIX:
            if method!='GET' or parsed.query:raise FolderError(405,'PROJECT_FOLDERS_READ_ONLY')
            return handler.respond(200,{'projects':folders.projects()})
        if parsed.path==PREFIX+'/compare' and method=='POST' and not parsed.query:
            handler.connection.settimeout(5)
            try:value=handler.read_json(max_body=MAX_COMPARE_BODY)
            except ValueError:raise FolderError(400,'PROJECT_COMPARE_INVALID') from None
            return handler.respond(200,folders.compare(value))
        parts=parsed.path.split('/')
        if len(parts)==6 and parts[4]=='files' and method=='GET':
            name=parts[5];sha=re.fullmatch(r'sha256=([a-f0-9]{64})',parsed.query)
            if sha is None:raise FolderError(400,'PROJECT_FILE_HASH_REQUIRED')
            handler.connection.settimeout(15)
            with folders.fetch(parts[3],name,sha[1]) as (stream,size):
                try:
                    handler.send_response(200)
                    handler.send_header('Content-Type',TYPES[name])
                    handler.send_header('Content-Length',str(size))
                    handler.send_header('X-Content-Type-Options','nosniff')
                    handler.send_header('Cache-Control','no-store')
                    handler.end_headers()
                    while data:=stream.read(STREAM_CHUNK):handler.wfile.write(data)
                except OSError:handler.close_connection=True
            return
        return handler.respond(404,{'error':'not_found'})
    except FolderError as exc:return handler.respond(exc.status,{'error':str(exc)})
    except OSError:return handler.respond(503,{'error':'PROJECT_FOLDERS_UNAVAILABLE'})
