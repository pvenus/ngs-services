"""Typed NGS request -> Planner -> document worker -> claimed PDS -> scoped Filex."""
import hashlib
import sqlite3
import json
import os
from pathlib import Path
import subprocess
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import Request,urlopen
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.story_contract import PATH,wire
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_story import WorkflowStory
from media_store import CinematicProjectStore
from prop_package_store import PropPackageStore
from story_store import call as storage
from test_prop_package_http import make
from test_scope_registry import UnifiedFixture
from test_story_workflow_http import SCRIPT,REPO

def oid(seed):
    return 'request.official.'+hashlib.sha256(seed.encode()).hexdigest()

def pin(id,rev,current):
    return {'id':id,'revision':rev,'officialRequestId':current}

WORKER="""const [dbPath,officialRequestId,taskId,url,operation,output,prior]=process.argv.slice(1);
const {runStoryFromPath}=await import('./workflow-production/document/story-worker.mjs');
const call=(suffix,body)=>fetch(url+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(async r=>{if(r.ok)return r.json();const e=await r.json();throw Error(e.error);});
const pds={publishStory:(claim,content)=>call('',{claim,content}),readStoryContext:claim=>call('/context',{claim})};
const result=await runStoryFromPath({dbPath,officialRequestId,taskId,operation,pds,render:async input=>{
 if(!output||input.designMode!=='prop-overview'||JSON.stringify(input.priorMarkdown)!==prior)throw Error('unexpected model call');
 return {markdown:output};
}});
console.log(JSON.stringify(result));"""

