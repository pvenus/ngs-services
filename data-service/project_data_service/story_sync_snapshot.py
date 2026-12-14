"""In-memory source inventory shared by document categories, independent of Filex."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from types import MappingProxyType
from .project_folders import FolderError, PROJECT
from . import recursive_folders as files

LOG = logging.getLogger(__name__)
INTERVAL = 30
LEASE_SECONDS = 180
ASSET_CATEGORIES = ('cinematics','titles','assemblies','actors','maps','scenes','background-layers','ui-assets','npcs','props','motion-presets','tts','bgm','effect')
CATEGORIES = ('stories', 'concept', 'character-plans', 'prop-documents', *ASSET_CATEGORIES)
LEGACY = 'CATEGORY_SNAPSHOT_LEGACY_LAYOUT'


def document_path(category, parts, directory=False):
    if not parts:
        return False
    if category in ASSET_CATEGORIES:
        if category=='cinematics' and parts[0] not in ('map-start','character-designs','assembly-props','background-archive','meta','scene-index','sources','results','sequences','stories'):
            return False
        if category=='background-layers' and len(parts)>1 and (directory or len(parts)>2):
            return False
        return bool(files._valid_folder((category, parts[0])) and (directory or len(parts) > 1))
    if category == 'stories' and parts[0] == 'directions':
        return (directory and (len(parts) == 1 or len(parts) == 2 and files._OFFICIAL_ITEM.fullmatch(parts[1]))) or (
            not directory and len(parts) == 3 and files._OFFICIAL_ITEM.fullmatch(parts[1]) and parts[2] in ('metadata.json','source.png'))
    if not files._OFFICIAL_ITEM.fullmatch(parts[0]):
        return False
    if len(parts) == 1:
        return directory
    if category == 'concept':
        return not directory and len(parts) == 2 and parts[1] in ('content.md', 'metadata.json')
    branches = {
        'stories': {'overview': 'story.md', 'chapters': 'chapter.md', 'dialogues': 'dialogue.md'},
        'character-plans': {'overview': 'overview.md', 'plans': 'plan.md'},
        'prop-documents': {'overview': 'overview.md'},
    }
    branch, *rest = parts[1:]
    if category == 'stories' and branch == 'directions':
        return (directory and (not rest or len(rest) == 1 and files._OFFICIAL_ITEM.fullmatch(rest[0]))) or (
            not directory and len(rest) == 2 and files._OFFICIAL_ITEM.fullmatch(rest[0]) and rest[1] in ('metadata.json','source.png'))
    name = branches[category].get(branch)
    if not name:
        return False
    if branch != 'overview':
        if not rest:
            return directory
        if not files._OFFICIAL_ITEM.fullmatch(rest[0]):
            return False
        rest = rest[1:]
    return directory if not rest else not directory and len(rest) == 1 and rest[0] in (name, 'metadata.json')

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
    legacy: bool = False
    refreshing: bool = False
    leases: dict = field(default_factory=dict)


def scan(folders, scope, category='stories'):
    path = (scope, category)
    with files._SCOPED_COMPARE.hold('category_snapshot', '/'.join(path)), folders._root() as root:
        with folders._project(root, scope) as project:
            files._verify_project_device(root, project)
            checkpoint = files._checkpoint(folders, root, path)
            parent = files._stat(os.fstat(project))
            opened = False
            layout = {'select': lambda parts, directory: document_path(category, parts, directory)}
            try:
                with files._under(project, (category,)) as directory:
                    opened = True
                    legacy = category=='concept' and files._catalog_marker(directory) is not None
                    if category in ('maps','assemblies','background-layers'):
                        marker=files._catalog_marker(directory)
                        published=files._cinematic_item_ids(directory,category) if marker else None
                        allow=set(published or ())
                        if marker:
                            allow.add('meta')
                        if category=='maps':
                            allow.add('start-map-workspace')
                        layout['select']=lambda parts,isdir: bool(parts and parts[0] in allow and document_path(category,parts,isdir))
                    before, hashes = files._inventory(directory, hash_files=True, scope_parts=path, allow_cache=False,**layout)
                    if legacy and not hashes:
                        files._bad(409,LEGACY)
                with files._under(project, (category,)) as directory:
                    after, _ = files._inventory(directory, hash_files=False, scope_parts=path,**layout)
                if before != after:
                    files._bad()
            except FileNotFoundError:
                if opened or category == 'concept':
                    files._bad()
                try:
                    os.stat(category, dir_fd=project, follow_symlinks=False)
                except FileNotFoundError:
                    before, hashes = {}, {}
                else:
                    files._bad()
            if files._stat(os.fstat(project)) != parent or checkpoint != files._checkpoint(folders, root, path):
                files._bad()
            files._verify_root(folders, root)
    grouped = {}  # A document-store replica cannot represent empty directories.
    for path, (sha, size) in sorted(hashes.items(), key=lambda entry: '/'.join(entry[0])):
        group = path[0] if len(path) > 1 else ''
        grouped.setdefault(group, []).append((category+'/'+'/'.join(path), sha, size))
    index = {name:Folder(digest([(path, sha) for path, sha, _ in rows]), tuple(rows)) for name, rows in sorted(grouped.items())}
    return Snapshot(digest([(name, folder.sha256) for name, folder in index.items()]), MappingProxyType(index))


class StorySnapshots:
    def __init__(self, folders, *, clock=time.monotonic):
        self.folders = folders
        self.clock = clock
        self.slots = {}
        self.lock = threading.Lock()

    def _expire(self, slot):
        now = self.clock()
        for key, expires in tuple(slot.leases.items()):
            if expires <= now:
                del slot.leases[key]

    def refresh(self, scope, category='stories'):
        with self.lock:
            slot = self.slots.setdefault((scope,category), Slot())
            self._expire(slot)
            if slot.leases or slot.refreshing:
                return False
            epoch = slot.sync_epoch
            slot.refreshing = True
        try:
            try:
                new = scan(self.folders, scope, category)
                legacy = False
            except FolderError as exc:
                if category!='concept' or str(exc)!=LEGACY:
                    raise
                new,legacy=None,True
            with self.lock:
                if slot.leases or slot.sync_epoch != epoch:
                    return False
                slot.current,slot.legacy = new,legacy
                return True
        finally:
            with self.lock:
                slot.refreshing = False

    def run(self, stop, interval=INTERVAL):
        # Small independent category scans stay responsive while a media
        # category finishes hashing. A root never has overlapping scans.
        pending = {}
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix='ngs-category-snapshot') as pool:
            while not stop.is_set():
                try:
                    projects = self.folders.projects()
                    for key, job in tuple(pending.items()):
                        if job.done():
                            del pending[key]
                            try:job.result()
                            except (OSError, FolderError):
                                LOG.warning('snapshot not published for %s/%s', *key)
                            except Exception:
                                LOG.exception('category scan failed for %s/%s', *key)
                    for scope in projects:
                        for category in CATEGORIES:
                            key = scope,category
                            if key not in pending:
                                pending[key] = pool.submit(self.refresh,*key)
                    with self.lock:
                        for key in list(self.slots):
                            if key[0] not in projects and not self.slots[key].leases and not self.slots[key].refreshing:
                                del self.slots[key]
                except (OSError, FolderError):
                    LOG.warning('category snapshot source unavailable')
                stop.wait(interval)
            for job in pending.values():
                job.cancel()

    def request(self, args):
        scope, action = args['scope'], args['action']
        category=args.get('category','stories')
        if category not in CATEGORIES or not isinstance(scope, str) or not PROJECT.fullmatch(scope):
            files._bad(400, 'STORIES_SNAPSHOT_INVALID')
        optional = set(args) - {'scope', 'action', 'category'}
        lease = args.get('lease')
        known = args.get('sha256')
        folder = args.get('folder')
        if action=='ready' and not optional:
            with self.lock:
                slot=self.slots.get((scope,category))
                return {'state':'legacy' if slot and slot.legacy else 'ready' if slot and slot.current else 'not-ready'}
        if (action == 'begin' and optional <= {'sha256'} and ('sha256' not in args or isinstance(known, str) and files.SHA.fullmatch(known))):
            pass
        elif (action in ('files','renew','end') and isinstance(lease, str) and files.SHA.fullmatch(lease)
              and (optional == {'lease'} if action != 'files' else optional == {'lease','folder'}
                   and isinstance(folder, str) and len(files._parts(folder, empty=True)) <= 1)):
            pass
        else:
            files._bad(400, 'STORIES_SNAPSHOT_INVALID')
        with self.lock:
            slot = self.slots.get((scope,category))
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
