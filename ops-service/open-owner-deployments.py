#!/usr/bin/env python3
"""Open the owner-local OPS page without putting the saved key in a URL or argv."""
import hashlib
import hmac
import http.client
import json
from pathlib import Path
import re
import subprocess

from deploy_control import bounded_private, secure_directory


ORIGIN = 'http://127.0.0.1:8090'
ROOT = Path.home() / 'Workspaces/OPS/runtime/deploy-control'
TICKET = re.compile(r'[0-9a-f]{64}\Z')


def session(payload, expected):
    # Fixed numeric loopback, no redirects, proxy environment, or URL credentials.
    conn = http.client.HTTPConnection('127.0.0.1', 8090, timeout=5)
    try:
        conn.request('POST','/api/deployments/session',json.dumps(payload),
                     {'Origin':ORIGIN,'Sec-Fetch-Site':'same-origin','Content-Type':'application/json'})
        reply=conn.getresponse()
        wire=reply.read(1025)
        if reply.status!=200 or len(wire)>1024:
            raise ValueError('Bootstrap unavailable')
        record=json.loads(wire)
        if type(record) is not dict or set(record)!={expected} or not TICKET.fullmatch(record.get(expected,'')):
            raise ValueError('Invalid bootstrap')
        return record[expected]
    finally:
        conn.close()


def mint(root):
    secure_directory(root)
    key = bounded_private(root/'owner-key', 65).decode('ascii').removesuffix('\n')
    if not TICKET.fullmatch(key):
        raise ValueError('Invalid owner key')
    challenge=session({'action':'begin-browser-bootstrap'},'challenge')
    proof=hmac.new(key.encode('ascii'),b'ops-owner-launcher.v1:'+challenge.encode('ascii'),hashlib.sha256).hexdigest()
    return session({'action':'mint-browser-bootstrap','challenge':challenge,'proof':proof},'browserBootstrap')


def open_owner(root=ROOT):
    ticket=mint(root)
    # AppleScript receives a strictly constructed URL on stdin, not argv.
    script=f'open location "{ORIGIN}/deployments#owner-bootstrap={ticket}"\n'
    subprocess.run(['/usr/bin/osascript','-'],input=script,text=True,check=True,timeout=8,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


if __name__=='__main__':
    try:
        open_owner()
    except (OSError, ValueError, TypeError, http.client.HTTPException, subprocess.SubprocessError):
        raise SystemExit('OPS 소유자 세션을 열지 못했습니다. 로컬 OPS 상태를 확인해 주세요.') from None
