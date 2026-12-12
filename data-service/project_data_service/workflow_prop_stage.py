"""Existing PDS loopback boundary for prop-only, claim-bound intermediate receipts."""
import base64
import logging
import sqlite3
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

from .workflow_save_reservation import save_handoff,inspect_save,SaveCheckBusy,SaveReservation
from .filex_read import digest
from .workflow_delete_claim import ClaimDenied
from .prop_package_contract import sha,all_media
from .prop_scale import derive
from .prop_design_context import PropDesignContext
from .prop_stage_claim import (
    APPEND,BASE,DESIGN,DETAIL,GENERATE,MOTION,MOTION_DETAIL,MOTION_PIXEL,PIXEL,PIXEL_SOURCE,PIXEL_DETAIL,SPIRIT,PUBLISH,SCALE,SCALE_KEYS,SCALE_REPLACE_PUBLISH,
    PropClaimAuthority,ref_name,task_id,valid_ref,
)
from .prop_stage_store import PropStageStore,STAGES
from .workflow_motion_2d import strict_json
from .workflow_prop_package import Denied,Stale,WRITER,keys,need

STAGE='/v1/props/ownership/workflow-stage'
DESIGN_ROUTE='/v1/props/ownership/workflow-design'
ROUTES=(STAGE,STAGE+'/read',STAGE+'/asset',STAGE+'/receipt',STAGE+'/reconcile-absent',DESIGN_ROUTE,DESIGN_ROUTE+'/read')
MAX_BODY=57*1024*1024
MAX_IMAGE_REFERENCE=8*1024*1024
ORPHAN_MIN_AGE_MS=10*60_000
LOG=logging.getLogger(__name__)

class Waiting(ValueError):pass
class ReceiptUncertain(ValueError):pass
DERIVATION_STAGES=(DETAIL,PIXEL_DETAIL,PIXEL,SPIRIT,MOTION_DETAIL,MOTION_PIXEL)
class ReferenceChanged(ValueError):pass
def _source(t):return {k:t[k] for k in ('taskId','resultRef')}
def _replace_scales(rows):return rows[PUBLISH]['task_type']==SCALE_REPLACE_PUBLISH
def _pointer(p):return {'revision':p['revision'],'sha256':p['sha256']} if p else None

def rect(r,canvas,action):
    if r is None:return None
    x=r['xPermille']*canvas['width']//1000;y=r['yPermille']*canvas['height']//1000
    far_x=((r['xPermille']+r['widthPermille'])*canvas['width']+999)//1000
    far_y=((r['yPermille']+r['heightPermille'])*canvas['height']+999)//1000
    return {'action':action,'x':x,'y':y,'width':far_x-x,'height':far_y-y}

def expected_interaction(design,media):
    return {'pixelOpen':rect(design['interaction']['pixelOpen'],media['pixel'],'open') if 'pixel' in media else None,
            'detailTrigger':rect(design['interaction']['detailTrigger'],media['detail'],'activate')}

def canvas_of(m):return {k:m[k] for k in ('width','height')}
def half_canvas(m):
    # Same integer half-size policy as the staged postprocess port (max 512).
    w,h=m['width'],m['height'];den=max(2,max(w,h)/512)
    return {'width':max(12,int(w/den+0.5)),'height':max(12,int(h/den+0.5))}

