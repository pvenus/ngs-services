"""Owner-relative NPC image design rows and canonical path validation."""
import re
SHA=r'[a-f0-9]{64}'
ID=r'(?:original|(?:cutout|variant)-[a-f0-9]{64})'
PORTRAIT=r'named-portrait/[a-z0-9][a-z0-9_-]{0,47}|portrait/(?:representative|idle|combat)/portrait'
NPC=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'
OFFICIAL=r'request\.official\.[a-f0-9]{64}'
LIMIT=1024*1024
def match(v,p):return type(v)is str and re.fullmatch(p,v) is not None
def exact(v,k):return type(v)is dict and set(v)==set(k)
def check(ok):
    if not ok:raise ValueError('NPC_DESIGN_INVALID')
def slot(item):
    check(match(item,ID))
    return 'design/original/image.png' if item=='original' else 'design/variants/'+item+'/image.png'
def pin(v):return exact(v,('id','sha256')) and match(v['id'],ID) and match(v['sha256'],SHA)
def name(v):return type(v)is str and 1<=len(v)<=100 and v.strip()==v and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',v)
def design_manifest(npc,v):
    check(type(v)is dict and set(v)-{'legacy'}=={'npcId','original','variants'} and v['npcId']==npc and match(npc,NPC)
          and type(v['variants'])is list)
    original=v['original']
    check(exact(original,('id','sha256','name')) and original['id']=='original' and match(original['sha256'],SHA) and name(original['name']))
    seen={'original':original['sha256']}
    for row in v['variants']:
        check(type(row)is dict and set(row)-{'locked'}=={'id','sha256','name','source'} and match(row['id'],ID) and
              row['id'] not in seen and match(row['sha256'],SHA) and name(row['name']) and pin(row['source']) and
              seen.get(row['source']['id'])==row['source']['sha256'])
        locked=row['id'].startswith('cutout-')
        check((locked and row.get('locked') is True and row['source']['id']=='original') or
              (not locked and 'locked' not in row))
        seen[row['id']]=row['sha256']
    check(sum(p.get('locked')is True for p in v['variants'])==1)
    if 'legacy' in v:
        old=v['legacy'];check(exact(old,('representativeRequestId','assetId','sha256')) and
                               type(old['representativeRequestId'])is str and 1<=len(old['representativeRequestId'])<=150 and
                               old['assetId']==original['sha256']+'.png' and old['sha256']==original['sha256'])
    return [original,*v['variants']]
