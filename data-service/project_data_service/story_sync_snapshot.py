"""In-memory source inventory for the stories category, independent of Filex."""
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
import secrets
import stat
import threading
import time
from types import MappingProxyType
from .project_folders import FolderError, PROJECT
from . import recursive_folders as files

LOG = logging.getLogger(__name__)
INTERVAL = 30
LEASE_SECONDS = 180


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class Folder:
    sha256: str
    rows: tuple


@dataclass(frozen=True)
class Snapshot:
    sha256: str
    folders: MappingProxyType


@dataclass
class Slot:
    current: Snapshot | None = None
    sync_epoch: int = 0
    leases: dict = field(default_factory=dict)


def scan(folders, scope):
    path = (scope, 'stories')
    with files._SCOPED_COMPARE.hold('stories_snapshot', '/'.join(path)), folders._root() as root:
        with folders._project(root, scope) as project:
            files._verify_project_device(root, project)
            checkpoint = files._checkpoint(folders, root, path)
            parent = files._stat(os.fstat(project))
            opened = False
            try:
                with files._under(project, ('stories',)) as directory:
                    opened = True
                    before, hashes = files._inventory(directory, hash_files=True, scope_parts=path, allow_cache=False)
                with files._under(project, ('stories',)) as directory:
                    after, _ = files._inventory(directory, hash_files=False, scope_parts=path)
                if before != after:
                    files._bad()
            except FileNotFoundError:
                if opened:
                    files._bad()
                try:
                    os.stat('stories', dir_fd=project, follow_symlinks=False)
                except FileNotFoundError:
                    before, hashes = {}, {}
                else:
                    files._bad()
            if files._stat(os.fstat(project)) != parent or checkpoint != files._checkpoint(folders, root, path):
                files._bad()
            files._verify_root(folders, root)
    grouped = {p[0]:[] for p, info in before.items() if len(p) == 1 and stat.S_ISDIR(info[2])}
    for path, (sha, size) in sorted(hashes.items(), key=lambda entry: '/'.join(entry[0])):
        group = path[0] if len(path) > 1 else ''
        grouped.setdefault(group, []).append(('stories/' + '/'.join(path), sha, size))
    index = {name:Folder(digest([(path, sha) for path, sha, _ in rows]), tuple(rows)) for name, rows in sorted(grouped.items())}
    return Snapshot(digest([(name, folder.sha256) for name, folder in index.items()]), MappingProxyType(index))


class StorySnapshots:
    def __init__(self, folders, *, clock=time.monotonic):
        self.folders = folders
        self.clock = clock
        self.slots = {}
        self.lock = threading.Lock()
        self.scan_lock = threading.Lock()

    def _expire(self, slot):
        now = self.clock()
        for key, expires in tuple(slot.leases.items()):
            if expires <= now:
                del slot.leases[key]

    def refresh(self, scope):
        with self.scan_lock:
            with self.lock:
                slot = self.slots.setdefault(scope, Slot())
                self._expire(slot)
                if slot.leases:
                    return False
                epoch = slot.sync_epoch
            new = scan(self.folders, scope)
            with self.lock:
                if slot.leases or slot.sync_epoch != epoch:
                    return False
                slot.current = new
                return True

    def run(self, stop, interval=INTERVAL):
        while not stop.is_set():
            try:
                projects = self.folders.projects()
                for scope in projects:
                    if stop.is_set():
                        return
                    try:
                        self.refresh(scope)
                    except (OSError, FolderError):
                        LOG.warning('stories snapshot not published for project %s', scope)
                with self.lock:
                    for scope in self.slots.keys() - set(projects):
                        if not self.slots[scope].leases:
                            del self.slots[scope]
            except (OSError, FolderError):
                LOG.warning('stories snapshot source unavailable')
            stop.wait(interval)

    def request(self, args):
        scope, action = args['scope'], args['action']
        if not isinstance(scope, str) or not PROJECT.fullmatch(scope):
            files._bad(400, 'STORIES_SNAPSHOT_INVALID')
        optional = set(args) - {'scope', 'action'}
        lease = args.get('lease')
        known = args.get('sha256')
        folder = args.get('folder')
        if (action == 'begin' and optional <= {'sha256'} and ('sha256' not in args or isinstance(known, str) and files.SHA.fullmatch(known))):
            pass
        elif (action in ('files','renew','end') and isinstance(lease, str) and files.SHA.fullmatch(lease)
              and (optional == {'lease'} if action != 'files' else optional == {'lease','folder'}
                   and isinstance(folder, str) and len(files._parts(folder, empty=True)) <= 1)):
            pass
        else:
            files._bad(400, 'STORIES_SNAPSHOT_INVALID')
        with self.lock:
            slot = self.slots.get(scope)
            if slot is None:
                files._bad(503, 'STORIES_SNAPSHOT_NOT_READY')
            self._expire(slot)
            current = slot.current
            if current is None:
                files._bad(503, 'STORIES_SNAPSHOT_NOT_READY')
            if action == 'begin':
                if current.sha256 == known:
                    return {'sha256':current.sha256}
                if len(slot.leases) >= 16:
                    files._bad(503, 'STORIES_SNAPSHOT_BUSY')
                slot.sync_epoch += 1
                lease = secrets.token_hex(32)
                slot.leases[lease] = self.clock() + LEASE_SECONDS
                return {'sha256':current.sha256,'lease':lease,
                        'folders':[{'name':name,'sha256':data.sha256} for name,data in current.folders.items()]}
            if action == 'end':
                slot.leases.pop(lease, None)
                self._expire(slot)
                return {'ok':True}
            if lease not in slot.leases:
                files._bad(409, 'STORIES_SNAPSHOT_LEASE_EXPIRED')
            if action == 'renew':
                slot.leases[lease] = self.clock() + LEASE_SECONDS
                return {'ok':True}
            selected = current.folders.get(folder)
            return {'folder':folder,'sha256':selected.sha256 if selected else None,
                    'files':[] if selected is None else [
                        {'path':path,'sha256':sha,'size':size} for path,sha,size in selected.rows]}