def fifth_canvas(m):
    return {k:(m[k]+2)//5 for k in ('width','height')}

class RealPropAuthority:
    """Private Planner authority injected into WorkflowPropPackage and every stage."""
    def __init__(self,planner,staging,concept,writer,*,motion_enabled=False,append_readiness=None):
        need(isinstance(planner,PropClaimAuthority) and isinstance(staging,PropStageStore) and
             isinstance(concept,PropDesignContext) and callable(writer))
        self.planner,self.staging,self.concept,self.writer=planner,staging,concept,writer
        self.motion_enabled=motion_enabled is True
        self.append_readiness=append_readiness

    def require_mode(self,run,p):
        if run['request_type']==APPEND:
            # Production append jobs are admitted only with live readiness.
            # A later idle/probe expiry must not prevent an already-rendered
            # job from completing its verified CPU assets and publication.
            need(self.motion_enabled or callable(self.append_readiness))
        else:need(self.motion_enabled or p.get('motion','still')=='still')

    def package_modes(self):
        modes=['still']
        if callable(self.append_readiness) and self.append_readiness() is True:modes.append('append-animation')
        return modes

    def readiness(self):
        with self.planner.claim.snapshot():pass
        self.staging._root()
        return callable(getattr(self.writer,'ready',None)) and self.writer.ready() is True and bool(self.concept.read('binari'))

    def stored(self,run,rows,key):
        r=rows[key]
        if r['status']!='completed':raise Waiting()
        need(valid_ref(key,r['result_ref']))
        return self.staging.get(run['official_request_id'],r['task_id'],key,r['result_ref'])

    def current_source(self,p,kind):
        if kind not in (APPEND,SCALE):return None
        head=self.writer(WRITER+'/head',{'propId':p['propId']})['pointer']
        if _pointer(head)!=p['source']:raise Stale()
        prior=self.writer(WRITER+'/read',{'propId':p['propId'],**p['source']})['manifest']
        if kind==APPEND and any(a['id']==p['motionId'] for a in prior['animations']):raise Stale()
        return prior

    def context(self,p,kind):
        self.current_source(p,kind)
        context=self.concept.read('binari')
        if context['contextSha256']!=p['designContextSha256']:raise Stale()
        return context

    @contextmanager
    def snapshot(self,claim):
        with self.planner.selected(claim,(PUBLISH,)) as (run,p,rows,key), save_handoff(self.planner.claim,claim):
            self.require_mode(run,p)
            # Claim checks and save reservation precede the Filex operations.
            members=[];records={}
            for k,r in rows.items():
                if k==PUBLISH:continue
                a=self.stored(run,rows,k);records[k]=a
                members.append({'key':k,'taskId':a['taskId'],'ref':a['resultRef']})
            kind=run['request_type']
            def prepare(m,prior,head,*,replayed=False):
                need(m['propId']==p['propId'] and m['officialRequestId']==run['official_request_id'] and
                     m['requestSha256']==run['payload_sha256'] and head==p.get('source'))
                scope={'officialRequestId':m['officialRequestId'],'projectId':'binari','propId':m['propId'],'requestSha256':m['requestSha256']}
                def source(k):return _source(records[k])
                for k,record in records.items():
                    line=record['lineage']
                    if k==DESIGN:need(line is None)
                    elif k==BASE:need(line=={'design':source(DESIGN)})
                    elif k==PIXEL_SOURCE:need(line=={'design':source(DESIGN),'source':source(DETAIL)})
                    elif k==PIXEL_DETAIL:need(line=={'source':source(PIXEL_SOURCE)})
                    elif k==PIXEL and PIXEL_DETAIL in records:
                        need(line=={'source':source(PIXEL_DETAIL),'geometry':source(DETAIL)})
                    elif k in (DETAIL,PIXEL,SPIRIT):need(line=={'source':source(BASE if k==DETAIL else DETAIL)})
                    elif k in SCALE_KEYS:
                        need(line==({'package':p['source']} if kind==SCALE else
                          {'pixel':source(PIXEL_DETAIL),'spirit':source(DETAIL)}))
                    elif k==MOTION:
                        need(line==({'package':p['source']} if kind==APPEND else {'source':source(BASE)}))
                    elif k in (MOTION_DETAIL,MOTION_PIXEL):
                        lane='detail' if k==MOTION_DETAIL else 'pixel'
                        dep=MOTION if k==MOTION_DETAIL else MOTION_DETAIL
                        geom=DETAIL if k==MOTION_DETAIL else PIXEL
                        geometry={**p['source'],'media':prior['media'][lane]} if kind==APPEND else {
                            **source(geom),'media':records[geom]['artifact']}
                        need(line=={'source':source(dep),'geometry':geometry})
                for k in (PIXEL_SOURCE,PIXEL_DETAIL):
                    if k in records and not replayed:
                        member=records[k]
                        self.staging.bytes(run['official_request_id'],member['taskId'],k,member['resultRef'])
                if kind==APPEND:
                    clips=m.get('animations')
                    need(prior is not None and type(clips)is list and bool(clips) and type(clips[-1])is dict and
                         clips[-1].get('title')==p['motionId'])
                    scope.update(operation='append-animation',source=p['source'],animationId=p['motionId'])
                elif kind==SCALE:
                    need(prior is not None)
                    scope.update(operation='replace-scales' if _replace_scales(rows) else 'append-scales',
                                 source=p['source'],scalePercents=p['scalePercents'])
                else:
                    # A superseded design pin must not silently become a published bundle.
                    if not replayed:
                        actual=self.concept.read('binari')
                        if actual['contextSha256']!=p['designContextSha256']:raise Stale()
                    mode=p.get('motion','still')
                    scope.update(designContextSha256=p['designContextSha256'],motion=mode)
                    design=self.stored(run,rows,DESIGN)['artifact']
                    need(m['title']==design['title'] and m['interaction']==expected_interaction(design,m['media']))
                    if 'presentationProfile' in p:scope['presentationProfile']=p['presentationProfile']
                    ref=p.get('reference',{})
                    source_prop=ref.get('prop',ref if 'propId' in ref else None) if p.get('presentationProfile')=='original' else None
                    need(m.get('sourceProp')==source_prop)
                    if source_prop:scope['sourceProp']=source_prop
                    if 'scalePercents' in p:scope['scalePercents']=p['scalePercents']
                d=digest(m);return {'scope':scope,'members':members,'manifestSha256':d,'resultRef':ref_name(PUBLISH,d)}
            yield prepare

    def prepare_manifest(self,claim):
        with self.planner.selected(claim,(PUBLISH,)) as (run,p,rows,key):
            kind=run['request_type']
            self.require_mode(run,p)
            need(kind in (APPEND,SCALE) or kind==GENERATE and p.get('motion','still')=='still')
            if kind==SCALE:
                prior=self.current_source(p,kind)
                variants,_,_=self.derive_scales(run,rows,p,prior,read_bytes=False)
                return {**prior,'revision':prior['revision']+1,'officialRequestId':run['official_request_id'],
                        'requestSha256':run['payload_sha256'],'parentSha256':p['source']['sha256'],'scaleVariants':variants}
            if kind==APPEND:
                pin={'propId':p['propId'],**p['source']}
                prior=self.writer(WRITER+'/read',pin)['manifest']
                if any(a['id']==p['motionId'] for a in prior['animations']):raise Stale()
                media={lane:self.stored(run,rows,k)['artifact']
                       for lane,k in (('detail',MOTION_DETAIL),('pixel',MOTION_PIXEL))}
                clip={'id':p['motionId'],'title':p['motionId'],'officialRequestId':run['official_request_id'],
                      'requestSha256':run['payload_sha256'],'media':media}
                prepared={**prior,'revision':prior['revision']+1,'officialRequestId':run['official_request_id'],
                          'requestSha256':run['payload_sha256'],'parentSha256':p['source']['sha256'],
                          'animations':[*prior['animations'],clip]}
                head=self.writer(WRITER+'/head',{'propId':p['propId']})['pointer']
                if _pointer(head)!=p['source']:
                    try:
                        existing=self.writer(WRITER+'/read',{'propId':p['propId'],'revision':prepared['revision'],
                                                             'sha256':digest(prepared)})['manifest']
                    except FileNotFoundError:raise Stale() from None
                    need(existing==prepared)
                return prepared
            # Read every exact static stage artifact; the full publish path
            # independently revalidates all lineage and raw hashes under CAS.
            media={lane:self.stored(run,rows,k)['artifact'] for lane,k in
                   (('detail',DETAIL),('pixel',PIXEL),('spirit',SPIRIT)) if k in rows}
            design=self.stored(run,rows,DESIGN)['artifact']
            out={'schemaVersion':'ngs.prop-package.v1','projectId':'binari','propId':p['propId'],
                'revision':1,'officialRequestId':run['official_request_id'],
                'requestSha256':run['payload_sha256'],'designContextSha256':p['designContextSha256'],'title':design['title'],
                'parentSha256':None,'media':media,'animations':[],
                'interaction':expected_interaction(design,media)}
            ref=p.get('reference',{})
            source_prop=ref.get('prop',ref if 'propId' in ref else None) if p.get('presentationProfile')=='original' else None
            if source_prop:out['sourceProp']=source_prop
            if 'scalePercents' in p:
                variants,_,basis=self.derive_scales(run,rows,p,read_bytes=False)
                out['scaleVariants']=variants
                if basis:out['scaleSourcePixel']=basis
            return out

    def scale_inputs(self,run,rows,p,prior):
        def staged(key):
            r=self.stored(run,rows,key)
            return (self.staging.bytes(run['official_request_id'],r['taskId'],key,r['resultRef']),r['artifact'])
        if prior is not None:
            pin={'propId':p['propId'],**p['source']}
            def saved(a):
                data=self.writer(WRITER+'/asset',{'pin':pin,'assetId':a['assetId']})
                return (base64.b64decode(data['base64'],validate=True),a)
            old=prior.get('scaleVariants',[])
            if not _replace_scales(rows) and any(v['scalePercent'] in p['scalePercents'] for v in old):raise Stale()
            basis=prior.get('scaleSourcePixel')
            spirit=saved(prior['media']['detail'])
            pixel=saved(basis or prior['media']['pixel']) if basis or 'pixel' in prior['media'] else spirit
        else:
            old=[]
            pixel=staged(PIXEL_DETAIL if PIXEL_DETAIL in rows else PIXEL)
            spirit=staged(DETAIL)
            basis=pixel[1] if PIXEL_DETAIL in rows else None
        return old,pixel,spirit,basis

    def derive_scale_task(self,claim):
        with self.planner.selected(claim,SCALE_KEYS) as (run,p,rows,key), save_handoff(self.planner.claim,claim):
            self.require_mode(run,p)
            kind=run['request_type'];prior=self.current_source(p,kind)
            info=strict_json(rows[key]['task_input'].encode())
            n=info['scalePercent']
            _,pixel,spirit,_=self.scale_inputs(run,rows,p,prior)
            [variant],assets=derive(spirit[1],{'pixel':pixel,'spirit':spirit},[n])
            lineage={'package':p['source']} if prior is not None else {
                'pixel':_source(self.stored(run,rows,PIXEL_DETAIL)),'spirit':_source(self.stored(run,rows,DETAIL))}
            return self.staging.put(run['official_request_id'],claim['taskId'],key,variant,info,lineage=lineage,scale_assets=assets)

    def derive_scales(self,run,rows,p,prior=None,*,read_bytes=True):
        stage_keys=[k for k in rows if k in SCALE_KEYS]
        if not stage_keys:
            # Already queued/published runs continue to use their historical graph.
            old,pixel,spirit,basis=self.scale_inputs(run,rows,p,prior)
            variant,raw=derive(spirit[1],{'pixel':pixel,'spirit':spirit},p['scalePercents'])
            if prior is None and basis:raw[basis['assetId']]=pixel[0]
        else:
            old=prior.get('scaleVariants',[]) if prior is not None else []
            if not _replace_scales(rows) and any(v['scalePercent'] in p['scalePercents'] for v in old):raise Stale()
            basis=prior.get('scaleSourcePixel') if prior is not None else self.stored(run,rows,PIXEL_DETAIL)['artifact']
            oid=run['official_request_id'];variant=[];raw={}
            for k in stage_keys:
                a=self.stored(run,rows,k);desc=a['artifact']
                need(k==f"prop_scale_{desc['scalePercent']:03d}")
                variant.append(desc)
                if read_bytes:
                    for lane in ('pixel','spirit'):
                        raw[desc[lane]['assetId']]=self.staging.bytes(oid,a['taskId'],k,a['resultRef'],lane)
            if read_bytes and prior is None:
                a=self.stored(run,rows,PIXEL_DETAIL)
                raw[basis['assetId']]=self.staging.bytes(oid,a['taskId'],PIXEL_DETAIL,a['resultRef'])
        pairs={v['scalePercent']:v for v in (*old,*variant)}
        return [pairs[n] for n in sorted(pairs)],raw,basis

    def read_media(self,claim,c,m,prior):
        # Caller still holds a verified snapshot; read only exact final member
        # bytes, never a process-global cache or caller filesystem path.
        oid=claim['officialRequestId'];op=c['scope'].get('operation');groups=[]
        if op not in ('append-animation','append-scales','replace-scales'):
            groups.append((m['media'],[(lane,k) for lane,k in (('detail',DETAIL),('pixel',PIXEL),('spirit',SPIRIT)) if lane in m['media']]))
        if op=='append-animation' or c['scope'].get('motion')=='subtle':
            groups.append((m['animations'][-1]['media'],(('detail',MOTION_DETAIL),('pixel',MOTION_PIXEL))))
        members={r['key']:r for r in c['members']};media={}
        for group,lanes in groups:
            for lane,k in lanes:
                r=members[k];v=self.staging.get(oid,r['taskId'],k,r['ref'])
                need(v['artifact']==group[lane])
                if op=='append-animation':
                    same=[a for key,a in all_media(prior).items() if key==v['artifact']['assetId']]
                    if same:
                        need(all(a==v['artifact'] for a in same));continue
                data=self.staging.bytes(oid,r['taskId'],k,r['ref'])
                media[v['artifact']['assetId']]=base64.b64encode(data).decode()
        if 'scalePercents' in c['scope']:
            with self.planner.selected(claim,(PUBLISH,)) as (run,p,rows,key):
                pass
            variants,raw,basis=self.derive_scales(run,rows,p,prior)
            need(m.get('scaleVariants')==variants and m.get('scaleSourcePixel')==basis)
            existing=all_media(prior) if prior is not None else {}
            media.update({k:base64.b64encode(v).decode() for k,v in raw.items() if (op=='replace-scales' or k not in existing) and k not in media})
        return media

    def authorize_read(self,operation,packet):
        # No free prop catalog through this private worker authority. Current
        # browser catalog is the ordinary authenticated replica read.
        need(operation in ('read','asset'))
        self.planner.authorized_pin(packet['pin'] if operation=='asset' else packet)

    def reference_artifact(self,pin):
        # References come only from the exact active CREATE claim, never paths,
        # arbitrary uploads or a current-version substitution.
        if keys(pin,('backgroundLayer','prop')):
            scene=self.reference_artifact({'backgroundLayer':pin['backgroundLayer']})
            prop=self.reference_artifact(pin['prop'])
            if sum(len(item['base64']) for item in (scene,prop)) > 4*((MAX_IMAGE_REFERENCE+2)//3):
                raise ReferenceChanged()
            return {'pin':pin,'background':scene,'prop':prop}
        if keys(pin,('backgroundLayer',)):
            from .filex_writer_binding import writer as connect
            from .workflow_framework import PROP_BACKGROUND_REFERENCE_READ,prop_background_reference_reader
            layer=pin['backgroundLayer'];scene_sha=layer['sha256']
            try:
                with prop_background_reference_reader(),connect('cinematics') as tx:
                    scene=tx.call('POST',PROP_BACKGROUND_REFERENCE_READ,layer,missing=True)
                raw=base64.b64decode(scene['base64'],validate=True)
                need(scene['sha256']==scene_sha and 33<=len(raw)<=MAX_IMAGE_REFERENCE and
                     raw.startswith(b'\x89PNG\r\n\x1a\n') and sha(raw)==scene_sha)
            except (ValueError,FileNotFoundError,KeyError,TypeError):
                raise ReferenceChanged() from None
            return {'pin':pin,'assetId':scene_sha+'.png','sha256':scene_sha,'base64':scene['base64']}
        def confirm_head():
            if _pointer(self.writer(WRITER+'/head',{'propId':pin['propId']})['pointer']) != {
                    'revision':pin['revision'],'sha256':pin['sha256']}:
                raise ReferenceChanged()
        confirm_head()
        try:
            manifest=self.writer(WRITER+'/read',pin)['manifest']
            need(manifest['propId']==pin['propId'] and manifest['revision']==pin['revision'] and
                 digest(manifest)==pin['sha256'])
            need(not manifest.get('sourceProp'))
            m=manifest['media']['detail']
            need(m['mediaType']=='image/png' and 0<m['bytes']<=MAX_IMAGE_REFERENCE and m['assetId']==m['sha256']+'.png')
            asset=self.writer(WRITER+'/asset',{'pin':pin,'assetId':m['assetId']})
            raw=base64.b64decode(asset['base64'],validate=True)
            need(len(raw)==m['bytes'] and raw.startswith(b'\x89PNG\r\n\x1a\n') and
                 asset['sha256']==m['sha256']==sha(raw))
        except FileNotFoundError:raise ReferenceChanged() from None
        confirm_head()
        return {'pin':pin,'assetId':m['assetId'],'sha256':m['sha256'],'base64':asset['base64']}

    def details(self,run,p,rows,key):
        kind=run['request_type'];prior=self.current_source(p,kind)
        # The Planner authenticated the full payload hash. Runtime prep and the
        # geometry lane consume the same optional policy without altering the DAG,
        # its stored task inputs, or the immutable Filex manifest schema.
        profile={'renderProfile':p['renderProfile']} if kind==APPEND and 'renderProfile' in p else {}
        def get(k):return self.stored(run,rows,k)
        if key==DESIGN:return None
        if key==BASE:
            out={'design':get(DESIGN),'context':self.context(p,kind)}
            if kind==GENERATE and 'reference' in p:out['reference']=self.reference_artifact(p['reference'])
            return out
        if key==MOTION:
            if kind==APPEND:
                return {'package':p['source'],'media':prior['media']['detail'],'motionPrompt':p['prompt'],**profile}
            return {'source':_source(get(BASE)),'media':get(BASE)['artifact'],'motionPrompt':get(DESIGN)['artifact']['motionPrompt']}
        if key==PIXEL_SOURCE:
            src=get(DETAIL);media=src['artifact']
            return {'design':get(DESIGN),'context':self.context(p,kind),'source':_source(src),
                    'media':{k:media[k] for k in ('sha256','bytes','width','height','mediaType')},'canvas':canvas_of(media)}
        if key in (DETAIL,PIXEL_DETAIL,PIXEL,SPIRIT):
            v2_pixel=key==PIXEL and PIXEL_DETAIL in rows
            dep=BASE if key==DETAIL else PIXEL_SOURCE if key==PIXEL_DETAIL else PIXEL_DETAIL if v2_pixel else DETAIL
            src=get(dep);media=src['artifact']
            geo=get(DETAIL)['artifact'] if v2_pixel else media
            canvas=canvas_of(media) if key in (DETAIL,PIXEL_DETAIL) else fifth_canvas(geo) if 'presentationProfile' in p else half_canvas(geo)
            return {'source':_source(src),'canvas':canvas,'media':media}
        src=get(MOTION if key==MOTION_DETAIL else MOTION_DETAIL)
        lane='detail' if key==MOTION_DETAIL else 'pixel'
        if kind==APPEND:
            media=prior['media'][lane];geometry={**p['source'],'media':media}
        else:
            g=get(DETAIL if key==MOTION_DETAIL else PIXEL);media=g['artifact'];geometry={**_source(g),'media':media}
        return {'source':_source(src),'canvas':canvas_of(media),
                'manifest' if key==MOTION_DETAIL else 'media':src['artifact'],'geometry':geometry,
                **(profile if key==MOTION_DETAIL else {})}

    def read_stage(self,claim,design_only):
        with self.planner.selected(claim,(DESIGN,) if design_only else tuple(k for k in STAGES if k!=DESIGN)) as (run,p,rows,key):
            self.require_mode(run,p)
            if key==DESIGN:return {'context':self.context(p,run['request_type']), 'input':strict_json(rows[key]['task_input'].encode())}
            return self.details(run,p,rows,key)

    def _require_stage_absence(self,oid,task,row):
        target=self.staging._closed_path(oid,task)
        if 'save_started_at' not in row or row['save_started_at'] is not None:
            raise ReceiptUncertain()
        try:
            target.lstat()
        except FileNotFoundError:
            if target.parent.is_dir() and any(target.parent.glob('.pending-*')):
                raise ReceiptUncertain()
            return
        raise ReceiptUncertain()

    def reconcile_absent_derivative(self,claim,*,motion=False):
        # Operator action on one exact, stale, unpublished stage only. A
        # running save, a stage tree, or a moved claim refuses the action.
        stages=(MOTION,) if motion else DERIVATION_STAGES
        worker='animation' if motion else 'postprocess'
        with self.planner.selected(claim,stages):pass
        now=int(time.time()*1000)
        if now-claim['claimStamp']<ORPHAN_MIN_AGE_MS:
            raise ReceiptUncertain()
        with inspect_save(claim['taskId']), self.planner.selected(claim,stages) as (run,_,rows,key):
            need(not motion or run['request_type']==APPEND)
            oid,task=run['official_request_id'],claim['taskId']
            self._require_stage_absence(oid,task,rows[key])
            writer=SaveReservation(self.planner.claim,claim)
            changed=writer._change("""UPDATE workflow_tasks
                SET status='failed',retry_count=retry_limit,updated_at=?
                WHERE task_id=? AND official_request_id=? AND task_key=? AND worker_type=?
                  AND status='running' AND updated_at=? AND result_ref IS NULL AND save_started_at IS NULL
                  AND EXISTS (SELECT 1 FROM workflow_runs r WHERE r.official_request_id=workflow_tasks.official_request_id
                    AND r.project_id='binari' AND r.state='planned' AND r.reason IS NULL AND r.payload_sha256=?)""",
                (now,task,oid,key,worker,claim['claimStamp'],claim['payloadSha256']))
            if changed!=1:
                raise ReceiptUncertain()
            LOG.warning('prop stage reconciled request=%s task=%s key=%s at=%s cause=confirmed_unpublished_orphan',
                        oid,task,key,now)
            return {'status':'failed','reason':'confirmed_unpublished_orphan','taskId':task,'revision':now}

    def stage_receipt(self,claim,result_ref):
        # An initial claim check bounds the mutex key to an exact active task.
        with self.planner.selected(claim,DERIVATION_STAGES):pass
        with inspect_save(claim['taskId']), self.planner.selected(claim,DERIVATION_STAGES) as (run,_,rows,key):
            need(valid_ref(key,result_ref))
            oid,task=run['official_request_id'],claim['taskId']
            target=self.staging._closed_path(oid,task)
            try:
                target.lstat()
            except FileNotFoundError:
                self._require_stage_absence(oid,task,rows[key])
                return {'status':'absent'}
            try:
                self.staging.bytes(oid,task,key,result_ref)
            except (FileNotFoundError,ValueError,OSError,KeyError,TypeError):
                raise ReceiptUncertain() from None
            return {'status':'committed','resultRef':result_ref}

    def stage(self,claim,artifact,design_only):
        with self.planner.selected(claim,(DESIGN,) if design_only else tuple(k for k in STAGES if k!=DESIGN)) as (run,p,rows,key), save_handoff(self.planner.claim,claim):
            self.require_mode(run,p);small=False
            input=strict_json(rows[key]['task_input'].encode())
            if key==DESIGN:
                self.context(p,run['request_type']);lineage=None
            else:
                line=self.details(run,p,rows,key)
                lineage={k:line[k] for k in ('source','geometry','package') if k in line}
                if key==BASE:lineage={'design':_source(line['design'])}
                if key==PIXEL_SOURCE:
                    lineage={'design':_source(line['design']),'source':line['source']}
                    need(type(artifact)is dict and type(artifact.get('media'))is dict and
                         all(artifact['media'].get(k)==line['canvas'][k] for k in ('width','height')))
                if key==PIXEL and PIXEL_DETAIL in rows:lineage['geometry']=_source(self.stored(run,rows,DETAIL))
                if key in (DETAIL,PIXEL_DETAIL,PIXEL,SPIRIT,MOTION_DETAIL,MOTION_PIXEL):
                    need(type(artifact)is dict and type(artifact.get('media'))is dict and
                         all(artifact['media'].get(k)==line['canvas'][k] for k in ('width','height')))
                    times=line['manifest']['frameDurationsMs'] if key==MOTION_DETAIL else line['media'].get('frameDurationsMs',[]) if key==MOTION_PIXEL else []
                    need(artifact['media'].get('frameDurationsMs')==times)
                    small=key in (PIXEL,SPIRIT,MOTION_PIXEL) and min(line['canvas'].values())<12
            return self.staging.put(run['official_request_id'],claim['taskId'],key,artifact,input,lineage=lineage,small=small)

    def stage_asset(self,claim,purpose,index):
        need(purpose in ('input','geometry'))
        with self.planner.selected(claim,(MOTION,DETAIL,PIXEL_SOURCE,PIXEL_DETAIL,PIXEL,SPIRIT,MOTION_DETAIL,MOTION_PIXEL)) as (run,p,rows,key):
            self.require_mode(run,p)
            info=self.details(run,p,rows,key);kind=run['request_type'];oid=run['official_request_id']
            if purpose=='geometry':
                need(index is None and 'geometry' in info);g=info['geometry'];m=g['media']
                if kind==APPEND:
                    file=self.writer(WRITER+'/asset',{'pin':{'propId':p['propId'],**p['source']},'assetId':m['assetId']})
                    raw=base64.b64decode(file['base64'],validate=True);need(file['sha256']==m['sha256'] and len(raw)==m['bytes'])
                    need(sha(raw)==m['sha256']);return raw,m['mediaType']
                source=DETAIL if key==MOTION_DETAIL else PIXEL
            elif key==MOTION and kind==APPEND:
                need(index is None);m=info['media']
                file=self.writer(WRITER+'/asset',{'pin':{'propId':p['propId'],**p['source']},'assetId':m['assetId']})
                raw=base64.b64decode(file['base64'],validate=True);need(file['sha256']==m['sha256'] and len(raw)==m['bytes'])
                need(sha(raw)==m['sha256']);return raw,m['mediaType']
            else:
                source={MOTION:BASE,DETAIL:BASE,PIXEL_SOURCE:DETAIL,PIXEL_DETAIL:PIXEL_SOURCE,
                        PIXEL:PIXEL_DETAIL if PIXEL_DETAIL in rows else DETAIL,SPIRIT:DETAIL,
                        MOTION_DETAIL:MOTION,MOTION_PIXEL:MOTION_DETAIL}[key]
            r=rows[source]
            data=self.staging.bytes(oid,r['task_id'],source,r['result_ref'],index)
            return data,'image/apng' if source==MOTION_DETAIL else 'image/png'

def configure_static(server,host,planner,concept,stage_root,ready_file=None):
    from .concept_filex import FilexConcept
    from .workflow_prop_package import WorkflowPropPackage,bound_prop_writer
    need(host=='127.0.0.1' and isinstance(concept,FilexConcept))
    from .filex_writer_binding import writer as connect_writer,PROP_NAMESPACE
    writer=bound_prop_writer(lambda:connect_writer('props'),namespace=PROP_NAMESPACE)
    from .prop_animation_ready import READY_FILE,renderer_ready
    authority=RealPropAuthority(PropClaimAuthority(planner),PropStageStore(stage_root),PropDesignContext(concept),writer,
                                append_readiness=lambda:renderer_ready(ready_file or READY_FILE))
    server.workflow_prop_stage=authority
    server.workflow_prop_package=WorkflowPropPackage(authority,writer)

def serve(handler):
    service=getattr(handler.server,'workflow_prop_stage',None)
    if not isinstance(service,RealPropAuthority):return handler.respond(404,{'error':'WORKFLOW_PROP_STAGE_DISABLED'})
    p=urlsplit(handler.path);design=p.path.startswith(DESIGN_ROUTE)
    if (handler.client_address[0]!='127.0.0.1' or handler.headers.get('Host')!='127.0.0.1:'+str(handler.server.server_port)
        or handler.headers.get('Origin') is not None or p.query or handler.headers.get('Transfer-Encoding') is not None):
        return handler.respond(403,{'error':'WORKFLOW_PROP_STAGE_INTERNAL_ONLY'})
    try:
        if handler.command=='GET' and p.path in (STAGE,DESIGN_ROUTE):
            if not service.readiness():return handler.respond(503,{'error':'WORKFLOW_PROP_STAGE_NOT_READY'})
            return handler.respond(200,{'enabled':True,'schemaVersion':'workflow.prop-design-write.v1' if design else 'workflow.prop-stage.v1'})
        if handler.command!='POST':return handler.respond(404,{'error':'WORKFLOW_PROP_STAGE_ROUTE'})
        n=handler.headers.get('Content-Length','');limit=MAX_BODY if p.path==STAGE else 8192
        if handler.headers.get('Content-Type')!='application/json' or not n.isdecimal() or len(n)>10 or not 0<int(n)<=limit:
            return handler.respond(400,{'error':'WORKFLOW_PROP_STAGE_BAD_BODY'})
        handler.connection.settimeout(20);raw=handler.rfile.read(int(n))
        if len(raw)!=int(n):return handler.respond(400,{'error':'WORKFLOW_PROP_STAGE_BAD_BODY'})
        packet=strict_json(raw)
        if p.path==STAGE+'/reconcile-absent':
            need(keys(packet,('claim','action')) and packet['action'] in ('abandon-unpublished-derivative','abandon-unpublished-motion'))
            return handler.respond(200,service.reconcile_absent_derivative(packet['claim'],motion=packet['action']=='abandon-unpublished-motion'))
        if p.path==STAGE+'/receipt':
            need(keys(packet,('claim','resultRef')))
            return handler.respond(200,service.stage_receipt(packet['claim'],packet['resultRef']))
        if p.path.endswith('/read'):
            need(keys(packet,('claim',)));return handler.respond(200,service.read_stage(packet['claim'],design))
        if p.path.endswith('/asset'):
            need(keys(packet,('claim','purpose','index')))
            data,mime=service.stage_asset(packet['claim'],packet['purpose'],packet['index'])
            handler.send_response(200);handler.send_header('Content-Type',mime);handler.send_header('Content-Length',str(len(data)))
            handler.send_header('Cache-Control','no-store');handler.end_headers();handler.wfile.write(data);return
        need(keys(packet,('claim','artifact')))
        return handler.respond(200,service.stage(packet['claim'],packet['artifact'],design))
    except (ReceiptUncertain,SaveCheckBusy):return handler.respond(409,{'error':'WORKFLOW_PROP_STAGE_RECEIPT_UNCERTAIN'})
    except ReferenceChanged:return handler.respond(409,{'error':'WORKFLOW_PROP_REFERENCE_CHANGED'})
    except Stale:return handler.respond(409,{'error':'WORKFLOW_PROP_STAGE_SOURCE_CHANGED'})
    except Waiting:return handler.respond(409,{'error':'WORKFLOW_PROP_STAGE_INPUT_PENDING'})
    except (Denied,ClaimDenied):return handler.respond(403,{'error':'WORKFLOW_PROP_STAGE_DENIED'})
    except (FileNotFoundError,ValueError,OSError,sqlite3.Error):return handler.respond(503,{'error':'WORKFLOW_PROP_STAGE_UNAVAILABLE'})
