import {createHash} from 'node:crypto';
export const namedPortraitCategory=id=>'category.add.'+createHash('sha256').update(JSON.stringify([id,'named-portrait-plan'])).digest('hex').slice(0,32);
export const namedPortraitSections=Object.freeze(['포즈 제작 지시','표정과 실루엣','원본 유지 사항']);
export function namedPortraitPlanning(id,p){
 return {schemaVersion:'ngs.npc-planning-add.v1',projectId:'binari',npcId:p.npcId,categoryId:namedPortraitCategory(id),
  title:p.name+' 포트레이트 기획',
  outline:'기존 NPC의 얼굴과 복장을 유지하고, 요청한 새 포즈를 전신 이미지로 제작하기 위한 기획서. 중심 이동, 시선, 손, 도구의 각도를 명확히 쓰고 이미지 한 장에 필요한 사항으로만 제한합니다.',
  requirements:p.requirements,requiredSections:[...namedPortraitSections]};
}
