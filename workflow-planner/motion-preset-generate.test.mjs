import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {motionFbxType,motionFbxRef,motionFbxId,motionFbxSchema,validateMotionFbx} from './motion-preset-generate.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
const file=Buffer.concat([Buffer.from('Kaydara FBX Binary  \0\x1a\0','latin1'),Buffer.alloc(20)]);
const label='테스트 걷기',oid='request.official.'+'1'.repeat(64);
const payload={schemaVersion:motionFbxSchema,projectId:'binari',presetId:'test-walk',label,posePreset:'idle',
 fbxBase64:file.toString('base64'),fbxSha256:createHash('sha256').update(file).digest('hex')};
const submit={sourceId:'local',requestType:motionFbxType,idempotencyKey:'test-motion',payload};
const registered=()=>{
 const r=validateOfficialSubmit(submit);
 return {officialRequestId:oid,projectId:'binari',requestType:motionFbxType,schemaVersion:motionFbxSchema,
  payload,payloadSha256:r.payloadSha256,status:'registered',registeredAt:1};
};
test('same FBX submit through local and signed-space intake; planner stores one file task and no binary in task input',()=>{
 assert.deepEqual(readFileSync(new URL('./motion-preset-generate.mjs',import.meta.url)),
                  readFileSync(new URL('../request-service/motion-preset-generate.mjs',import.meta.url)));
 const a=validateOfficialSubmit(submit),b=validateVerifiedSpaceSubmit({...submit,sourceId:'space'});
 assert.equal(a.payloadSha256,b.payloadSha256);
 const plan=buildPlan(registered());
 assert.deepEqual(plan.tasks,[{id:motionFbxId(oid),key:'motion_preset_generate',type:motionFbxType,
  workerType:'file',dependsOn:null,input:{fbxSha256:payload.fbxSha256,label,posePreset:'idle',presetId:'test-walk'}}]);
 for(const bad of [{fbxSha256:'0'.repeat(64)},{fbxBase64:'a='},{presetId:'meta'},{posePreset:'any'},{path:'/tmp/evil.fbx'}])
  assert.throws(()=>validateMotionFbx({...payload,...bad}),/NGS_MOTION_PRESET_FBX_INVALID/);
});
test('planner completion requires exact Filex receipt and no extra output jobs',t=>{
 const s=new PlannerStore(':memory:');t.after(()=>s.close());s.stage(registered());s.acknowledge(oid);
 s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref='wrong'").run();
 assert.deepEqual(s.terminalReady(),[]);
 s.db.prepare("UPDATE workflow_tasks SET result_ref=?").run(motionFbxRef(payload));
 assert.deepEqual(s.terminalReady().map(x=>x.official_request_id),[oid]);
});
