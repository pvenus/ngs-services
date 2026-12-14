"""Exact scoped audio result; stored with one same-volume atomic folder publication."""
import base64,hashlib,io,json,os,re,shutil,stat,struct,tempfile,time,wave
from pathlib import Path
from datetime import datetime,timezone
from server import Store
from concept_store import ConceptStore, encoded, digest
from concept_markdown import parse
from server import Conflict

WRITER_PATH='/v1/workflow/audio'
PROJECT='canonical-files/binari/'
PREFIX=PROJECT+'audio/'
MAX_WAV=24*1024*1024
MAX_SOURCE=256*1024
DIRECT='direct'
# Stable roles established before the shared Concept catalog is retired.
SOUND_GUIDES=frozenset(('category.add.2f09359d691c17b6298a75e664efd15f',
                        'category.add.0adcca8b3609488a9bb0c7caeb03a7d6'))
SEPARATE_PATH='/v1/workflow/audio-separate'
IMPORT_PATH='/v1/workflow/audio-import'
EFFECT_PATH='/v1/workflow/audio-effect'
TTS_VOICE_PATH='/v1/workflow/audio-tts/voice'
TTS_DIALOGUE_PATH='/v1/workflow/audio-tts/dialogue'
EFFECT_LIMIT=4*1024*1024
IMPORT_SCHEMA='ngs.audio-import.v1'
IMPORT_RESULT='ngs.audio-import-result.v1'
SEPARATION_KEYS={'sourceOfficialRequestId','sourceSha256'}
MAX_BODY=((MAX_WAV+2)//3)*4+16384
CID=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
SHA=re.compile(r'[a-f0-9]{64}')
OFFICIAL=re.compile(r'request\.official\.[a-f0-9]{64}')
TASK=re.compile(r'workflow\.task\.[a-f0-9]{64}')

class Rejected(ValueError):
    """Definitively did not start a result write."""

def require(condition):
    if not condition:raise Rejected('audio workflow scope or input')

def match(value,pattern):return type(value) is str and pattern.fullmatch(value) is not None

def sha(raw):return hashlib.sha256(raw).hexdigest()

def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def bytes_of(path,maximum):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as file:
        before=os.fstat(file.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 0<before.st_size<=maximum:
            raise Conflict('audio file shape')
        raw=file.read(maximum+1)
        after=os.fstat(file.fileno())
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns) or len(raw)!=after.st_size:
            raise Conflict('audio file changed')
        return raw

def wav_artifact(artifact,duration,*,tolerance=0.101,tts=False):
    require(type(artifact) is dict and set(artifact) in ({'mimeType','sha256','bytes','base64'},{'mimeType','sha256','bytes','base64','bpm'})
            and (artifact.get('bpm') is None or type(artifact['bpm']) is int and 30<=artifact['bpm']<=300)
            and artifact['mimeType']=='audio/wav' and match(artifact['sha256'],SHA)
            and type(artifact['bytes']) is int and 44<=artifact['bytes']<=MAX_WAV
            and type(artifact['base64']) is str and len(artifact['base64'])==((artifact['bytes']+2)//3)*4)
    try:raw=base64.b64decode(artifact['base64'],validate=True)
    except (ValueError,TypeError) as exc:raise Rejected('audio workflow base64 invalid') from exc
    require(len(raw)==artifact['bytes'] and sha(raw)==artifact['sha256'])
    return raw,wav_info(raw,duration,tolerance=tolerance,tts=tts)

def wav_info(raw,duration,*,tolerance=0.101,tts=False):
    try:
        require(raw[:4]==b'RIFF' and raw[8:12]==b'WAVE' and int.from_bytes(raw[4:8],'little')==len(raw)-8)
        offset=12;seen=[];data_size=None
        while offset<len(raw):
            require(offset+8<=len(raw))
            tag=raw[offset:offset+4];size=int.from_bytes(raw[offset+4:offset+8],'little')
            start=offset+8;end=start+size
            require(end+(size%2)<=len(raw) and tag in (b'fmt ',b'data') and tag not in seen)
            if tag==b'fmt ':
                require(not seen and size==16)
                codec,channels,rate,bytes_per_second,align,bits=struct.unpack_from('<HHIIHH',raw,start)
                require(codec==1 and channels in (1,2) and 8000<=rate<=96000 and bits==16
                        and align==channels*2 and bytes_per_second==rate*align)
            if tag==b'data':
                require(b'fmt ' in seen and size>0 and size%align==0)
                data_size=size
            seen.append(tag);offset=end+(size%2)
        require(offset==len(raw) and b'fmt ' in seen and b'data' in seen)
        with wave.open(io.BytesIO(raw),'rb') as pcm:
            channels,width,hz,frames,compression,_=pcm.getparams()
            require(compression=='NONE' and channels in (1,2) and width==2 and 8000<=hz<=96000 and frames>0
                    and len(pcm.readframes(frames))==data_size==frames*channels*width)
        seconds=frames/hz
        require((channels==1 and .25<=seconds<=60) if tts else (10<=seconds<=120 if duration is None else abs(seconds-duration)<=tolerance))
    except (ValueError,TypeError,wave.Error,struct.error,EOFError) as exc:
        raise Rejected('audio workflow WAV invalid') from exc
    return {'sha256':sha(raw),'bytes':len(raw),'mimeType':'audio/wav',
                'sampleRate':hz,'channels':channels,'bitsPerSample':16,'frames':frames,'durationSeconds':seconds}

def audio_item_path(root, kind, oid, voice_id=None, *, create=False):
    require(match(oid,OFFICIAL) or kind=='bgm' and type(oid)is str and re.fullmatch(r'audio\.import\.[a-f0-9]{64}',oid))
    if voice_id is None:
        return root/oid
    require(kind=='tts' and match(voice_id,OFFICIAL) and voice_id!=oid)
    owner=root/voice_id; group=owner/'dialogues'
    if owner.is_symlink() or group.is_symlink():raise Conflict('linked TTS dialogue folder')
    if create:
        if not owner.is_dir():raise Conflict('reference voice unavailable')
        if not group.exists():
            group.mkdir(mode=0o700)
            fsync_dir(owner)
    if group.exists() and (not group.is_dir() or group.stat().st_dev!=root.stat().st_dev):
        raise Conflict('TTS dialogue folder not canonical')
    return group/oid


def require_published_tts(root: Path, oid: str, digest: str, *, voice=False):
    """Called under the publishing domain lock; TTS retirement holds both locks."""
    catalog = root/'meta'/'content.json'
    if not catalog.exists() and not catalog.is_symlink():
        # Deployments without the split TTS store cannot retire any TTS target.
        return
    try:
        if root.is_symlink() or catalog.parent.is_symlink() or not match(oid, OFFICIAL):
            raise ValueError('invalid TTS pin')
        index = json.loads(bytes_of(catalog, 2*1024*1024))
        row=index['entries'][oid]
        item = audio_item_path(root,'tts',oid,row.get('voiceId'))
        if item.is_symlink():
            raise ValueError('linked TTS package')
        raw = bytes_of(item/'metadata.json', 32768)
        m = json.loads(raw)
        if (index['kind'] != 'tts' or row['sha256'] != sha(raw)
                or (row.get('voiceId') is not None and m.get('voice',{}).get('id') != row['voiceId'])
                or m['officialRequestId'] != oid or m['kind'] != 'tts' or m['projectId'] != 'binari'
                or m['audio']['sha256'] != digest
                or (m['ttsKind'] != 'voice' if voice else m['ttsKind'] not in ('dialogue','dialogue-direct'))):
            raise ValueError('TTS pin changed')
    except (OSError, ValueError, TypeError, KeyError, Conflict) as exc:
        raise Conflict('TTS reference not published') from exc


def assert_unused(cine, targets):
    """Check published and in-flight heads for any member of the atomic delete."""
    from single_target_delete import PinnedDeleteRejected
    from actor_store import canonical_read, read as read_actor, packet_ok as actor_packet, LIMIT as actor_limit
    from story_store import read as read_story, packet_ok as story_packet, LIMIT as story_limit, story_path
    for kind, read, valid_packet, limit, extract in (
        ('actor', read_actor, actor_packet, actor_limit, lambda m: [m['settings']['tts']['id']] if m['settings']['tts'] else []),
        ('story', read_story, story_packet, story_limit, lambda m: [x['voiceId'] for x in m['bindings']['tts']]),
    ):
        for group, pending in ((kind+'s' if kind=='actor' else 'stories', False), ('.'+kind+'-pending', True)):
            folder=('.pending',) if pending else ()
            locate=(lambda *parts:story_path(cine,*folder,*parts)) if kind=='story' else (lambda *parts:cine.layout_path('/'.join((group,*parts))))
            directory=locate()
            if not directory.exists():
                continue
            for path in directory.iterdir():
                ident = path.stem if pending and path.suffix == '.json' else path.name if not pending else ''
                if not match(ident, OFFICIAL):
                    continue
                if pending:
                    pkt = canonical_read(cine, locate(ident+'.json'), limit+1024)
                    if pkt is None:
                        continue
                    if not valid_packet(pkt) or pkt['state'][kind+'Id'] != ident:
                        raise Conflict('TTS reference journal invalid')
                    m = pkt['state']
                else:
                    m = read(cine, locate(ident,'metadata.json'), ident)
                    if m is None:
                        continue
                if targets.intersection(extract(m)):
                    raise PinnedDeleteRejected('TTS used by '+kind)

class AudioResult:
    def __init__(self, store, root, *, split=None):
        if not isinstance(store,ConceptStore):raise ValueError('audio concept authority')
        path=Path(root)
        if not path.is_absolute() or path.name!='audio' or path.resolve(strict=True)!=path or not path.is_dir() or path==store.root:
            raise ValueError('audio result root')
        if store.root in path.parents or path in store.root.parents:
            raise ValueError('audio result tree scope')
        self.store,self.root=store,path
        self.identity=path.stat().st_dev,path.stat().st_ino

        self.split=split or {}
        if self.split:
            require(set(self.split)=={'bgm','effect','tts'} and
                    all(v==path.parent/k and not v.is_symlink() and v.is_dir() for k,v in self.split.items()))
        self.split_identities={k:(v.stat().st_dev,v.stat().st_ino) for k,v in self.split.items()}

    def _catalog_path(self,kind):
        return self.split[kind]/'meta'/'content.json'

    def split_ready(self,kind):
        if kind not in self.split:return False
        try:self._catalog(kind)
        except (OSError,Conflict,ValueError,TypeError,KeyError):return False
        return True

    def tts_delete_ready(self):
        cine=self.root.parent/'cinematics'
        return cine.is_dir() and not cine.is_symlink() and self.split_ready('tts')

    def remove_tts(self,command):
        from media_store import CinematicStore
        from single_target_delete import PinnedDeleteRejected,validate_target
        require(type(command)is dict and set(command)=={'operationId','target','expected'} and match(command['operationId'],TASK))
        target=validate_target(command['target']);oid=target['path'];root=PROJECT+'tts'
        expected=command['expected']
        require(target=={'root':root,'path':oid,'kind':'directory'} and match(oid,OFFICIAL) and
                type(expected)is dict and set(expected)=={'sha256'} and match(expected['sha256'],SHA))
        if not self.tts_delete_ready():raise PinnedDeleteRejected('TTS catalog or cinematic authority unavailable')
        cine=CinematicStore(self.root.parent/'cinematics')
        with cine.lock(),self.store.lock():
            self.check_root()
            self._recover_split('tts')
            # Exact same-operation retry remains idempotent after a successful move.
            if not self._delete_receipt('tts',command['operationId']).exists():
                rows=self._catalog('tts')['entries']; entry=rows.get(oid)
                if entry is None or entry['sha256']!=expected['sha256']:
                    raise PinnedDeleteRejected('TTS item is absent or changed')
                folder=self._entry_path('tts',oid,entry)
                if self._package_head(folder,'tts',oid,verify=True)!=entry['sha256']:
                    raise PinnedDeleteRejected('TTS package changed')
                m=json.loads(bytes_of(folder/'metadata.json',32768))
                if m['ttsKind']=='voice':
                    head=m['audio']['sha256']; children={}
                    for ident,pin in rows.items():
                        if ident==oid or pin.get('voiceId') not in (None,oid):continue
                        item=self._entry_path('tts',ident,pin)
                        if self._package_head(item,'tts',ident)!=pin['sha256']:
                            raise Conflict('TTS catalog changed')
                        child=json.loads(bytes_of(item/'metadata.json',32768))
                        link=child.get('voice',{})
                        if link.get('id')==oid:
                            if child['ttsKind'] not in ('dialogue','dialogue-direct') or link.get('sha256')!=head:
                                raise PinnedDeleteRejected('TTS derived voice pin changed')
                            children[ident]=pin['sha256']
                    assert_unused(cine,{oid,*children})
                    tx={'op':'delete','id':oid,'sha256':entry['sha256'],'operationId':command['operationId'],
                        'stamp':self._stamp('tts'),'root':root,'children':children}
                    self.store.write(self._split_root('tts')/'.catalog-txn.json',encoded(tx))
                    return self._recover_split('tts')
                assert_unused(cine,{oid})
            return self._remove_split('tts',oid,command['operationId'],root,expected['sha256'])

    def effect_delete_ready(self):
        return self.split_ready('effect')

    def _split_root(self,kind):
        root=self.split[kind]
        st=root.lstat()
        if not stat.S_ISDIR(st.st_mode) or (st.st_dev,st.st_ino)!=self.split_identities[kind]:
            raise Conflict('audio catalog root changed')
        return root

    def _catalog(self,kind):
        root=self._split_root(kind)
        if (root/'meta').is_symlink():raise Conflict('audio catalog meta linked')
        raw=bytes_of(self._catalog_path(kind),2*1024*1024)
        c=json.loads(raw)
        require(type(c)is dict and set(c)=={'schemaVersion','kind','itemIds','entries'} and raw==encoded(c)
             and c['schemaVersion']=='ngs.audio-folder-catalog.v1' and c['kind']==kind and
             type(c['entries']) is dict and len(c['entries'])<=4096 and c['itemIds']==sorted(c['entries']) and
             all(self._item_id(kind,oid) and type(p)is dict and
                 (set(p)=={'sha256'} or kind=='tts' and set(p)=={'sha256','voiceId'} and
                  match(p['voiceId'],OFFICIAL) and p['voiceId']!=oid and p['voiceId'] in c['entries'] and
                  'voiceId' not in c['entries'][p['voiceId']]) and match(p['sha256'],SHA)
                 for oid,p in c['entries'].items()))
        return c

    @staticmethod
    def _item_id(kind,oid):
        return match(oid,OFFICIAL) or kind=='bgm' and type(oid)is str and re.fullmatch(r'audio\.import\.[a-f0-9]{64}',oid)

    def _entry_path(self,kind,oid,row=None,*,create=False):
        return audio_item_path(self._split_root(kind),kind,oid,(row or {}).get('voiceId'),create=create)

    def _save_index(self,kind,entries):
        require(len(entries)<=4096)
        self.store.write(self._catalog_path(kind),encoded({'schemaVersion':'ngs.audio-folder-catalog.v1',
            'kind':kind,'itemIds':sorted(entries),'entries':entries}))

    def _safe_hidden(self,kind,name):
        root=self._split_root(kind)
        directory=root/name
        if directory.is_symlink():raise Conflict('audio internal path linked')
        directory.mkdir(mode=0o700,exist_ok=True)
        if not directory.is_dir() or directory.stat().st_dev!=root.stat().st_dev:raise Conflict('audio internal dir')
        return directory

    def _package_head(self,path,kind,oid,*,verify=False):
        if path.is_symlink() or not path.is_dir():raise Conflict('audio item shape')
        contents={p.name for p in path.iterdir()}
        raw=bytes_of(path/'metadata.json',32768);m=json.loads(raw)
        require(contents=={'metadata.json','audio.wav'} or kind=='tts' and m.get('ttsKind')=='voice'
                and contents=={'metadata.json','audio.wav','dialogues'} and
                (path/'dialogues').is_dir() and not (path/'dialogues').is_symlink())
        require(raw==encoded(m) and m.get('kind')==kind and m.get('projectId')=='binari' and
                m.get('officialRequestId',m.get('id'))==oid and m.get('audio',{}).get('path')=='audio.wav' and
                match(m['audio'].get('sha256'),SHA))
        if verify:
            data=bytes_of(path/'audio.wav',MAX_WAV)
            require((m['audio'].get('sha256'),m['audio'].get('bytes'))==(sha(data),len(data)))
        return sha(raw)

    def _split_catalog_enabled(self,kind):
        if kind not in self.split:return False
        root=self._split_root(kind)
        path=self._catalog_path(kind)
        if (root/'meta').is_symlink() or path.is_symlink():raise Conflict('audio catalog linked')
        if not path.is_file():return False
        self._catalog(kind)
        return True

    def migrate_layout(self):
        """Operator bootstrap after moving verified groups to the three new mounts.
        No legacy folder/receipt is removed by this method.
        """
        require(bool(self.split))
        summary={}
        with self.store.lock():
            self.check_root()
            for kind in ('bgm','effect','tts'):
                root=self._split_root(kind)
                self._safe_hidden(kind,'.locks')
                self._safe_hidden(kind,'.versions')
                if self._split_catalog_enabled(kind):self._recover_split(kind)
                entries={}
                for p in sorted(root.iterdir()):
                    if p.name.startswith('.') or p.name=='meta':continue
                    require(self._item_id(kind,p.name) and p.name not in entries)
                    entries[p.name]={'sha256':self._package_head(p,kind,p.name,verify=True)}
                    if kind=='tts' and (p/'dialogues').is_dir():
                        for child in (p/'dialogues').iterdir():
                            require(match(child.name,OFFICIAL) and child.name not in entries)
                            entries[child.name]={'sha256':self._package_head(child,kind,child.name,verify=True),'voiceId':p.name}
                if self._split_catalog_enabled(kind):
                    if self._catalog(kind)['entries']!=entries:raise Conflict('audio catalog bootstrap drift')
                else:self._save_index(kind,entries)
                summary[kind]=len(entries)
        return summary

    def _stamp(self,kind):
        folder=self._safe_hidden(kind,'.versions')
        start=time.time_ns()//1_000_000
        for ms in range(start,start+1000):
            stamp=datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03}Z'
            if not (folder/stamp).exists():return stamp
        raise Conflict('audio version slot limit')

    def _delete_receipt(self,kind,operation):
        return self._safe_hidden(kind,'.requests')/(digest(['audio-delete',operation])+'.json')

    def _retired(self,kind,oid):
        return self._safe_hidden(kind,'.requests')/('.retired-'+oid+'.json')

    def _archive(self,kind,oid,tx):
        from single_target_delete import SingleTargetDelete,STAMP
        require(match(tx['operationId'],TASK) and type(tx['stamp']) is str and STAMP.fullmatch(tx['stamp']) and
                tx['root']==(PREFIX.rstrip('/') if kind=='bgm' else PROJECT+kind))
        root=self._split_root(kind)
        mover=SingleTargetDelete(Store(root),tx['root'],archive='.versions',slot=tx['stamp'])
        voice_id=tx.get('voiceId');children=tx.get('children')
        path=self._entry_path(kind,oid,{'voiceId':voice_id})
        saved=root/'.versions'/tx['stamp']/'target'
        if children is not None:
            require(kind=='tts' and voice_id is None and type(children)is dict and
                    all(match(k,OFFICIAL) and k!=oid and match(v,SHA) for k,v in children.items()))
            if path.exists():
                # Older published dialogues may still be flat. Adopt them into the
                # same voice tree inside the durable journal before the one move.
                for ident,pin in children.items():
                    destination=self._entry_path(kind,ident,{'voiceId':oid},create=True)
                    flat=root/ident
                    if flat.exists() or flat.is_symlink():
                        require(not destination.exists() and not destination.is_symlink() and
                                self._package_head(flat,kind,ident,verify=True)==pin)
                        os.rename(flat,destination);fsync_dir(destination.parent);fsync_dir(root)
                self._verify_tts_children(path,oid,children)
            else:
                self._verify_tts_children(saved,oid,children)
        cmd={'operationId':tx['operationId'],'target':{'root':tx['root'],'path':path.relative_to(root).as_posix(),'kind':'directory'}}
        result=mover.remove_locked(cmd)
        if self._package_head(saved,kind,oid)!=tx['sha256']:raise Conflict('audio archive pin changed')
        if children is not None:
            self._verify_tts_children(saved,oid,children)
            for ident,pin in children.items():
                self.store.write(self._retired(kind,ident),encoded({'id':ident,'voiceId':oid,'sha256':pin,'operationId':tx['operationId']}))
        record={**tx,'result':result}
        self.store.write(self._retired(kind,oid),encoded(record))
        self.store.write(self._delete_receipt(kind,tx['operationId']),encoded(record))
        return result

    def _verify_tts_children(self,folder,oid,children):
        group=folder/'dialogues'
        if group.is_symlink() or (group.exists() and not group.is_dir()):raise Conflict('TTS archive child scope')
        found={x.name for x in group.iterdir()} if group.exists() else set()
        require(found==set(children))
        for ident,pin in children.items():
            child=group/ident
            require(self._package_head(child,'tts',ident)==pin)
            m=json.loads(bytes_of(child/'metadata.json',32768))
            require(m['ttsKind'] in ('dialogue','dialogue-direct') and m['voice']['id']==oid)

    def _recover_split(self,kind):
        root=self._split_root(kind);journal=root/'.catalog-txn.json'
        try:raw=bytes_of(journal,2*1024*1024 if kind=='tts' else 32768)
        except FileNotFoundError:return
        t=json.loads(raw)
        require(type(t)is dict and raw==encoded(t) and t.get('op') in ('publish','delete') and
                self._item_id(kind,t.get('id')) and match(t.get('sha256'),SHA))
        oid=t['id'];head=t['sha256'];c=self._catalog(kind);rows=c['entries']
        extra={'voiceId'} if 'voiceId' in t else set()
        path=self._entry_path(kind,oid,t,create=t['op']=='publish')
        require(kind=='tts' or not extra and 'children' not in t)
        require('voiceId' not in t or 'children' not in t)
        if prior_row:=rows.get(oid):require(prior_row.get('voiceId')==t.get('voiceId'))
        prior=rows.get(oid,{}).get('sha256')
        require(prior in (None,head))
        result=None
        if t['op']=='publish':
            require(set(t)=={'op','id','sha256'}|extra)
            if not path.exists():
                require(prior is None and not path.is_symlink())
                stage=self._safe_hidden(kind,'.locks')/('.stage-'+oid)
                require(self._package_head(stage,kind,oid)==head)
                os.rename(stage,path);fsync_dir(stage.parent);fsync_dir(path.parent)
            require(self._package_head(path,kind,oid)==head)
            rows[oid]={'sha256':head,**{k:t[k] for k in extra}}
            if prior is None:self._save_index(kind,rows)
        else:
            require(set(t)=={'op','id','sha256','operationId','stamp','root'}|extra|({'children'} if 'children' in t else set()))
            if path.exists() or path.is_symlink():require(self._package_head(path,kind,oid)==head)
            for ident,pin in t.get('children',{}).items():
                existing=rows.get(ident)
                require(existing is None and prior is None or existing is not None and existing['sha256']==pin and
                        existing.get('voiceId') in (None,oid))
            result=self._archive(kind,oid,t)
            removed=rows.pop(oid,None) is not None
            for ident in t.get('children',{}):
                removed=rows.pop(ident,None) is not None or removed
            if removed:self._save_index(kind,rows)
        journal.unlink();fsync_dir(root)
        return result

    def _remove_split(self,kind,oid,operation,root,expected=None):
        from single_target_delete import PinnedDeleteRejected
        base=self._split_root(kind)
        self._recover_split(kind)
        row=self._catalog(kind)['entries'].get(oid)
        path=self._entry_path(kind,oid,row)
        try:raw=bytes_of(self._delete_receipt(kind,operation),2*1024*1024 if kind=='tts' else 32768)
        except FileNotFoundError:raw=None
        if raw is not None:
            old=json.loads(raw)
            require(old.get('id')==oid and old.get('root')==root and
                    (expected is None or old.get('sha256')==expected) and row is None and
                    not self._entry_path(kind,oid,old).exists())
            return self._archive(kind,oid,{k:v for k,v in old.items() if k!='result'})
        if not path.exists() or path.is_symlink():raise PinnedDeleteRejected('audio target absent')
        pin=self._package_head(path,kind,oid,verify=True)
        if self._catalog(kind)['entries'].get(oid,{}).get('sha256')!=pin or expected is not None and pin!=expected:
            raise PinnedDeleteRejected('audio current metadata changed')
        tx={'op':'delete','id':oid,'sha256':pin,'operationId':operation,'stamp':self._stamp(kind),'root':root,
            **({'voiceId':row['voiceId']} if row and 'voiceId' in row else {})}
        self.store.write(base/'.catalog-txn.json',encoded(tx))
        return self._recover_split(kind)

    def _title_authority(self):
        from media_store import UiAssetStore
        ui=self.root.parent/'ui'
        if ui.is_symlink():raise Conflict('title authority scope linked')
        return UiAssetStore(ui) if ui.is_dir() else None

    def _assert_sound_unused(self,title,kind,oid):
        from media_store import title_dir,title_published,title_OFFICIAL,title_match
        from single_target_delete import PinnedDeleteRejected
        folder=title.internal('titles')
        if not folder.exists():return
        if title.folder_delete_ready('titles'):
            with title.lock_at(title._group_lock_path('titles','meta.lock')):
                title._catalog_recover('titles')
                ids=title._catalog_read('titles')['itemIds']
        else:ids=[p.name for p in folder.iterdir() if title_match(p.name,title_OFFICIAL)]
        def uses(state):
            c=state['content']
            pins=([c['bgm']['asset']] if c['bgm'] else []) if kind=='bgm' else [
                b['sound']['asset'] for b in c['buttons'] if b.get('sound')]
            return any(p['id']==oid for p in pins)
        for ident in ids:
            base=title_dir(title,ident)
            head=title_published(title,base)
            if uses(head):raise PinnedDeleteRejected('audio used by published title')
            for path in title.internal('titles',ident,'.revisions').iterdir():
                if re.fullmatch(r'[1-9][0-9]{0,15}\.json',path.name):
                    n=int(path.stem)
                    if n<head['revision'] and uses(title_published(title,base,n)):
                        raise PinnedDeleteRejected('audio used by retained title revision')

    def remove_effect(self,command):
        from single_target_delete import validate_target,PinnedDeleteRejected
        require(type(command)is dict and set(command)=={'operationId','target','expected'} and match(command['operationId'],TASK))
        target=validate_target(command['target']);oid=target['path'];root=PROJECT+'effect'
        expected=command['expected']
        require(target=={'root':root,'path':oid,'kind':'directory'} and match(oid,OFFICIAL) and
                type(expected)is dict and set(expected)=={'sha256'} and match(expected['sha256'],SHA))
        from contextlib import nullcontext
        title=self._title_authority()
        with title._relationship_lock() if title is not None else nullcontext():
            with self.store.lock():
                self.check_root()
                if not self.effect_delete_ready():raise PinnedDeleteRejected('effect catalog unavailable')
                if title is not None:self._assert_sound_unused(title,'effect',oid)
                return self._remove_split('effect',oid,command['operationId'],root,expected['sha256'])

    def check_root(self):
        st=self.root.lstat()
        if (not stat.S_ISDIR(st.st_mode) or (st.st_dev,st.st_ino)!=self.identity or
            os.statvfs(self.root).f_flag & os.ST_RDONLY or not os.access(self.root,os.W_OK|os.X_OK)):
            raise Conflict('audio result root changed')

    def bgm_group(self, *, create=False, legacy=False):
        if not legacy and self._split_catalog_enabled('bgm'):
            self._recover_split('bgm')
            return self._split_root('bgm')
        group=self.root/'bgm'
        if create:
            group.mkdir(mode=0o700,exist_ok=True)
            fsync_dir(self.root)
        if (group.exists() or group.is_symlink()) and (
            group.is_symlink() or group.resolve(strict=True)!=group or not group.is_dir() or group.stat().st_dev!=self.identity[0]):
            raise Conflict('BGM group not canonical')
        return group

    def bgm_path(self,oid, *, write=False):
        group=self.bgm_group(create=write)
        return group/oid if group==self.split.get('bgm') else self.legacy_bgm_path(oid,group=group)

    def legacy_bgm_path(self,oid,*,group=None):
        path=(group or self.bgm_group(legacy=True))/oid
        legacy=self.root/oid
        return legacy if not path.exists() and not path.is_symlink() and (legacy.exists() or legacy.is_symlink()) else path

    def concept_locked(self,cid):
        require(match(cid,CID) and cid!=DIRECT)
        root_path=self.store.path(self.store.namespace+'metadata.json')
        raw_targets=os.environ.get('NGS_CONCEPT_REFERENCE_TARGETS')
        targets=json.loads(raw_targets) if raw_targets else {}
        if raw_targets:
            require(type(targets) is dict and SOUND_GUIDES<=targets.keys() and
                    all(match(target,OFFICIAL) for target in targets.values()) and
                    len(set(targets.values()))==len(targets))
        if targets or not root_path.exists():
            require(cid in ({targets[role] for role in SOUND_GUIDES} if targets else SOUND_GUIDES))
            meta=self.store.path(self.store.namespace+'sections/'+cid+'/metadata.json')
            row=json.loads(bytes_of(meta,64*1024))
            require(type(row) is dict and set(row)=={'id','title','updatedAt','intent','officialRequestId','revision','markdownSha256'} and
                    row['id']==cid and type(row['intent']) is str and bool(row['intent'].strip()) and
                    type(row['updatedAt']) is int and 0<=row['updatedAt']<2**53 and
                    type(row['revision']) is int and 1<=row['revision']<2**53 and
                    match(row['officialRequestId'],OFFICIAL) and match(row['markdownSha256'],SHA))
            raw=bytes_of(self.store.md_path(cid),MAX_SOURCE)
            require(sha(raw)==row['markdownSha256'])
            return self.source(cid,row['title'],raw.decode('utf-8'),row['markdownSha256'])
        root=json.loads(bytes_of(root_path,4*1024*1024))
        hierarchy=root['document']['hierarchy']
        grouped=[g['id'] for g in hierarchy['groups'] if cid in g['categoryIds']]
        require(root['sectionIds'].count(cid)==1 and grouped==['group.sound'] and cid not in hierarchy.get('archivedCategoryIds',[]))
        archived={x['itemId'] for x in hierarchy.get('archivedItems',[]) if x['categoryId']==cid}
        marker=self.store.md_index(root).get(cid)
        base='sections/'+cid+'/'
        md=self.store.md_path(cid)
        if marker is not None:
            if '_sectionStorage' not in root and self.store.path(self.store.namespace+base+'metadata.json').exists():
                raise Conflict('audio concept has conflicting authorities')
            raw=bytes_of(md,1024*1024)
            require(sha(raw)==marker['sha256'] and marker['mode'] in ('authored','structured'))
            text=raw.decode('utf-8'); title=marker['title']; physical=marker['sha256']
            if marker['mode']=='authored':
                require('content' not in archived and bool(text.strip()))
                return self.source(cid,title,text,physical)
            section,fields=parse(text) or ({},[])
            require(section.get('id')==cid and section.get('title')==title)
        else:
            if md.exists():raise Conflict('audio concept has conflicting authorities')
            section=json.loads(bytes_of(self.store.path(self.store.namespace+base+'metadata.json'),128*1024))
            require(section['id']==cid)
            title=section['title'];physical=None;fields=[]
            for item in section['fieldIds']:
                require(match(item,CID))
                if item in archived:continue
                f=json.loads(bytes_of(self.store.path(self.store.namespace+base+'fields/'+item+'.json'),1024*1024))
                require(f['id']==item);fields.append(f)
        # Render only active content from the selected category, in canonical order.
        lines=['# '+title]
        if section.get('description'):lines.append(section['description'])
        for field in fields:
            if field['id'] not in archived:lines.extend(('## '+field['label'],field['value']))
        return self.source(cid,title,'\n\n'.join(lines)+'\n',physical)

    @staticmethod
    def source(cid,title,content,physical):
        require(type(title) is str and bool(title.strip()) and len(title.encode('utf-8'))<=600
                and type(content) is str and bool(content.strip()))
        require(len(content.encode('utf-8'))<=MAX_SOURCE)
        return {'conceptId':cid,'sectionSha256':digest([cid,'group.sound',title,content,physical]),
                'title':title,'content':content}

    def read(self,value):
        require(type(value) is dict and set(value)=={'conceptId'})
        with self.store.lock():
            self.check_root()
            return self.concept_locked(value['conceptId'])

    def read_published_result(self,path,oid,*,original_only=False):
        if path.is_symlink() or not path.is_dir() or {p.name for p in path.iterdir()}!={'metadata.json','audio.wav'}:
            raise Conflict('audio result target shape')
        persisted=bytes_of(path/'metadata.json',32768)
        meta=json.loads(persisted)
        raw=bytes_of(path/'audio.wav',MAX_WAV)
        require(type(meta) is dict and persisted==encoded(meta)
                and meta.get('schemaVersion')=='workflow.audio-result.v1' and meta.get('officialRequestId')==oid
                and meta.get('projectId')=='binari' and meta.get('kind')=='bgm' and match(meta.get('payloadSha256'),SHA)
                and match(meta.get('conceptId'),CID) and type(meta.get('title')) is str and bool(meta['title'].strip())
                and len(meta['title'])<=120 and '\n' not in meta['title'] and '\r' not in meta['title']
                and type(meta.get('source')) is dict and set(meta['source'])=={'conceptId','sectionSha256'}
                and meta['source']['conceptId']==meta['conceptId'] and match(meta['source']['sectionSha256'],SHA))
        separated='separation' in meta
        require(not original_only or not separated)
        key='audio_separate' if separated else 'audio_generate'
        require(meta.get('taskId')=='workflow.task.'+digest([oid,key]))
        if separated:
            proof=meta['separation']
            require(type(proof) is dict and set(proof)==SEPARATION_KEYS and match(proof['sourceOfficialRequestId'],OFFICIAL)
                    and proof['sourceOfficialRequestId']!=oid and match(proof['sourceSha256'],SHA)
                    and meta.get('bpm') is None and meta.get('bpmBasis')=='unavailable')
        # Check the object and decoded WAV properties against the actual inode.
        duration=meta.get('durationSeconds')
        require(duration is None or type(duration) in (int,float) and 0<duration<=120)
        require(meta.get('audio')=={'path':'audio.wav',**wav_info(raw,duration,tolerance=0.25 if separated else 0.101)})
        if separated:require(meta['separation']['sourceSha256']!=meta['audio']['sha256'])
        return meta,raw

    def verify_removable_result(self,path,oid):
        if path.is_symlink() or not path.is_dir() or {p.name for p in path.iterdir()}!={'metadata.json','audio.wav'}:
            raise Conflict('audio delete target shape')
        meta=json.loads(bytes_of(path/'metadata.json',32768))
        if 'separation' in meta:
            return self.read_published_result(path,oid)[0]
        raw=bytes_of(path/'audio.wav',MAX_WAV)
        require(meta.get('schemaVersion')=='workflow.audio-result.v1' and meta.get('officialRequestId')==oid
                and meta.get('projectId')=='binari' and meta.get('taskId')=='workflow.task.'+digest([oid,'audio_generate'])
                and (meta['audio']['path'],meta['audio']['bytes'],meta['audio']['sha256'])==('audio.wav',len(raw),sha(raw)))
        return meta

    @staticmethod
    def separation_binding(b):
        identity={'officialRequestId','taskId','projectId','payloadSha256','sourcePayloadSha256'}
        require(type(b) is dict and set(b)==identity|SEPARATION_KEYS and b['projectId']=='binari'
                and match(b['officialRequestId'],OFFICIAL) and match(b['payloadSha256'],SHA)
                and match(b['sourcePayloadSha256'],SHA)
                and match(b['sourceOfficialRequestId'],OFFICIAL) and b['sourceOfficialRequestId']!=b['officialRequestId']
                and match(b['sourceSha256'],SHA)
                and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'audio_separate']))
        return {k:b[k] for k in SEPARATION_KEYS}

    def separation_source_locked(self,proof,payload_sha):
        oid=proof['sourceOfficialRequestId']
        path=self.bgm_path(oid)
        require(not path.is_symlink() and path.is_dir())
        try:meta,raw=self.read_published_result(path,oid,original_only=True)
        except (FileNotFoundError,Conflict,ValueError,TypeError,KeyError) as exc:
            raise Rejected('audio separation source unavailable') from exc
        require(meta['audio']['sha256']==proof['sourceSha256'] and meta['payloadSha256']==payload_sha)
        return meta,raw

    def separation_read(self,value,*,asset=False):
        require(type(value) is dict and set(value)=={'binding'})
        proof=self.separation_binding(value['binding'])
        with self.store.lock():
            self.check_root()
            meta,raw=self.separation_source_locked(proof,value['binding']['sourcePayloadSha256'])
            if asset:return raw
            return {**proof,'mimeType':meta['audio']['mimeType'],'bytes':len(raw)}

    def separation_publish(self,value):
        require(type(value) is dict and set(value)=={'binding','artifact'})
        b=value['binding'];proof=self.separation_binding(b);a=value['artifact']
        require(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'}
                and a['sha256']!=proof['sourceSha256'])
        with self.store.lock():
            self.check_root()
            dst=self.bgm_path(b['officialRequestId'],write=False)
            if dst.exists() or dst.is_symlink():
                try:
                    prior,prior_raw=self.read_published_result(dst,b['officialRequestId'])
                    require(prior.get('separation')==proof and prior['taskId']==b['taskId']
                            and prior['payloadSha256']==b['payloadSha256'])
                    raw,_=wav_artifact(a,prior['audio']['durationSeconds'],tolerance=0.25)
                except Rejected as exc:
                    raise Conflict('audio derived result identity reused') from exc
                if raw!=prior_raw:raise Conflict('audio derived result identity reused')
                return self.existing(dst,prior,raw)
            source,_=self.separation_source_locked(proof,value['binding']['sourcePayloadSha256'])
            seconds=source['audio']['durationSeconds']
            raw,info=wav_artifact(a,seconds,tolerance=0.25)
            title_suffix=' (반주)'
            title=source['title'][:120-len(title_suffix)].rstrip()+title_suffix
            meta={'schemaVersion':'workflow.audio-result.v1','kind':'bgm','title':title,'conceptId':source['conceptId'],
                  'durationSeconds':seconds,'source':source['source'],'separation':proof,'bpm':None,
                  'bpmBasis':'unavailable','audio':{'path':'audio.wav',**info},
                  **{k:b[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')}}
            self.bgm_group(create=True)
            return self.publish_locked(dst,meta,raw)

    def remove_result(self,command):
        from single_target_delete import SingleTargetDelete,validate_target
        require(type(command) is dict and set(command)=={'operationId','target'} and match(command['operationId'],TASK))
        target=validate_target(command['target']);oid=target['path']
        require(target=={'root':PREFIX.rstrip('/'),'path':oid,'kind':'directory'} and match(oid,OFFICIAL))
        with self.store.lock():
            self.check_root()
            if self._split_catalog_enabled('bgm'):
                self._recover_split('bgm')
                old_archive=self.root/'.deleted'/digest([PREFIX.rstrip('/'),command['operationId']])/'operation.json'
                if not old_archive.is_file():
                    return self._remove_split('bgm',oid,command['operationId'],target['root'])
            canonical=self.bgm_group(legacy=True)/oid
            legacy=self.root/oid
            if (canonical.exists() or canonical.is_symlink()) and (legacy.exists() or legacy.is_symlink()):
                raise Conflict('BGM dual publication cannot be removed during migration')
            path=self.legacy_bgm_path(oid)
            rid=digest([PREFIX.rstrip('/'),command['operationId']])
            archive=self.root/'.deleted'/rid
            if not path.exists() and not path.is_symlink() and (archive/'operation.json').is_file():
                from contextlib import ExitStack
                from single_target_delete import DIRFD,open_dir,read_record
                with ExitStack() as stack:
                    fd=os.open(self.root,DIRFD);stack.callback(os.close,fd)
                    trash=open_dir(stack,fd,'.deleted',self.identity[0],private=True)
                    slot=open_dir(stack,trash,rid,self.identity[0],private=True)
                    prior=read_record(slot)
                require(prior and prior.get('target',{}).get('path') in (oid,'bgm/'+oid))
                path=self.root/prior['target']['path']
            if path.is_symlink() or path.exists():self.verify_removable_result(path,oid)
            command={**command,'target':{**target,'path':path.relative_to(self.root).as_posix()}}
            # Use the same one-folder mover and lock as the shared workflow
            # primitives; archive ownership is local configuration, not wire.
            mover=SingleTargetDelete(self,PREFIX.rstrip('/'),archive='.deleted')
            ack=mover.remove_locked(command)
            archive=self.root/'.deleted'/ack['recoveryId']/'target'
            if mover.verify_recovery_locked(command,ack['recoveryId']) is not True:raise Conflict('audio recovery unverified')
            self.verify_removable_result(archive,oid)
            return ack

    def import_publish(self,value):
        require(type(value) is dict and set(value)=={'schemaVersion','projectId','title','source','artifact'}
                and value['schemaVersion']==IMPORT_SCHEMA and value['projectId']=='binari')
        title=value['title']; source=value['source']; artifact=value['artifact']
        require(type(title) is str and 1<=len(title)<=120 and title.strip()==title
                and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',title)
                and (source is None or type(source) is dict and set(source)==SEPARATION_KEYS
                     and match(source['sourceOfficialRequestId'],OFFICIAL) and match(source['sourceSha256'],SHA))
                and type(artifact) is dict and set(artifact)=={'mimeType','sha256','bytes','base64'})
        # Container, channels, count and SHA are checked without transcoding.
        raw,info=wav_artifact(artifact,None)
        require(source is None or source['sourceSha256']!=info['sha256'])
        rid='audio.import.'+digest([IMPORT_SCHEMA,'binari',title,source,info['sha256']])
        meta={'schemaVersion':IMPORT_RESULT,'id':rid,'projectId':'binari','kind':'bgm','title':title,
              'provenance':{'mode':'owner-manual','source':source},'audio':{'path':'audio.wav',**info}}
        with self.store.lock():
            self.check_root()
            path=self.bgm_path(rid,write=False)
            if path.exists() or path.is_symlink():return self.existing(path,meta,raw)
            if source is not None:
                try:original,_=self.read_published_result(self.bgm_path(source['sourceOfficialRequestId']),
                                                         source['sourceOfficialRequestId'],original_only=True)
                except (FileNotFoundError,Conflict,ValueError,TypeError,KeyError) as exc:
                    raise Rejected('manual audio source unavailable') from exc
                require(original['audio']['sha256']==source['sourceSha256'])
            self.bgm_group(create=True)
            return self.publish_locked(path,meta,raw)

    def existing(self,path,meta,raw):
        if meta.get('kind')=='tts':
            self._package_head(path,'tts',meta['officialRequestId'])
        elif path.is_symlink() or not path.is_dir() or {p.name for p in path.iterdir()}!={'metadata.json','audio.wav'}:
            raise Conflict('audio existing result shape')
        persisted=bytes_of(path/'metadata.json',32768)
        previous=json.loads(persisted)
        if type(previous) is not dict or persisted!=encoded(previous):
            raise Conflict('audio result metadata invalid')
        time_key='publishedAt' if meta.get('schemaVersion')==IMPORT_RESULT else 'generatedAt'
        if (time_key in previous and (type(previous[time_key]) is not int or not 0<=previous[time_key]<=2**53-1)
            or time_key=='publishedAt' and time_key not in previous):
            raise Conflict('audio result timestamp invalid')
        if ((time_key in meta and previous.get(time_key)!=meta[time_key])
            or {k:v for k,v in previous.items() if k!=time_key}!={k:v for k,v in meta.items() if k!=time_key}
            or bytes_of(path/'audio.wav',MAX_WAV)!=raw):
            raise Conflict('audio result identity reused')
        fsync_dir(path);fsync_dir(path.parent)
        # A resultRef is the stable workflow receipt identifier, not a live URL.
        prefix=PROJECT+'tts/' if meta.get('kind')=='tts' else PREFIX+(path.parent.name+'/' if path.parent.name in ('bgm','effect') else '')
        return {'ok':True,'resultRef':prefix+(meta['id'] if time_key=='publishedAt' else meta['officialRequestId'])+'/metadata.json'}

    def tts_ready(self):
        with self.store.lock():
            self.check_root()
            return self.split_ready('tts')

    def tts_story_pin(self,value):
        require(type(value)is dict and set(value)=={'voiceId','sha256','storyId','lineId','lineTextSha256','directionSha256','actorId'}
                and all(match(value[k],OFFICIAL) for k in ('voiceId','storyId','actorId'))
                and all(match(value[k],SHA) for k in ('sha256','lineTextSha256','directionSha256'))
                and match(value['lineId'],CID))
        oid=value['voiceId']
        with self.store.lock():
            self.check_root()
            require(self._split_catalog_enabled('tts'))
            self._recover_split('tts')
            row=self._catalog('tts')['entries'].get(oid)
            if row is None:raise FileNotFoundError('story dialogue TTS not published')
            path=self._entry_path('tts',oid,row)
            require(self._package_head(path,'tts',oid,verify=True)==row['sha256'])
            meta=json.loads(bytes_of(path/'metadata.json',32768))
            require(meta.get('schemaVersion')=='ngs.audio-tts-dialogue-result.v1' and meta.get('ttsKind')=='dialogue' and
                    meta['audio']['sha256']==value['sha256'] and meta.get('story',{}).get('id')==value['storyId'] and
                    all(meta.get(k)==value[k] for k in ('lineId','lineTextSha256','actorId')) and
                    type(meta.get('direction')) is str and sha(meta['direction'].encode())==value['directionSha256'])
            return {'ok':True}

    def tts_voice_publish(self,value):
        require(type(value) is dict and set(value)=={'binding','artifact'})
        b,a=value['binding'],value['artifact']
        require(type(b) is dict and set(b)=={'officialRequestId','taskId','projectId','payloadSha256','title','voiceDirection','referenceText','language','model'}
                and b['model'] in ('qwen3-tts','voxcpm2')
                and b['projectId']=='binari' and b['language']=='ko' and match(b['officialRequestId'],OFFICIAL)
                and match(b['payloadSha256'],SHA)
                and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'tts_voice_generate'])
                and all(type(b[k]) is str and 0<len(b[k].encode('utf-8'))<=n and b[k].strip()==b[k]
                        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]",b[k])
                        for k,n in (('title',160),('voiceDirection',3200),('referenceText',1100)))
                and re.search('[가-힣]',b['referenceText']))
        require(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'} and type(a['bytes']) is int and a['bytes']<=EFFECT_LIMIT)
        raw,info=wav_artifact(a,None,tts=True)
        meta={'schemaVersion':'ngs.audio-tts-voice-result.v1','kind':'tts','ttsKind':'voice',**b,'audio':{'path':'audio.wav',**info}}
        with self.store.lock():
            self.check_root()
            require(self._split_catalog_enabled('tts'))
            self._recover_split('tts')
            path=self._split_root('tts')/b['officialRequestId']
            if path.exists() or path.is_symlink():return self.existing(path,meta,raw)
            return self.publish_locked(path,meta,raw)

    def tts_dialogue_publish(self,value):
        require(type(value) is dict and set(value)=={'binding','artifact'})
        b,a=value['binding'],value['artifact']
        def pin(p):return type(p) is dict and set(p)=={'id','sha256'} and match(p['id'],OFFICIAL) and match(p['sha256'],SHA)
        def text(t,n):return type(t) is str and 0<len(t.encode('utf-8'))<=n and t.strip()==t and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]",t)
        direct=type(b) is dict and b.get('mode')=='direct'
        fields={'officialRequestId','taskId','projectId','payloadSha256','actorId','npcId','voice','title','spokenText','direction','cue','language'}
        guided=type(b) is dict and ('performanceText' in b or 'guideSha256' in b)
        if guided:fields|={'performanceText','guideSha256'}
        extra={'performanceRequest'} if not direct and type(b) is dict and 'performanceRequest' in b else set()
        require(type(b) is dict and set(b)==fields|({'mode'} if direct else {'story','lineId','lineTextSha256'}|extra)
                and (not extra or text(b['performanceRequest'],3200))
                and b['projectId']=='binari' and b['language']=='ko' and match(b['officialRequestId'],OFFICIAL)
                and match(b['payloadSha256'],SHA) and match(b['actorId'],OFFICIAL) and match(b['npcId'],CID)
                and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'tts_dialogue_generate'])
                and pin(b['voice']) and text(b['title'],160) and text(b['spokenText'],3200)
                and not re.search(r"[\[\]\n\r\t]",b['spokenText'])
                and (re.search(r'[가-힣]',b['spokenText']) and (b['direction']=='' or text(b['direction'],16384 if type(b['direction']) is str and b['direction'].startswith('큐시트: ') else 3200)) if direct else
                     pin(b['story']) and match(b['lineId'],CID) and text(b['direction'],12000) and sha(b['spokenText'].encode())==b['lineTextSha256'])
                and type(b['cue']) is str and re.fullmatch(r"[A-Za-z][A-Za-z ,.'-]{0,94}[A-Za-z.]",b['cue']))
        require(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'} and type(a['bytes']) is int and a['bytes']<=EFFECT_LIMIT)
        exact_cue=direct and b['direction'].startswith('큐시트: ')
        require(not exact_cue or guided)
        if guided:
            tag=re.compile(r'(?<!\S)\[([A-Za-z]+(?:[ -][A-Za-z]+){0,3})\] ')
            performance=b['performanceText']
            require(text(performance,16384) and match(b['guideSha256'],SHA))
            tags=tag.findall(performance)
            require(len(tags)>=1 and all(len(t)<=32 for t in tags) and tags[0]==b['cue']
                    and tag.sub('',performance)==b['spokenText']
                    and (not exact_cue or b['direction'][len('큐시트: '):]==performance))
        raw,info=wav_artifact(a,None,tts=True)
        meta={'schemaVersion':'ngs.audio-tts-dialogue-result.v1','kind':'tts','ttsKind':'dialogue-direct' if direct else 'dialogue',**b,
              'audio':{'path':'audio.wav',**info}}
        with self.store.lock():
            self.check_root()
            require(self._split_catalog_enabled('tts'))
            self._recover_split('tts')
            require_published_tts(self._split_root('tts'),b['voice']['id'],b['voice']['sha256'],voice=True)
            oid=b['officialRequestId']; parent=b['voice']['id']
            row=self._catalog('tts')['entries'].get(oid)
            if row is not None:return self.existing(self._entry_path('tts',oid,row),meta,raw)
            if self._retired('tts',oid).exists():raise Conflict('TTS result already retired')
            path=self._entry_path('tts',oid,{'voiceId':parent},create=True)
            return self.publish_locked(path,meta,raw,voice_id=parent)

    def effect_publish(self,value):
        require(type(value) is dict and set(value)=={'binding','artifact'})
        b,a=value['binding'],value['artifact']
        fields={'officialRequestId','taskId','projectId','payloadSha256','kind','title','durationSeconds'}
        trimmed=type(b) is dict and 'trimmedDurationSeconds' in b
        require(type(b) is dict and set(b)==(fields|{'trimmedDurationSeconds'} if trimmed else fields)
                and b['projectId']=='binari' and match(b['officialRequestId'],OFFICIAL)
                and match(b['payloadSha256'],SHA) and b['kind']=='effect'
                and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'audio_effect_trim' if trimmed else 'audio_effect_generate'])
                and type(b['title']) is str and 1<=len(b['title'])<=120 and b['title']==b['title'].strip()
                and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]',b['title'])
                and type(b['durationSeconds']) in (float,int) and .25<=b['durationSeconds']<=8
                and type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'}
                and type(a['bytes']) is int and a['bytes']<=EFFECT_LIMIT)
        seconds=b.get('trimmedDurationSeconds',b['durationSeconds'])
        require(type(seconds) in (int,float) and 0<seconds<=b['durationSeconds']+.025)
        raw,info=wav_artifact(a,seconds,tolerance=1e-9 if trimmed else .025)
        meta={'schemaVersion':'workflow.audio-result.v1',**{k:b[k] for k in fields},'audio':{'path':'audio.wav',**info}}
        with self.store.lock():
            self.check_root()
            if self._split_catalog_enabled('effect'):
                self._recover_split('effect')
                group=self._split_root('effect')
            else:group=self.root/'effect'
            group.mkdir(exist_ok=True)
            if group.is_symlink() or group.resolve(strict=True)!=group or group.stat().st_dev!=(self.split_identities['effect'][0] if group==self.split.get('effect') else self.identity[0]):
                raise Conflict('effect group not canonical')
            fsync_dir(self.root)
            path=group/b['officialRequestId']
            if path.exists() or path.is_symlink():return self.existing(path,meta,raw)
            return self.publish_locked(path,meta,raw)

    def publish(self,value):
        require(type(value) is dict and set(value)=={'binding','source','artifact'})
        b=value['binding'];s=value['source']
        fields={'officialRequestId','taskId','projectId','payloadSha256','kind','title','conceptId','durationSeconds'}
        direct=type(b) is dict and b.get('conceptId')==DIRECT
        require(type(b) is dict and set(b)==(fields|{'directConceptSha256'} if direct else fields)
                and b['projectId']=='binari' and match(b['officialRequestId'],OFFICIAL) and match(b['taskId'],TASK)
                and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'audio_generate'])
                and match(b['payloadSha256'],SHA) and match(b['conceptId'],CID)
                and b['kind']=='bgm' and type(b['title']) is str and 1<=len(b['title'])<=120
                and (b['durationSeconds'] is None or type(b['durationSeconds']) in (int,float) and 10<=b['durationSeconds']<=30)
                and type(s) is dict and set(s)=={'conceptId','sectionSha256'} and s['conceptId']==b['conceptId'] and match(s['sectionSha256'],SHA))
        if direct:
            require(match(b['directConceptSha256'],SHA) and b['directConceptSha256']==s['sectionSha256'])
        raw,info=wav_artifact(value['artifact'],b['durationSeconds'])
        bpm=value['artifact'].get('bpm')
        meta={'schemaVersion':'workflow.audio-result.v1',**{k:b[k] for k in fields},'source':s,'bpm':bpm,'bpmBasis':'model' if bpm is not None else 'unavailable',
              'audio':{'path':'audio.wav',**info}}
        with self.store.lock():
            self.check_root()
            path=self.bgm_path(b['officialRequestId'],write=False)
            if path.exists() or path.is_symlink():return self.existing(path,meta,raw)
            if not direct:
                current=self.concept_locked(b['conceptId'])
                require(current['sectionSha256']==s['sectionSha256'])
            self.bgm_group(create=True)
            return self.publish_locked(path,meta,raw)

    def publish_locked(self,path,meta,raw,*,voice_id=None):
        meta['publishedAt' if meta.get('schemaVersion')==IMPORT_RESULT else 'generatedAt']=time.time_ns()//1_000_000
        kind=meta['kind'];oid=path.name
        modern=voice_id is not None or path.parent==self.split.get(kind)
        journal=(self._split_root(kind) if modern else path.parent)/'.catalog-txn.json'
        if modern:
            root=self._split_root(kind)
            self._recover_split(kind)
            require(len(self._catalog(kind)['entries'])<4096)
            if self._retired(kind,oid).exists():raise Conflict('audio catalog item already deleted')
            stage=self._safe_hidden(kind,'.locks')/('.stage-'+oid)
            if stage.is_symlink():raise Conflict('audio staging path linked')
            if stage.exists():shutil.rmtree(stage)
            stage.mkdir(mode=0o700)
        else:stage=Path(tempfile.mkdtemp(prefix='.audio-stage-',dir=path.parent))
        try:
            for name,data in (('audio.wav',raw),('metadata.json',encoded(meta))):
                with (stage/name).open('xb') as f:
                    f.write(data);f.flush();os.fsync(f.fileno())
            fsync_dir(stage)
            # Same lock is the only writer authority for this mounted root.
            if path.exists() or path.is_symlink():raise Conflict('audio result concurrently occupied')
            if modern:
                fsync_dir(stage.parent)
                self.store.write(journal,encoded({'op':'publish','id':oid,'sha256':sha(encoded(meta)),
                    **({'voiceId':voice_id} if voice_id is not None else {})}))
                self._recover_split(kind)
            else:os.rename(stage,path);fsync_dir(path.parent)
        finally:
            if stage.exists() and not (modern and journal.exists()):shutil.rmtree(stage)
        return self.existing(path,meta,raw)
