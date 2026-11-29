"""Typed portable NGS title metadata contract (mirrored by the JS admission modules)."""
import json
import re

REQUEST='title.generate'
SCHEMA='ngs.title-generate.v1'
CONTENT='ngs.title-meta.v1'
TASK='title_metadata'
MAX_REV=2**53-2
LIMIT=16384
OFFICIAL=r'request\.official\.[a-f0-9]{64}'
AUDIO=r'(?:request\.official|audio\.import)\.[a-f0-9]{64}'
SHA=r'[a-f0-9]{64}'
LAYOUT={
 'leftRatio':1,'topRatio':1,'logoWidthRatio':1,'buttonWidthRatio':1,'maxLogoWidth':4096,
 'fallbackLogoHeight':1024,'minButtonWidth':4096,'maxButtonWidth':4096,'buttonHeightRatio':5,
 'buttonSpacing':512,'logoSpacing':512,'leftSafePadding':512,'topSafePadding':512,'bottomSafePadding':512,
 'revealRisePixels':512,'replayWidth':2048,'replayHeight':1024,'replayBottom':1024}
POSITIVE=('logoWidthRatio','buttonWidthRatio','maxLogoWidth','maxButtonWidth','buttonHeightRatio')

def keys(v,fields):return type(v) is dict and set(v)==set(fields)
def match(v,pattern):return type(v) is str and re.fullmatch(pattern,v) is not None
def num(v,a,b):return type(v) in (int,float) and a<=v<=b
def integer(v,a,b):return type(v) is int and a<=v<=b
def text(v,max_size,min_size=1):
    return (type(v) is str and min_size<=len(v)<=max_size and v==v.strip().strip('\ufeff').strip() and
            not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]',v))
def opt(v,fn):return v is None or fn(v)
def pin(v,pat=OFFICIAL):return keys(v,('id','sha256')) and match(v['id'],pat) and match(v['sha256'],SHA)
def typography(v):
    return (keys(v,('mode','fontSize','color','letterSpacing','alignment')) and
            v['mode'] in ('image','text','overlay') and integer(v['fontSize'],1,200) and
            match(v['color'],r'#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?') and num(v['letterSpacing'],-20,50) and
            v['alignment'] in ('left','center','right'))
def ease(v):return v in ('linear','smooth')
def fit(v):return v in ('cover','contain')
def layout(v):
    return (keys(v,LAYOUT) and all(num(v[k],0,max_value) for k,max_value in LAYOUT.items()) and
            all(v[k]>0 for k in POSITIVE) and v['maxButtonWidth']>=v['minButtonWidth'])
def background(v):
    return (keys(v,('sequence','fit','entryFit','entryFitSeconds','entryFitCurve','loopMode','framePercent','loopSpeed','fadeSeconds')) and
            pin(v['sequence']) and fit(v['fit']) and fit(v['entryFit']) and num(v['entryFitSeconds'],0,20) and
            ease(v['entryFitCurve']) and v['loopMode'] in ('loop','pingpong') and integer(v['framePercent'],0,100) and
            num(v['loopSpeed'],.05,8) and num(v['fadeSeconds'],0,20))
def opening(v):
    return (keys(v,('fadeSeconds','hudRevealSeconds','fadeCurve','hudRevealCurve')) and
            num(v['fadeSeconds'],0,20) and num(v['hudRevealSeconds'],0,10) and ease(v['fadeCurve']) and ease(v['hudRevealCurve']))
def closing(v):
    return (keys(v,('hudHideSeconds','hudHideCurve','fadeCurve','replayText')) and num(v['hudHideSeconds'],0,10) and
            ease(v['hudHideCurve']) and ease(v['fadeCurve']) and text(v['replayText'],50,0))
def bgm(v):
    return (keys(v,('asset','volume','loopMode')) and pin(v['asset'],AUDIO) and
            num(v['volume'],0,1) and v['loopMode'] in ('loop','once'))
def buttons(v):
    return (type(v) is list and 1<=len(v)<=2 and all(
        (keys(b,('action','text','asset','typography')) or keys(b,('action','text','asset','typography','sound'))) and
        b['action']==action and text(b['text'],50) and opt(b['asset'],pin) and typography(b['typography']) and
        opt(b.get('sound'),lambda s:keys(s,('asset','volume')) and pin(s['asset']) and num(s['volume'],0,1))
        for b,action in zip(v,('enter','quit'))))
def title_meta(v):
    return (keys(v,('schemaVersion','displayName','logo','background','bgm','buttons','titleTypography','opening','closing','layout')) and
            v['schemaVersion']==CONTENT and text(v['displayName'],80) and opt(v['logo'],pin) and background(v['background']) and
            opt(v['bgm'],bgm) and buttons(v['buttons']) and typography(v['titleTypography']) and opening(v['opening']) and
            closing(v['closing']) and layout(v['layout']))
def payload(v):
    return (keys(v,('schemaVersion','projectId','title','intent','content')) and v['schemaVersion']==SCHEMA and v['projectId']=='binari' and
            text(v['title'],80) and text(v['intent'],1200) and title_meta(v['content']) and v['title']==v['content']['displayName'])
def state(v):
    return (keys(v,('id','revision','officialRequestId','content')) and match(v['id'],OFFICIAL) and
            integer(v['revision'],1,MAX_REV) and match(v['officialRequestId'],OFFICIAL) and
            (v['id']==v['officialRequestId'])==(v['revision']==1) and title_meta(v['content']))
def wire(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def result_ref(aid,rev):return f'binari/ui/titles/{aid}/.revisions/{rev}.json'
