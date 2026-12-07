import {layerCreateType,layerUpdateType,layerUpdateSchema,visionLayerGroup,visionLayerMasterConceptId,isFreshLayerPipeline,isStagedDepthPipeline,isGroundPropPipeline,validateLayer} from './background-layer-envelope.mjs';
import { createHash } from 'node:crypto';

export const masterConceptId = 'category.add.f32e8c81a6de299eb8dca2007545cdfc';
export const requestType = 'background.layer.workflow';
export const requestSchema = 'ngs.background-layer-workflow.v1';
export const imageRunType = 'background.layer.image';
export const imageRunSchema = 'ngs.background-layer-image.v1';
export const outputSchema = 'ngs.background-layer-published.v1';
export const roles = Object.freeze(['far', 'middle', 'near', 'occluder']);
const hash = s => typeof s === 'string' && /^[a-f0-9]{64}$/u.test(s);
const official = s => typeof s === 'string' && /^request\.official\.[a-f0-9]{64}$/u.test(s);
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const own = (v, k) => Object.hasOwn(v, k);
const exact = (v, keys) => Boolean(v) && typeof v === 'object' && !Array.isArray(v) &&
  Object.keys(v).length === keys.length && keys.every(k => own(v, k));
const text = (v, limit) => typeof v === 'string' && v === v.trim() && v.isWellFormed() &&
  [...v].length > 0 && [...v].length <= limit && !/[\p{Cc}\p{Cs}\u2028\u2029]/u.test(v);
const layerId = s => typeof s === 'string' && /^[a-z][a-z0-9-]{0,35}$/u.test(s) && s !== 'original';
const fail = code => { throw new Error(code); };
export function validateBackgroundLayerRequest(p) {
  if (!exact(p, ['schemaVersion', 'projectId', 'title', 'scene', 'layers']) ||
      p.schemaVersion !== requestSchema || !/^[a-z][a-z0-9-]{0,47}$/u.test(p.projectId) ||
      !text(p.title, 105) || !text(p.scene, 1400) || !Array.isArray(p.layers) ||
      p.layers.length < 2 || p.layers.length > 6) fail('BACKGROUND_LAYER_REQUEST_INVALID');
  let previous = -1;
  const ids = new Set();
  for (const l of p.layers) {
    if (!exact(l, ['id', 'role', 'direction']) || !layerId(l.id) || !roles.includes(l.role) ||
        !text(l.direction, 650) || ids.has(l.id)) fail('BACKGROUND_LAYER_REQUEST_INVALID');
    const i = roles.indexOf(l.role);
    if (i < previous) fail('BACKGROUND_LAYER_ORDER_INVALID');
    previous = i;
    ids.add(l.id);
  }
  return p;
}

const assetKey = (id, index) => index === 0 ? 'original' : id;
export const bundleIdFor = parentId => 'background.layers.' + digest([requestType, parentId]);
export const imageRunKey = (parentId, index) => 'background.layer.' + digest([requestType, parentId, index]);
const outputPath = (bundleId, parentId, index, key) => 'binari/cinematics/background-layer-sets/' + bundleId + '/versions/' + parentId + '/' +
  String(index).padStart(2, '0') + '-' + key + '.json';

export function buildLayerImagePlan(p, parentId, masterSha256, {nearThree=false}={}) {
  const updating=p?.schemaVersion===layerUpdateSchema;
  if(updating)validateLayer(layerUpdateType,p);else if(p?.depthGroup||isFreshLayerPipeline(p)||isStagedDepthPipeline(p)||isGroundPropPipeline(p))validateLayer(layerCreateType,p);else validateBackgroundLayerRequest(p);
  if (!official(parentId) || !hash(masterSha256)) fail('BACKGROUND_LAYER_PLAN_PIN_INVALID');
  const bundleId = updating?p.targetId:bundleIdFor(parentId);
  const items = [{id:'original', role:'original', direction:p.scene}, ...p.layers];
  if(nearThree&&p.depthGroup==='detail-middle-three'){
    const direction='원본에서 자연 요소만 분리해 주세요.';
    const sharedNote=p.layers.find(l=>l.id==='near-path')?.direction.split(' / ').slice(1).join(' / ').trim();
    items.splice(6,0,{id:'near-background',role:'near',
      direction:sharedNote?(direction+' / '+sharedNote).slice(0,650):direction});
  }
  return Object.freeze(items.map((l, index) => Object.freeze({
    idempotencyKey: imageRunKey(parentId, index),
    requestType: imageRunType, schemaVersion: imageRunSchema,
    projectId: p.projectId, parentId, bundleId, masterConceptId:visionLayerGroup(p.depthGroup)?visionLayerMasterConceptId:masterConceptId, masterSha256, index,
    id: assetKey(l.id, index), role: l.role, direction: l.direction, title: p.title,
    outputPath: outputPath(bundleId, parentId, index, assetKey(l.id, index)),
    workerType: 'image', expectedWidth: 2560, expectedHeight: 1440,
    expectedAlpha: index === 0 || l.role === 'far' ? 'opaque' : 'transparency',
  })));
}

export function verifyLayerPublication(plan, receipt, originalSha256) {
  if (!receipt || receipt.status !== 'published' || !exact(receipt, [
    'schemaVersion','status','childKey','parentId','bundleId','index','path','sha256','originalSha256','width','height','alpha','masterSha256',
  ]) || receipt.schemaVersion !== outputSchema ||
      receipt.childKey !== plan.idempotencyKey || receipt.parentId !== plan.parentId ||
      receipt.bundleId !== plan.bundleId || receipt.path !== plan.outputPath || receipt.index !== plan.index ||
      !hash(receipt.sha256) || receipt.masterSha256 !== plan.masterSha256 ||
      receipt.width !== plan.expectedWidth || receipt.height !== plan.expectedHeight ||
      receipt.alpha !== plan.expectedAlpha || (plan.index === 0 ? receipt.originalSha256 !== null :
        !hash(originalSha256) || receipt.originalSha256 !== originalSha256 || receipt.sha256 === originalSha256))
    fail('BACKGROUND_LAYER_PUBLISH_BINDING_INVALID');
  return receipt;
}

