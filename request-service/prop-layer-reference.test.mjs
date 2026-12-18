import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validatePropGenerate} from './prop-generate-envelope.mjs';
import {validatePropGenerate as planner} from '../workflow-planner/prop-generate-envelope.mjs';

const layer={bundleId:'background.layers.'+'b'.repeat(64),revision:3,officialRequestId:'request.official.'+'c'.repeat(64),sha256:'d'.repeat(64)};
const payload={schemaVersion:'ngs.prop-generate.v1',projectId:'binari',propId:'new-jar',intent:'단지',designContextSha256:'a'.repeat(64),presentationProfile:'original'};
test('Request and Planner share the exact published layer-set reference contract',()=>{
 for(const reference of [{backgroundLayer:layer},{backgroundLayer:layer,prop:{propId:'old-jar',revision:1,sha256:'e'.repeat(64)}}]){
  assert.equal(validatePropGenerate({...payload,reference},'binari'),planner({...payload,reference},'binari'));
  assert.deepEqual(JSON.parse(planner({...payload,reference},'binari')).reference,reference);
 }
 for(const reference of [{backgroundSha256:layer.sha256},{backgroundLayer:{...layer,revision:0}},{backgroundLayer:{...layer,bundleId:'../secret'}},{backgroundLayer:{...layer,rawPath:'x'}}]){
  for(const validate of [validatePropGenerate,planner])assert.throws(()=>validate({...payload,reference},'binari'),/NGS_PROP_GENERATE_PAYLOAD_INVALID/);
 }
});

test('optional additional published prop preserves the primary pin through Request and Planner',()=>{
 const prop={propId:'main-jar',revision:5,sha256:'e'.repeat(64)}, additionalProp={propId:'talisman',revision:2,sha256:'f'.repeat(64)};
 const reference={prop,additionalProp};
 assert.equal(validatePropGenerate({...payload,reference},'binari'),planner({...payload,reference},'binari'));
 assert.deepEqual(JSON.parse(planner({...payload,reference},'binari')).reference,reference);
 for(const validate of [validatePropGenerate,planner]){
  for(const bad of [{...payload,reference:{prop,additionalProp:prop}},{...payload,reference:{prop,additionalProp:{...additionalProp,propId:payload.propId}}},
   {...payload,reference:{additionalProp}},{...payload,reference:{...reference,backgroundLayer:layer}},{...payload,presentationProfile:'spirit-v1',reference}]){
   assert.throws(()=>validate(bad,'binari'),/NGS_PROP_GENERATE_PAYLOAD_INVALID/);
  }
 }
});