class PropDocumentFixture(UnifiedFixture):
    def test_original_markdown_links_pinned_regenerate_and_story_refs(self):
        worker=Path(os.environ['NGS_STORY_E2E_WORKERS'])
        db=self.root/'doc-planner.sqlite'
        base={'schemaVersion':'ngs.prop-document','projectId':'binari','title':'태항아리','intent':'온전한 원본과 깨진 변형'}
        markdown='# 태항아리\n\n인물의 판단에 영향을 준다.\n'
        updated=markdown+'\n## 조건\n깨짐 상태를 구별한다.\n'
        doc_id=oid('doc generate')
        def stage(seed,payload,type='prop.document'):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',SCRIPT,str(db),oid(seed),json.dumps(payload),type,'0'],cwd=REPO))
        claim=stage('doc generate',{**base,'action':'generate','source':None})
        db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        bind=lambda:FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_story=WorkflowStory(planner,writer_factory=bind,stage_path=self.root/'markdown.sqlite')
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        url=f'http://127.0.0.1:{app.server_port}{PATH}'
        def run(claim,type='prop.document',*,output='',prior=None):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',WORKER,str(db),
              claim['officialRequestId'],claim['taskId'],url,type,output,json.dumps(prior,ensure_ascii=False)],cwd=worker))
        def complete(claim,ref,**kwargs):
            result=run(claim,**kwargs)
            self.assertEqual(result,{'state':'completed','taskId':claim['taskId'],'resultRef':ref})
            query=Request(url+'/result',data=wire({'officialRequestId':claim['officialRequestId']}),headers={'Content-Type':'application/json'})
            with urlopen(query,timeout=10) as r:self.assertEqual(json.load(r),{'ok':True,'resultRef':ref})
        ref=f'binari/prop-documents/{doc_id}/overview/metadata.json'
        complete(claim,ref,output=markdown)
        root=self.data/'prop-documents'/doc_id/'overview'
        md=root/'overview.md'; meta=root/'metadata.json'
        self.assertEqual(md.read_bytes(),markdown.encode())
        self.assertNotIn('markdown',json.loads(meta.read_text()))
        self.assertEqual(json.loads(meta.read_text())['propDocument'],{'imagePropIds':[]})
        other=oid('same title')
        complete(stage('same title',{**base,'action':'generate','source':None}),
                 f'binari/prop-documents/{other}/overview/metadata.json',output=markdown)
        self.assertEqual((self.data/'prop-documents'/other/'overview'/'overview.md').read_bytes(),markdown.encode())
        c=make('f',prop_id='taehangari')
        PropPackageStore(self.data/'props').publish({k:c[k] for k in ('candidate','manifest','media')})
        self.assertIsNotNone(PropPackageStore(self.data/'props').head('taehangari'))
        stale=stage('doc stale',{**base,'action':'link-images','source':pin(doc_id,1,oid('not doc')),'imagePropIds':['taehangari']})
        self.assertEqual(run(stale)['state'],'failed')
        missing=stage('doc missing',{**base,'action':'link-images','source':pin(doc_id,1,doc_id),'imagePropIds':['missing-image']})
        self.assertEqual(run(missing)['state'],'failed')
        self.assertEqual(json.loads(meta.read_text())['revision'],1)
        md_time=md.stat().st_mtime_ns
        links=stage('doc link',{**base,'action':'link-images','source':pin(doc_id,1,doc_id),'imagePropIds':['taehangari']})
        complete(links,ref)
        self.assertEqual(md.read_bytes(),markdown.encode())
        self.assertEqual(md_time,md.stat().st_mtime_ns)
        self.assertEqual(json.loads(meta.read_text())['propDocument'],{'imagePropIds':['taehangari']})
        regen=stage('doc regenerate',{**base,'intent':'깨짐 상태 조건 추가','action':'regenerate','source':pin(doc_id,2,oid('doc link'))})
        file_script="""const [dbPath,officialRequestId,taskId,url]=process.argv.slice(1);
const {runDeleteFromPath}=await import('./workflow-production/file/worker.mjs');
const pds={deleteTargets:async()=>{},publishMarkdown:async(command,claim)=>{
 if(command.kind!=='story')throw Error('wrong writer');
 const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({claim})});
 if(!r.ok)throw Error(await r.text());
 return r.json();
}};
console.log(JSON.stringify(await runDeleteFromPath({dbPath,officialRequestId,taskId,pds,operation:'markdown.revise.publish'})));"""
        with sqlite3.connect(db) as conn:
            target=conn.execute("SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND task_key='markdown_publish'",(regen['officialRequestId'],)).fetchone()[0]
        publish_args=['node','--input-type=module','-e',file_script,str(db),regen['officialRequestId'],target,url]
        publish=lambda:json.loads(subprocess.check_output(publish_args,cwd=worker))
        self.assertEqual(publish()['state'],'not_claimable')
        staged=run(regen,output=updated,prior=markdown)
        self.assertEqual(staged['state'],'completed')
        self.assertRegex(staged['resultRef'],r'^markdown[.]transient[.][a-f0-9]{64}$')
        self.assertEqual(md.read_bytes(),markdown.encode())
        self.assertEqual(json.loads(meta.read_text())['revision'],2)
        self.assertEqual(publish(),{'state':'completed','taskId':target,'resultRef':ref})
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE workflow_tasks SET status='failed',result_ref=NULL,updated_at=1 WHERE task_id=?",(target,))
        self.assertEqual(publish(),{'state':'completed','taskId':target,'resultRef':ref})
        self.assertEqual(md.read_bytes(),updated.encode())
        self.assertEqual(json.loads(meta.read_text())['propDocument'],{'imagePropIds':['taehangari']})
        self.assertEqual(json.loads(meta.read_text())['revision'],3)
        sid=oid('story')
        story={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
               'revision':1,'title':'현재 이야기','intent':'공식 원문','markdown':'# 유지할 이야기\n','propReferences':['taehangari']}
        storage(CinematicProjectStore(self.data/'cinematics'),'publish',{'expected':None,'state':story})
        sr=f'binari/stories/{sid}/overview/metadata.json'
        add={'schemaVersion':'ngs.story-update.v1','projectId':'binari','storyId':sid,'expectedRevision':1,
             'expectedOfficialRequestId':sid,'propDocumentReferences':[doc_id]}
        missing_doc=stage('missing story doc',{**add,'propDocumentReferences':[oid('missing doc')]},'story.update')
        self.assertEqual(run(missing_doc,'story.update')['state'],'failed')
        complete(stage('story links',add,'story.update'),sr,type='story.update')
        sroot=self.data/'stories'/sid/'overview'
        self.assertEqual((sroot/'story.md').read_text(),story['markdown'])
        sdata=json.loads((sroot/'metadata.json').read_text())
        self.assertEqual(sdata['propDocumentReferences'],[doc_id])
        self.assertEqual(sdata['propReferences'],['taehangari'])
        self.assertIsNotNone(PropPackageStore(self.data/'props').head('taehangari'))
        complete(stage('story unlink',{**add,'expectedRevision':2,'expectedOfficialRequestId':oid('story links'),
          'propDocumentReferences':[]},'story.update'),sr,type='story.update')
        self.assertNotIn('propDocumentReferences',json.loads((sroot/'metadata.json').read_text()))
        self.assertEqual(md.read_bytes(),updated.encode())
