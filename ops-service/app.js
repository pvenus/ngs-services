'use strict';
const $=id=>document.getElementById(id);
let status='', projectId='', stack=[null], cursor=null, request=0, controller=null;
const statusLabels=new Map([['registered','등록됨'],['planned','계획됨'],['completed','완료됨'],['failed','실패'],['cancelled','취소됨']]);
const projectLabels=new Map([['binari','비나리'],['card-company','DECK//HACK']]);
const cell=value=>{const el=document.createElement('td');el.textContent=value??'—';return el};
function requestIdCell(full,sourceId){
 const el=cell(''),short=document.createElement('code'),copy=document.createElement('button'),source=document.createElement('small');
 const key=full.replace(/^request\.official\./,'');
 short.textContent=key.length>18?key.slice(0,8)+'…'+key.slice(-6):key;
 short.title=full;
 copy.type='button';copy.className='copy-request-id';copy.textContent='복사';
 copy.setAttribute('aria-label','전체 요청 ID 복사');copy.title=full;
 copy.addEventListener('click',async()=>{
  try{
   await navigator.clipboard.writeText(full);
   copy.textContent='복사됨';
  }catch{
   short.textContent=full;
   const range=document.createRange();range.selectNodeContents(short);
   const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
   copy.textContent='선택됨';
  }
 });
 source.textContent=sourceId;el.append(short,copy,source);
 return el;
}
const date=value=>{const d=new Date(typeof value==='number'&&Math.abs(value)<1e12?value*1000:value);return Number.isNaN(d.valueOf())?String(value):d.toLocaleString('ko-KR')};
async function load(){
 const id=++request;controller?.abort();controller=new AbortController();
 $('notice').textContent='불러오는 중…';$('notice').className='';$('rows').replaceChildren();cursor=null;
 $('next').disabled=true;$('prev').disabled=stack.length<2;$('page').textContent=stack.length+'쪽';
 const q=new URLSearchParams({limit:'25'});if(status)q.set('status',status);if(projectId)q.set('projectId',projectId);if(stack.at(-1))q.set('cursor',stack.at(-1));
 try{
  const res=await fetch('/api/official-requests?'+q,{cache:'no-store',signal:controller.signal});
  if(!res.ok)throw Error('UNAVAILABLE');const data=await res.json();if(id!==request)return;
  for(const r of data.requests){
   const row=document.createElement('tr');row.dataset.status=r.status;const identifier=requestIdCell(r.officialRequestId,r.sourceId);
   const target=cell(r.targetName||r.targetNpcId);
   if(r.targetName&&r.targetNpcId){const id=document.createElement('small');id.textContent=r.targetNpcId;target.append(id);}
   const state=cell(statusLabels.get(r.status)??r.status);state.className='request-status';
   if(r.status==='failed'&&r.failureReason==='REQUEST_UNSUPPORTED_RECREATE'){
    const reason=document.createElement('small');reason.textContent='이 버전에서 지원하지 않는 요청입니다. 새로 요청해 주세요.';state.append(reason);
   }
   const detail=cell(''),button=document.createElement('button');
   button.type='button';button.className='progress-open';button.textContent='상세 보기';
   button.setAttribute('aria-label',(r.targetName||r.targetNpcId||'요청')+' 진행 상세');
   button.addEventListener('click',()=>openProgress(r));detail.append(button);
   const project=cell(projectLabels.get(r.projectId)??r.projectId);project.title=r.projectId;project.className='request-project';
   row.append(identifier,state,target,project,cell(r.requestType),cell(date(r.registeredAt)),detail);$('rows').append(row);
  }
  $('notice').textContent=data.requests.length?data.requests.length+'건 표시':'표시할 공식 요청이 없습니다.';
  cursor=data.nextCursor;$('next').disabled=!cursor;
 }catch(error){if(id===request&&error.name!=='AbortError'){$('notice').className='error';$('notice').textContent='공식 요청을 불러오지 못했습니다. 잠시 뒤 새로고침해 주세요.'}}
}
let progressSelection=null,progressTimer=null,progressFetch=null;
const workerNames={file:'파일',document:'문서',image:'이미지',animation:'애니메이션',postprocess:'후처리',audio:'음원',upscale:'업스케일'};
const taskNames={audio_generate:'BGM 생성',audio_effect_generate:'효과음 생성',audio_effect_trim:'효과음 앞뒤 무음 제거',audio_separate:'음원 분리',delete:'기존 NPC 폴더 삭제',preset:'프리셋 생성',planning_representative:'대표 기획',
 portrait_representative:'대표 포트레이트',planning_idle:'아이들 기획',portrait_idle_reference:'아이들 기준 포트레이트',
 assembly_metadata:'조립·플레이 메타',map_start:'시작 맵',map_portals:'이동 연결',map_collisions:'충돌 영역',
 background_layer_render_0:'메인 원본 생성 또는 연결',background_layer_render_1:'원경 레이어 생성',background_layer_render_2:'중경 레이어 생성',background_layer_render_3:'근경 레이어 생성',
 background_layer_render:'배경 레이어 이미지 생성',motion_2d_image:'2D 기준 이미지 생성',motion_2d_finalize:'2D 프리셋 최종 등록'};
