// Keep the cross-service transport fail-closed: claimed receipts are not proof of published bytes.
import { createHash } from 'node:crypto';
import { buildLayerImagePlan, nextLayerChainAction, verifyLayerPublication, imageRunType } from './background-layer-chain.mjs';

const err = code => new Error('BACKGROUND_LAYER_' + code);
const equal = (a,b) => Object.is(a,b);
const hashBytes = bytes => createHash('sha256').update(bytes).digest('hex');

export function expectedLayerChild(plan, index, originalSha256, previousSha256) {
  const {schemaVersion,projectId,parentId,bundleId,masterConceptId,masterSha256,id,role,title,direction}=plan[index];
  return {schemaVersion,projectId,parentId,bundleId,masterConceptId,masterSha256,index,id,role,title,direction,originalSha256,previousSha256};
}

// The parent and predecessor ledger must come from the trusted Planner/published store,
// never from the incoming child payload. Replays are handled by the official idempotent intake.
export function assertBackgroundLayerChild({request, parentId, masterSha256, records, envelope}) {
  const plan=buildLayerImagePlan(request,parentId,masterSha256);
  const next=nextLayerChainAction(plan,records);
  if (next.kind!=='submit' || envelope?.requestType!==imageRunType ||
      envelope.idempotencyKey!==next.item.idempotencyKey) throw err('CHILD_NOT_AUTHORIZED');
  const {index,originalSha256,previousSha256}=next.item;
  const expected=expectedLayerChild(plan,index,originalSha256,previousSha256);
  if (!envelope.payload || Object.keys(envelope.payload).length!==Object.keys(expected).length ||
      !Object.entries(expected).every(([k,v])=>Object.hasOwn(envelope.payload,k)&&equal(envelope.payload[k],v)))
    throw err('CHILD_INPUT_MISMATCH');
  return next.item;
}

// The image metadata reader must decode PNG pixels from these same bytes (not a manifest extension).
export async function readVerifiedBackgroundLayer({item, expectedOriginalSha256, readPublishedManifest, readPublishedPng, inspectPng}) {
  const receipt=await readPublishedManifest(item.outputPath);
  if (receipt===null) return null;
  verifyLayerPublication(item,receipt,expectedOriginalSha256);
  const bytes=await readPublishedPng(receipt.sha256);
  if (!(bytes instanceof Uint8Array) || hashBytes(bytes)!==receipt.sha256)
    throw err('PUBLISH_PNG_HASH_MISMATCH');
  const info=await inspectPng(bytes);
  if (info?.width!==item.expectedWidth || info.height!==item.expectedHeight ||
      info.alpha!==item.expectedAlpha || info.hasVisiblePixels!==true)
    throw err('PUBLISH_PNG_INVALID');
  return receipt;
}
