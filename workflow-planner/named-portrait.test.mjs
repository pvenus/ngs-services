import assert from 'node:assert/strict';
import test from 'node:test';
import {canonical,sha} from './envelope.mjs';
import {buildPlan} from './planner.mjs';
import {namedPortraitRef,validateNamedPortrait} from './named-portrait-contract.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';

test('named portrait uses one official image task and an owner-key scoped result',()=>{
 const payload={projectId:'binari',schemaVersion:'ngs.npc-portrait-add.v1',npcId:'npc.fixture',key:'combat',name:'전투',requirements:'검을 들고 방어 자세를 취합니다.'};
 const requestType='npc.portrait.add',idempotencyKey='fixture';
 const row={officialRequestId:'request.official.'+'a'.repeat(64),projectId:'binari',schemaVersion:payload.schemaVersion,
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1,requestType};
 assert.equal(validateOfficialSubmit({sourceId:'local',requestType,idempotencyKey,payload}).payload,canonical(payload));
 assert.throws(()=>validateVerifiedSpaceSubmit({sourceId:'space',requestType,idempotencyKey,payload}));
 const {tasks}=buildPlan(row);
 assert.equal(tasks.length,1);assert.equal(tasks[0].workerType,'image');assert.equal(tasks[0].dependsOn,null);
 assert.equal(namedPortraitRef(tasks[0].input),'binari/npcs/npc.fixture/assets/portraits/combat/image.png');
 for(const key of ['../combat','Combat','LPT1','con','','a/b'])assert.throws(()=>validateNamedPortrait({...payload,key}));
 assert.throws(()=>validateNamedPortrait({...payload,requirements:''}));
 assert.throws(()=>validateNamedPortrait({...payload,overridePrompt:'value'}));
});
