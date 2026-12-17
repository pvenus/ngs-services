#!/usr/bin/env python3
"""Submit a precompiled formal assembly snapshot to scoped Filex; never use from Unity."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'filex-writer'))
from assembly_store import manifest_objects, pin_valid

SCOPED = '/v1/scopes/cinematics/workflow/assemblies/runtime/'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Unexpected redirect from the local Filex writer.')


def publish(folder, origin, token, binding):
    if not re.fullmatch(r'http://127[.]0[.]0[.]1:[1-9][0-9]{0,4}', origin):
        raise ValueError('Filex writer origin must be loopback.')
    if not token or len(token) < 32 or not pin_valid(binding):
        raise ValueError('Missing scoped Filex bearer or exact assembly pin.')
    manifest = json.loads((folder/'preload-manifest.json').read_bytes())
    files, objects = manifest_objects(manifest)
    folder = folder.resolve(strict=True)
    cache = {}
    for path, row in files.items():
        target = folder / path
        if target.resolve(strict=True) != target or not target.is_file() or target.stat().st_size != row['bytes']:
            raise ValueError('Invalid compiled file: ' + path)
        if hashlib.sha256(target.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Compiled file differs from its preload digest: ' + path)
        cache.setdefault(row['sha256'], target)
    client = build_opener(ProxyHandler({}), NoRedirect())
    def request(operation, data):
        packet = json.dumps({**binding, **data}, separators=(',', ':')).encode()
        req = Request(origin + SCOPED + operation, data=packet,
                      headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        try:
            with client.open(req, timeout=120) as r:
                return json.loads(r.read(64 * 1024))
        except HTTPError as exc:
            with exc:
                val = json.loads(exc.read(8192))
            raise ValueError(f'Filex rejected {operation}: {val.get("error", exc.code)}') from exc
        except URLError as exc:
            raise ValueError('Authenticated Filex writer unavailable.') from exc
    for digest, size in objects.items():
        raw = cache[digest].read_bytes()
        reply = request('object', {'sha256': digest, 'bytes': size, 'base64': base64.b64encode(raw).decode('ascii')})
        if reply != {'sha256': digest, 'bytes': size}:
            raise ValueError('Filex object receipt mismatch.')
    reply = request('seal', {'manifest': manifest})
    if reply != {'sealed': True, **binding, 'files':len(files)}:
        raise ValueError('Filex seal receipt mismatch.')
    return reply


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder', type=Path)
    p.add_argument('--filex', required=True, help='loopback, e.g. http://127.0.0.1:8040')
    p.add_argument('--assembly', required=True)
    p.add_argument('--revision', required=True, type=int)
    p.add_argument('--request', required=True, help='exact official request ID for this revision')
    a = p.parse_args()
    try:
        result = publish(a.folder, a.filex, os.environ.get('NGS_FILEX_MEDIA_TOKEN'),
                         {'assemblyId': a.assembly, 'revision':a.revision, 'officialRequestId':a.request})
    except (ValueError, OSError) as exc:
        p.exit(1, str(exc) + '\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
