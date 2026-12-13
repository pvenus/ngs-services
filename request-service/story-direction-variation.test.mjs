import assert from 'node:assert/strict';
import test from 'node:test';
import {validateOfficialSubmit} from './request-envelope.mjs';
import {buildPlan} from '../workflow-planner/planner.mjs';
import {sha,canonical} from '../workflow-planner/envelope.mjs';
const id=c=>'request.official.'+c.repeat(64);
test('whole-shot variation uses existing formal request and plans one image task',()=>{
 const source={kind:'story-direction',storyOwnerId:id('a'),officialRequestId:id('c'),sha256:'d'.repeat(64)};
 const references={backgroundSha256:null,characters:[],story:{storyId:id('b'),revision:1,beatIds:['chapter-source']},images:[source]};
 const payload={projectId:'binari',schemaVersion:'ngs.cinematic-source-generate.v1',title:'태항아리 · 변형',prompt:'구도와 인물은 그대로. 항아리만 작게.',references};
 const requestType='cinematic.source.generate',command={sourceId:'local',requestType,idempotencyKey:'one-var',payload};
 const accepted=validateOfficialSubmit(command);
 assert.equal(accepted.payloadSha256,sha(canonical(payload)));
 const plan=buildPlan({officialRequestId:id('e'),requestType,projectId:'binari',schemaVersion:payload.schemaVersion,payload,payloadSha256:accepted.payloadSha256,status:'registered',registeredAt:1});
 assert.equal(plan.tasks.length,1);
 assert.equal(plan.tasks[0].workerType,'image');
 assert.deepEqual(plan.tasks[0].input.references,references);
 for(const refs of [{...references,story:null},{...references,images:[source,{...source,officialRequestId:id('f'),sha256:'1'.repeat(64)}]},
  {...references,images:[{...source,storyOwnerId:id('b')}]},{...references,images:[{...source,sha256:'old'}]}])
  assert.throws(()=>validateOfficialSubmit({...command,payload:{...payload,references:refs}}));
});