// This is a pure scheduling decision. The caller's verified publication reader and official
// idempotent intake are required. Store task state or submit receipts separately; neither is publication.
export function nextLayerChainAction(plan, records) {
  if (!Array.isArray(plan) || !plan.length || !Array.isArray(records) ||
      records.some(r => !r || typeof r.key !== 'string' || !plan.some(p => p.idempotencyKey === r.key)) ||
      new Set(records.map(r => r.key)).size !== records.length) fail('BACKGROUND_LAYER_LEDGER_INVALID');
  const lookup = new Map(records.map(r => [r.key, r]));
  let originalSha256 = null, previousSha256 = null;
  for (const [index, item] of plan.entries()) {
    const record = lookup.get(item.idempotencyKey);
    if (!record) {
      if (plan.slice(index + 1).some(p => lookup.has(p.idempotencyKey))) fail('BACKGROUND_LAYER_LEDGER_GAP');
      return {kind:'submit', item:{...item, originalSha256, previousSha256}};
    }
    if (record.status === 'failed' || record.status === 'rejected' || record.status === 'cancelled')
      return {kind:'blocked', index, status:record.status, key:item.idempotencyKey};
    if (record.status !== 'published') {
      if (!['queued','running','stored','pending-verification'].includes(record.status)) fail('BACKGROUND_LAYER_LEDGER_INVALID');
      if (plan.slice(index + 1).some(p => lookup.has(p.idempotencyKey))) fail('BACKGROUND_LAYER_LEDGER_GAP');
      return {kind:'await-publication', index, key:item.idempotencyKey};
    }
    const proven = verifyLayerPublication(item, record.receipt, originalSha256);
    if (index === 0) originalSha256 = proven.sha256;
    previousSha256 = proven.sha256;
  }
  return {kind:'complete', bundleId:plan[0].bundleId, originalSha256, count:plan.length};
}

export function layerRenderInstructions(item) {
  const base = 'Use the pinned master concept. Render one 2560×1440 PNG in the original fixed camera coordinates; no overlays, captions, actors, grids, or guides. Treat the scenery as one expansive, softly painted background. Keep large shapes and value separation readable while reducing small marks and hard edges. Within the background only, keep far planes softer than middle planes and near planes slightly clearer; even the near plane must remain softer than separate interactive props and characters. Avoid a uniform blur or heavy fog. Preserve reference composition and alpha; do not bake resolution scaling or shader effects into image pixels. Rendering may reinforce missing brush texture or subtle atmospheric depth but must not create the base style or hide visual mismatches between planes.';
  if (item.index === 0) return base + ' Generate the complete composed reference scene as the visual source of truth for the whole set. Establish the shared palette, lighting, value structure, edge softness and brush language at generation time. Design separable depth planes whose unshaded composite already reads as a single cohesive image. ' + item.direction;
  if (!hash(item.originalSha256)) fail('BACKGROUND_LAYER_ORIGINAL_PIN_REQUIRED');
  return base + ' Use the exact original image as the only visual composition reference, not the previous layer output. Derive this plane as part of that original artwork, not as an independently styled illustration. Match the original palette, lighting direction, large shapes, brush character and edge language. Retain only the requested plane, preserve the full canvas and anchor positions; do not rotate, crop, scale, or recolor unrelated material. ' +
    (item.expectedAlpha === 'transparency' ? 'Use real transparent alpha outside the intended painted coverage. ' : 'This is an opaque far backing plane; fill exposed regions consistently. ') +
    'Plane (' + item.role + '): ' + item.direction;
}

// The transport owns the authenticated endpoints; this loop never writes directly to Filex,
// bypasses the planner/RS ledger, or forwards image bytes. A lost response must use the same key.
export async function advanceBackgroundLayerChain({request, parentId, masterSha256, readVerifiedLedger, submitImageRun}) {
  if (typeof readVerifiedLedger !== 'function' || typeof submitImageRun !== 'function')
    fail('BACKGROUND_LAYER_TRANSPORT_REQUIRED');
  const plan = buildLayerImagePlan(request, parentId, masterSha256);
  const records = await readVerifiedLedger({parentId,bundleId:plan[0].bundleId,keys:plan.map(p=>p.idempotencyKey)});
  const update = nextLayerChainAction(plan, records);
  if (update.kind !== 'submit') return update;
  const {item}=update;
  const reply = await submitImageRun({
    idempotencyKey:item.idempotencyKey, requestType:item.requestType,
    payload:{
      schemaVersion:item.schemaVersion, projectId:item.projectId, parentId:item.parentId,
      bundleId:item.bundleId, masterConceptId:item.masterConceptId, masterSha256:item.masterSha256,
      index:item.index, id:item.id, role:item.role, title:item.title, direction:item.direction,
      originalSha256:item.originalSha256, previousSha256:item.previousSha256,
    },
  });
  if (!reply || reply.idempotencyKey !== item.idempotencyKey || !official(reply.officialRequestId)) fail('BACKGROUND_LAYER_SUBMIT_UNCONFIRMED');
  return {kind:'submitted', key:item.idempotencyKey, officialRequestId:reply.officialRequestId, index:item.index};
}
