import test from 'node:test';
import assert from 'node:assert/strict';
import {knownWorkflowSchema, validateOfficialSubmit, workflowScopeSql} from './request-envelope.mjs';

test('assembly prop authoring is no longer an admissible request; history remains addressable',()=>{
 for(const mode of ['generate','revise']){
  const type='prop.assembly.'+mode,schema='ngs.prop-assembly-'+mode+'.v1';
  assert.equal(knownWorkflowSchema(type,schema),false);
  assert.ok(workflowScopeSql.includes(type));
  assert.throws(()=>validateOfficialSubmit({sourceId:'local',requestType:type,idempotencyKey:'retired-assembly-prop',payload:{schemaVersion:schema,projectId:'binari'}}),/REQUEST_SUBMIT_INVALID/);
 }
 assert.equal(knownWorkflowSchema('prop.generate','ngs.prop-generate.v1'),true);
});
