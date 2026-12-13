"""Owner-relative NPC image design rows and canonical path validation."""
import re
SHA=r'[a-f0-9]{64}'
ID=r'(?:original|(?:cutout|variant)-[a-f0-9]{64})'
VARIANT=r'variant-[a-f0-9]{64}'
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
    check(type(v)is dict and set(v)-{'legacy','archivedSources'}=={'npcId','original','variants'} and v['npcId']==npc and match(npc,NPC)
          and type(v['variants'])is list)
    original=v['original']
    check(exact(original,('id','sha256','name')) and original['id']=='original' and match(original['sha256'],SHA) and name(original['name']))
    # Deleted source pins preserve provenance, but never own a file or become a live input again.
    archived=v.get('archivedSources',{})
    check(type(archived)is dict and ('archivedSources' not in v or bool(archived)) and
          all(match(item,VARIANT) and match(h,SHA) for item,h in archived.items()))
    seen={'original':original['sha256']}
    used_archived=set()
    for index,row in enumerate(v['variants']):
        check(type(row)is dict and set(row)-{'locked'}=={'id','sha256','name','source'} and match(row['id'],ID) and
              row['id'] not in seen and row['id'] not in archived and match(row['sha256'],SHA) and
              name(row['name']) and pin(row['source']))
        source=row['source']['id']; locked=index==0
        check((locked and row['id'].startswith('cutout-') and row.get('locked') is True and source=='original') or
              (not locked and match(row['id'],VARIANT) and 'locked' not in row and source!='original'))
        check(seen.get(source,archived.get(source))==row['source']['sha256'])
        if source in archived: used_archived.add(source)
        seen[row['id']]=row['sha256']
    check(bool(v['variants']) and used_archived==set(archived))
    if 'legacy' in v:
        old=v['legacy'];check(exact(old,('representativeRequestId','assetId','sha256')) and
                               type(old['representativeRequestId'])is str and 1<=len(old['representativeRequestId'])<=150 and
                               old['assetId']==original['sha256']+'.png' and old['sha256']==original['sha256'])
    return [original,*v['variants']]