const directionNames={n:'북',ne:'북동',e:'동',se:'남동',s:'남',sw:'남서',w:'서',nw:'북서'};
const layerStageNames={'detail-original':'기준 원본 연결 · 생성 없음','detail-sky':'원경 상세 · 하늘','detail-distant-scenery':'원경 상세 · 하늘 외','detail-near-background':'근경 상세 · 자연 배경','detail-near-path':'근경 상세 · 길','detail-near-props':'근경 상세 · 건축물','detail-middle-path':'중경 상세 · 길','detail-middle-background':'중경 상세 · 자연 배경','detail-middle-props':'중경 상세 · 건축물','detail-far':'원경 상세 레이어 분리','detail-middle':'중경 상세 레이어 분리','detail-near':'근경 상세 레이어 분리',original:'메인 원본 생성 또는 연결',far:'원경 레이어 생성',near:'근경 레이어 생성',middle:'중경 레이어 생성',
 sky:'하늘 레이어 생성','distant-scenery':'하늘 외 원경 생성','near-backdrop':'가까운 배경 생성',
 'prop-sheet':'프랍 스프라이트 시트 생성','whole-ground':'통바닥 분리','whole-props':'전체 프랍 분리','middle-background':'중경 배경 생성','middle-path':'중경 길 생성','middle-props':'길 외 중경 생성','near-background':'근경 자연 배경 생성','near-path':'근경 길 생성','near-props':'길 외 근경 생성'};
