"""Verify active TTS pins and block retirement while canonical records still use them."""
import json
from pathlib import Path

from server import Conflict
from workflow_audio_store import OFFICIAL, bytes_of, match, sha
from single_target_delete import PinnedDeleteRejected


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
        item = root/oid
        if item.is_symlink():
            raise ValueError('linked TTS package')
        raw = bytes_of(item/'metadata.json', 32768)
        m = json.loads(raw)
        if (index['kind'] != 'tts' or index['entries'][oid]['sha256'] != sha(raw)
                or m['officialRequestId'] != oid or m['kind'] != 'tts' or m['projectId'] != 'binari'
                or m['audio']['sha256'] != digest
                or (m['ttsKind'] != 'voice' if voice else m['ttsKind'] not in ('dialogue','dialogue-direct'))):
            raise ValueError('TTS pin changed')
    except (OSError, ValueError, TypeError, KeyError, Conflict) as exc:
        raise Conflict('TTS reference not published') from exc


def assert_unused(cine, audio, oid):
    """Check heads, accepted publication journals, and existing derived speech."""
    from actor_store import canonical_read, read as read_actor, packet_ok as actor_packet, LIMIT as actor_limit
    from story_store import read as read_story, packet_ok as story_packet, LIMIT as story_limit
    for kind, read, valid_packet, limit, extract in (
        ('actor', read_actor, actor_packet, actor_limit, lambda m: [m['settings']['tts']['id']] if m['settings']['tts'] else []),
        ('story', read_story, story_packet, story_limit, lambda m: [x['voiceId'] for x in m['bindings']['tts']]),
    ):
        for group, pending in ((kind+'s' if kind=='actor' else 'stories', False), ('.'+kind+'-pending', True)):
            directory = cine.layout_path(group)
            if not directory.exists():
                continue
            for path in directory.iterdir():
                ident = path.stem if pending and path.suffix == '.json' else path.name if not pending else ''
                if not match(ident, OFFICIAL):
                    continue
                if pending:
                    pkt = canonical_read(cine, cine.layout_path(f'{group}/{ident}.json'), limit+1024)
                    if pkt is None:
                        continue
                    if not valid_packet(pkt) or pkt['state'][kind+'Id'] != ident:
                        raise Conflict('TTS reference journal invalid')
                    m = pkt['state']
                else:
                    m = read(cine, cine.layout_path(f'{group}/{ident}/metadata.json'), ident)
                    if m is None:
                        continue
                if oid in extract(m):
                    raise PinnedDeleteRejected('TTS used by '+kind)
    root = audio._split_root('tts')
    for ident, pin in audio._catalog('tts')['entries'].items():
        if ident == oid:
            continue
        if audio._package_head(root/ident,'tts',ident) != pin['sha256']:
            raise Conflict('TTS reference catalog changed')
        m = json.loads(bytes_of(root/ident/'metadata.json',32768))
        if (m.get('voice') or {}).get('id') == oid:
            raise PinnedDeleteRejected('TTS used by generated dialogue')