function taskName(key,stage){
 if(stage&&Object.hasOwn(layerStageNames,stage))return layerStageNames[stage];
 if(!key)return '—';
 if(Object.hasOwn(taskNames,key))return taskNames[key];
 const v2v=key.match(/^npc_spritesheet_(n|ne|e|se|s|sw|w|nw)_quarter_(prepare|front|back|render-sheet|upscale-sheet|assemble)$/);
 if(v2v)return directionNames[v2v[1]]+' · '+{prepare:'모션 가이드 준비',front:'앞 8프레임 생성',back:'뒤 8프레임 생성','render-sheet':'1024 시트 생성','upscale-sheet':'2048 시트 2배 업스케일',assemble:'프레임 분리·게시'}[v2v[2]];
 const portrait=key.match(/^portrait_(n|ne|e|se|s|sw|w|nw)$/);
 if(portrait)return directionNames[portrait[1]]+' 포트레이트';
 const motion=key.match(/^(animation|frames)_(walk|run)_(n|ne|e|se|s|sw|w|nw)$/);
 if(motion)return directionNames[motion[3]]+' '+(motion[2]==='walk'?'걷기':'뛰기')+(motion[1]==='animation'?' 원본 PNG':' 프레임 후처리');
 const motion2D=key.match(/^motion_2d_(?:(frames|encode)_)?(n|ne|e|se|s|sw|w|nw)$/);
 if(motion2D)return directionNames[motion2D[2]]+' '+(motion2D[1]==='frames'?'PNG 프레임 생성':motion2D[1]==='encode'?'MP4 인코딩':'2D 영상 생성');
 return key;
}
function motionFinalDependencies(task,keys){
 if(task.key!=='motion_2d_finalize'||task.type!=='motion-preset.convert-2d.finalize'||task.dependsOn!==null)return null;
 const split=task.workerType==='postprocess';
 const type='motion-preset.convert-2d.'+(split?'encode':'clip'), worker=split?'postprocess':'animation';
 if(task.workerType!==worker)return null;
 return Object.keys(directionNames).map(direction=>{
  const parent=keys.get('motion_2d_'+(split?'encode_':'')+direction);
  return parent?.type===type&&parent.workerType===worker?parent:null;
 });
}
function stateFor(task,keys,state){
 if(task.retryHeld)return 'held';
 if(task.status!=='pending')return task.status;
 if(state!=='planned')return 'pending';
 const finalParents=motionFinalDependencies(task,keys);
 if(finalParents){
  if(finalParents.some(parent=>parent?.status==='failed'))return 'blocked';
  return finalParents.every(parent=>parent?.status==='completed')?'ready':'pending';
 }
 const parents=task.dependencies??(task.dependsOn?[task.dependsOn]:[]);
 if(parents.some(key=>keys.get(key)?.status==='failed'))return 'blocked';
 return parents.every(key=>keys.get(key)?.status==='completed')?'ready':'pending';
}
const progressLabels={completed:'완료',running:'진행 중',saving:'저장 중',ready:'인수 가능',pending:'대기',failed:'실패',blocked:'선행 실패',held:'수동 재시작 대기'};
function progressLabel(task,state){
 if(state==='completed'&&task.resultDetail==='no_nature')return '정상 패스 · 원본에 자연 요소 없음';
 if(state==='completed'&&task.resultDetail==='no_props')return '정상 패스 · 원본에 분리 대상 프랍 없음';
 if(state==='completed'&&task.resultDetail==='no_architecture')return '정상 패스 · 원본에 건축물 없음';
 if(state==='running'&&task.executionPhase==='separation_preflight')return '대상 확인 중';
 if(state==='running'&&task.executionPhase==='separation_render')return '이미지 생성 중';
 if(state==='failed'&&['document','image'].includes(task.workerType)&&task.displayStatus==='blocked')return 'Blocked';
 return progressLabels[state]||task.status;
}
const blockedReasonLabels={
 source_conflict:'CLI 보고: 원본과 요청 지시가 충돌함',
 tool_unavailable:'CLI 보고: 이미지 도구를 사용할 수 없음',
 tool_denied:'CLI 보고: 이미지 도구 호출이 거절됨',
 output_unverified:'CLI 보고: 이미지 결과를 확인할 수 없음',
 policy_blocked:'CLI 보고: 정책 차단',
 unspecified:'구체적인 사유가 기록되지 않음',
};
function blockedReasonLabel(task,state){
 return progressLabel(task,state)==='Blocked'?
  (Object.hasOwn(blockedReasonLabels,task.blockedReason)?blockedReasonLabels[task.blockedReason]:blockedReasonLabels.unspecified):null;
}
function imageConflictDetails(task){
 if(task.type!=='background.layer.image'||task.workerType!=='image'||task.blockedReason!=='source_conflict')return null;
 const details=document.createElement('details');details.className='progress-block-details';
 const summary=document.createElement('summary');summary.textContent='상세보기';details.append(summary);
 const detail=task.blockedPrompt;
 if(detail){
  const settings=document.createElement('div');
  settings.textContent='대상: '+(layerStageNames[detail.plate]??detail.plate)+
   ' · 참조 '+detail.referenceCount+'장 · 투명 배경 '+(detail.transparent?'사용':'미사용');
  details.append(settings);
 }
 if(detail&&typeof detail.prompt==='string'){
  const label=document.createElement('div');
  label.textContent='ImageGen에 전달하도록 구성한 프롬프트 (실제 호출 여부는 별도)';
  const prompt=document.createElement('pre');prompt.textContent=detail.prompt;
  details.append(label,prompt);
 }else{
  const missing=document.createElement('div');
  missing.textContent=detail?'경로나 민감 정보가 포함될 수 있어 프롬프트를 표시하지 않습니다.':'이 시도의 프롬프트가 기록되지 않았습니다.';
  details.append(missing);
 }
 return details;
}
const progressRowId=key=>'progress-task-'+encodeURIComponent(key);
function dependencyCell(task,keys,selection){
 if(motionFinalDependencies(task,keys))return cell('8방향 MP4');
 const parents=task.dependencies??(task.dependsOn?[task.dependsOn]:[]);
 const td=cell(parents.length?'':taskName(null));
 for(const [index,parent] of parents.entries()){
  if(index)td.append(document.createTextNode(' · '));
  if(!keys.has(parent)){td.append(document.createTextNode(taskName(parent)));continue;}
  const link=document.createElement('a');
  link.className='progress-dependency';
  link.href='#'+progressRowId(parent);
  link.textContent=taskName(parent,keys.get(parent)?.backgroundLayerStage);
  link.addEventListener('click',event=>{
   event.preventDefault();
   const target=$(progressRowId(parent));
   if(!target||progressSelection!==selection)return;
   $('progress-rows').querySelector('.dependency-target')?.classList.remove('dependency-target');
   selection.highlighted=parent;
   target.classList.add('dependency-target');
   target.focus({preventScroll:true});
   target.scrollIntoView({block:'center',inline:'nearest'});
  });
  td.append(link);
 }
 return td;
}
function retryLabel({retryCount,retryLimit}){
 if(!Number.isSafeInteger(retryCount)||retryCount<0)return '—';
 return Number.isSafeInteger(retryLimit)&&retryLimit>=0?retryCount+' / '+retryLimit:retryCount+'회';
}
function canControlRetry(task,hostname=globalThis.location?.hostname){
 return hostname==='127.0.0.1'&&(task.retryHeld===true||task.status==='failed'&&
  Number.isSafeInteger(task.retryLimit)&&task.retryLimit>0&&task.retryCount>=task.retryLimit);
}
function retryButton(requestId,task,after,notice){
 const action=task.retryHeld?'restart':'reset';
 const button=document.createElement('button');
 button.type='button';button.className='workflow-retry';
 button.textContent=action==='reset'?'횟수 초기화':'재시작';
 button.setAttribute('aria-label',taskName(task.key,task.backgroundLayerStage)+' '+button.textContent);
 button.addEventListener('click',async()=>{
  if(button.disabled)return;
  button.disabled=true;
  try{
   const response=await fetch('/api/workflow-task-retry',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action,requestId,taskKey:task.key,revision:task.retryRevision??task.updatedAt}),
    signal:AbortSignal.timeout(6500)});
   const value=await response.json();
   if(!response.ok||value?.ok!==true||value.taskKey!==task.key||value.retryCount!==0||
      value.state!==(action==='reset'?'held':'pending'))throw Error(value?.error||'WORKFLOW_RETRY_UNAVAILABLE');
   notice(action==='reset'?'횟수를 초기화했습니다. 재시작을 누르기 전에는 실행되지 않습니다.':'이 작업을 다시 대기열에 넣었습니다.');
   await after();
  }catch(error){
   notice(error.message.startsWith('WORKFLOW_RETRY_')?'작업 상태가 바뀌었거나 처리할 수 없습니다. 상태를 다시 확인해 주세요.':'재시도 상태를 확인할 수 없습니다. 새로고침 후 확인해 주세요.',true);
   button.disabled=false;
  }
 });
 return button;
}
const layerRoles={original:'메인 원본',far:'원경',middle:'중경',near:'근경',occluder:'가림 레이어'};
function drawLayerProgress(plan){
 const rows=plan.map(step=>{
  const tr=document.createElement('tr');
  const state=step.status;
  tr.dataset.taskState=state==='not_registered'?'pending':state;
  const name=cell(layerRoles[step.role]||step.role);
  if(step.requestId){const id=document.createElement('small');id.textContent=' '+step.requestId.slice(-10);name.append(id);}
  const status=state==='not_registered'?'앞 단계 게시 대기':state==='registered'?'접수됨':progressLabels[state]||state;
  tr.append(name,cell('이미지'),cell(status),
   cell(Number.isInteger(step.retryCount)?step.retryCount+' / '+step.retryLimit:'—'),
   cell(layerRoles[step.dependsOn]||'—'),cell('—'));
  return tr;
 });
 const completed=plan.filter(step=>step.status==='completed').length;
 const summary=$('progress-summary');
 summary.className='';
 summary.textContent='이미지 워크플로 '+plan.length+'건 · 완료 '+completed+'건 · 앞 이미지 게시 후 다음 요청 접수';
 $('progress-list').hidden=false;
 $('progress-rows').replaceChildren(...rows);
 $('progress-updated').textContent='최근 조회 '+shortTime(Date.now());
}
function drawProgress(data){
 const selection=progressSelection;
 const signature=JSON.stringify([data.workflowState,data.tasks,data.layerPlan]);
 const summary=$('progress-summary');
 if(selection.signature===signature&&summary.className!=='error'){
  $('progress-updated').textContent='최근 조회 '+shortTime(Date.now());
  return;
 }
 selection.signature=signature;
 if(Array.isArray(data.layerPlan)){drawLayerProgress(data.layerPlan);return;}
 const tasks=data.tasks, keys=new Map(tasks.map(task=>[task.key,task])),counts={};
 const rows=tasks.map(task=>{
  const state=stateFor(task,keys,data.workflowState);
  counts[state]=(counts[state]||0)+1;
  const row=document.createElement('tr');row.dataset.taskState=state;
  row.id=progressRowId(task.key);row.tabIndex=-1;
  row.classList.toggle('dependency-target',task.key===selection.highlighted);
  const badge=cell(progressLabel(task,state));badge.className='progress-state';
  const blockedReason=blockedReasonLabel(task,state);
  if(blockedReason){const reason=document.createElement('div');reason.className='progress-block-reason';
   reason.textContent=blockedReason;badge.append(reason);
   const details=imageConflictDetails(task);if(details)badge.append(details);}
  const label=cell(taskName(task.key,task.backgroundLayerStage));label.title=task.key;
  const retries=cell(retryLabel(task));
  if(canControlRetry(task)){
   retries.append(retryButton(selection.id,task,async()=>{
    if(progressSelection!==selection)return;
    progressFetch?.abort();progressFetch=null;
    await checkProgress();
    if(task.retryHeld)void load();
   },(message,error=false)=>{
    const notice=$('progress-retry-notice');
    if(progressSelection===selection&&notice){notice.textContent=message;notice.className=error?'error':'';}
   }));
  }
  row.append(label,cell(workerNames[task.workerType]||task.workerType),badge,retries,dependencyCell(task,keys,selection),cell(task.updatedAt==null?'—':date(task.updatedAt)));
  return row;
 });
 summary.className='';
 const nextSummary=tasks.length
 ? '전체 '+tasks.length+'건 · 완료 '+(counts.completed||0)+' · 진행 중 '+(counts.running||0)
   +' · 인수 가능 '+(counts.ready||0)+' · 대기 '+(counts.pending||0)+(counts.held?' · 수동 재시작 대기 '+counts.held:'')+((counts.failed||counts.blocked)?' · 실패 '+(counts.failed||0)+' · 선행 실패 '+(counts.blocked||0):'')
 : '이 요청에는 저장된 하위 작업이 없습니다.';
 if(summary.textContent!==nextSummary)summary.textContent=nextSummary;
 $('progress-list').hidden=!rows.length;
 const active=document.activeElement,activeRow=active.closest('#progress-rows tr');
 const activeDependency=active.classList.contains('progress-dependency');
 $('progress-rows').replaceChildren(...rows);
 if(activeRow){
  const nextRow=$(activeRow.id);
  (activeDependency?nextRow?.querySelector('.progress-dependency')||nextRow:nextRow)?.focus({preventScroll:true});
 }
 $('progress-updated').textContent='최근 조회 '+shortTime(Date.now());
}
async function checkProgress(){
 const selected=progressSelection;
 if(!selected||!$('progress-dialog').open||progressFetch)return;
 const flight=new AbortController();progressFetch=flight;
 try{
  const query=new URLSearchParams({requestId:selected.id});
  const res=await fetch('/api/request-progress?'+query,{cache:'no-store',signal:AbortSignal.any([flight.signal,AbortSignal.timeout(5500)])});
  if(!res.ok)throw Error('PROGRESS_UNAVAILABLE');
  const data=await res.json();
  if(progressSelection===selected&&!flight.signal.aborted)drawProgress(data);
 }catch{
  if(progressSelection===selected&&!flight.signal.aborted){
   $('progress-summary').className='error';
   $('progress-summary').textContent=$('progress-list').hidden?'진행 상태를 불러오지 못했습니다. 잠시 뒤 다시 확인합니다.':'새 상태를 불러오지 못했습니다. 아래는 마지막으로 확인한 상태입니다.';
  }
 }finally{if(progressFetch===flight)progressFetch=null;}
}
function openProgress(row){
 const modal=$('progress-dialog');
 progressSelection={id:row.officialRequestId};
 const id=row.officialRequestId.replace(/^request\.official\./,'');
 $('progress-target').textContent=(row.targetName||row.targetNpcId||'공식 요청')+' · '+id.slice(0,8)+'…'+id.slice(-6);
 $('progress-target').title=row.officialRequestId;
 $('progress-rows').replaceChildren();$('progress-list').hidden=true;$('progress-updated').textContent='';
 if($('progress-retry-notice'))$('progress-retry-notice').textContent='';
 $('progress-summary').className='';$('progress-summary').textContent='하위 작업을 불러오는 중…';
 modal.showModal();
 void checkProgress();
 progressTimer=setInterval(()=>{if(!document.hidden)void checkProgress()},4000);
}
const serviceLabels={connected:'연결됨',warning:'경고',stop:'중지'};
const shortTime=value=>new Date(value).toLocaleTimeString('ko-KR',{hour12:false});
function serviceCard({serverName,state,missed,lastReceivedAt,commitSha}){
 const item=document.createElement('li'),name=document.createElement('strong');
 const badge=document.createElement('span'),detail=document.createElement('small');
 const observation=serverName==='ngs-local'||serverName==='ngs-space';
 name.textContent=serverName==='upscale-worker'?'업스케일 워커':serverName==='document-worker'?'문서 워커 1':serverName==='document-worker-2'?'문서 워커 2':serverName==='image-worker'?'이미지 워커 1':/^image-worker-[234]$/.test(serverName)?'이미지 워커 '+serverName.at(-1):observation?(serverName==='ngs-local'?'NGS Local':'NGS Space'):serverName;
 badge.className='service-state';badge.dataset.state=state;badge.textContent=serviceLabels[state];
 detail.textContent=(observation?'마지막 연락 ':'최근 수신 ')+
  (observation?new Date(lastReceivedAt).toLocaleString('ko-KR',{hour12:false}):shortTime(lastReceivedAt))+
  (missed>=2?' · '+missed+'회 누락':'');
 item.append(name,badge,detail);
 if(observation||serverName==='workflow-planner'){
  const version=document.createElement('small');version.className='ngs-observation-version';
  version.textContent=commitSha?'커밋 '+commitSha:'커밋 확인 안 됨';
  item.append(version);
 }
 return item;
}
const serviceGroupLabels={ngs:'NGS',services:'서비스',workers:'워커'};
function serviceGroups(rows){
 const byGroup={ngs:[],services:[],workers:[]};
 for(const row of rows){
  const name=row.serverName;
  if(['ngs-space','ngs-viewer','pds-mcp-file-sync'].includes(name))continue;
  const group=name==='ngs-local'?'ngs':
   (name.endsWith('-worker')||name.startsWith('worker-')||/^(?:image-worker-[234]|document-worker-2)$/.test(name))?'workers':'services';
  byGroup[group].push(row);
 }
 return Object.entries(byGroup).filter(([,items])=>items.length).map(([group,items])=>{
  const section=document.createElement('section'),title=document.createElement('h2'),list=document.createElement('ul');
  section.className='deploy-group';section.dataset.group=group;
  title.textContent=serviceGroupLabels[group];
  list.append(...items.map(serviceCard));section.append(title,list);
  return section;
 });
}
let checkingServices=false;
async function checkServices(){
 if(checkingServices)return;
 checkingServices=true;
 try{
  const res=await fetch('/api/service-status',{cache:'no-store',signal:AbortSignal.timeout(6500)});
  if(!res.ok)throw Error('STATUS_UNAVAILABLE');
  const data=await res.json();
  $('service-rows').replaceChildren(...serviceGroups(data.services));
  $('service-empty').textContent=data.services.length?'':'헬스체크를 받은 서버가 없습니다.';
  $('service-checked-at').textContent='화면 갱신 '+shortTime(data.checkedAt);
 }catch{
  $('service-rows').replaceChildren();
  $('service-empty').textContent='서버 상태를 확인할 수 없습니다.';
  $('service-checked-at').textContent='';
 }finally{checkingServices=false;}
}
let checkingAlarms=false;
async function checkAlarms(){
 if(checkingAlarms)return;
 const notice=$('alarm-status'),list=$('alarm-list'),rows=$('alarm-rows');
 checkingAlarms=true;$('refresh').disabled=true;
 notice.className='';notice.textContent='알람을 불러오는 중…';
 try{
  const res=await fetch('/api/alarms',{cache:'no-store',signal:AbortSignal.timeout(5500)});
  if(!res.ok)throw Error('UNAVAILABLE');const data=await res.json();
  rows.replaceChildren(...data.alarms.map(alarm=>{
   const row=document.createElement('tr'),target=cell('');
   const id=alarm.officialRequestId,short=id.replace(/^request\.official\./,'');
   const label=short.slice(0,8)+'…'+short.slice(-6);
   if(alarm.hasRequest){
    const link=document.createElement('a');
    link.href='/requests?'+new URLSearchParams({requestId:id});link.textContent='요청 상세 '+label;link.title=id;
    target.append(link);
   }else{target.textContent=label;target.title=id;}
   row.append(cell(taskName(alarm.key)),cell(workerNames[alarm.workerType]||alarm.workerType),
              cell(alarm.retryCount+'회'),cell(date(alarm.updatedAt)),target);
   return row;
  }));
  list.hidden=!data.alarms.length;
  notice.textContent=data.alarms.length?(data.hasMore?'최근 ':'')+data.alarms.length+'건 표시':'재시도 한도에 도달한 실패 작업이 없습니다.';
 }catch{
  rows.replaceChildren();list.hidden=true;notice.className='error';notice.textContent='알람을 불러오지 못했습니다.';
 }finally{checkingAlarms=false;$('refresh').disabled=false;}
}
if($('rows')){
 $('progress-close').onclick=()=>$('progress-dialog').close();
 $('progress-dialog').addEventListener('close',()=>{
  progressSelection=null;
  progressFetch?.abort();progressFetch=null;
  clearInterval(progressTimer);progressTimer=null;
 });
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)void checkProgress()});
 $('project-filter')?.addEventListener('change',event=>{projectId=event.target.value;stack=[null];load()});
 $('status-filter').addEventListener('change',event=>{status=event.target.value;stack=[null];load()});
 $('refresh').onclick=()=>{stack=[null];load()};
 $('prev').onclick=()=>{if(stack.length>1){stack.pop();load()}};
 $('next').onclick=()=>{if(cursor){stack.push(cursor);load()}};
 load();
 const linkedId=new URLSearchParams(location.search).get('requestId');
 if(linkedId&&/^request\.official\.[a-f0-9]{64}$/.test(linkedId))openProgress({officialRequestId:linkedId});
}else if($('alarm-rows')){
 $('refresh').onclick=checkAlarms;
 void checkAlarms();
}else if($('service-rows')){
 $('refresh').onclick=checkServices;
 checkServices();
 setInterval(()=>{if(!document.hidden)checkServices()},5000);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkServices()});
}
