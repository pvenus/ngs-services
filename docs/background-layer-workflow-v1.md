# 배경(레이어) 정식 요청 V1
아트·디자인의 **배경(레이어) 디자인 설계** / `category.add.f32e8c81a6de299eb8dca2007545cdfc`를 게시본으로 해시 고정한다. 기존 일반/영안 배경, 픽셀, 애니메이션, 시네마틱 워크플로는 교체하지 않는다.

## 요청과 등록
- 사용자 요청 `background.layer.workflow`: 제목, 원본 장면 요구, 원경→중경→근경→가림막 순서의 레이어 2–6개(고정 ID, 역할, 상세 요구). 개별 리소스 설정이나 최신 원본 자동 선택을 받지 않는다.
- 내부 요청 `background.layer.image`: 원본·레이어를 각각 독립적인 공식 요청/워크플로로 등록한다. 워커 종류는 image이고 각각 이미지 태스크 하나만 소유한다. 사용자 입력에서 이 내부 요청은 노출하지 않는다.
- Planner는 원본 워크플로 하나를 먼저 등록한다. 정확한 Filex 게시 증명이 확보된 뒤만 다음 레이어를 등록한다. 각 내부 요청은 부모·순번에서 도출되는 멱등키로 재기동/응답 유실에도 중복되지 않는다.
- 모든 추출은 **같은 원본 PNG SHA**를 넘긴다. 직전 이미지 SHA는 순서/증명용이며 이미지 생성 레퍼런스로 넘기지 않는다.
- 총 2–6개의 레이어가 선택되면 원본 포함 3–7개의 이미지 워크플로다. 상위 요청은 산출물을 직접 만들지 않으며, 마지막 게시와 집계 확인 뒤 완료된다.

## 게시와 워커
- 기존 이미지 워커를 쓰되 독립 레이어 생성용 입력/저장 계약을 연결한다. QHD 2560×1440, 원본과 원경 바탕은 불투명, 중경·근경·가림막은 유효한 투명 알파가 있는 PNG다. 투명 레이어가 RGB/불투명으로 나오면 게시하지 않는다. 이미지 전체가 비어도 게시하지 않는다.
- 원본 SHA, 마스터 컨셉 SHA, 부모 요청, 순번과 요청된 대상 슬롯에 매인 게시 결과만 받는다. 저장 중·완료 플래그만으로 게시 성공으로 보지 않는다.
- 새 자료는 별도 레이어 세트로 게시한다. 이미 게시된 원본/레이어는 후속 실패로 덮어쓰지 않고, 동일 단계의 기존 정식 재시도만 허용한다.
- 최종 목록의 재조립은 자산 단위 PNG를 합성하며, 게임의 시차·충돌·카메라·영안은 여기서 생성하거나 수정하지 않는다.

## 적용 경로와 검증
- 공식 로컬 Request MCP가 `background.layer.workflow`(신규)와 `background.layer.update`(기존 세트 ID 및 기대 revision)를 받는다. Workflow Decision의 정적 레지스트리를 호출하는 범용 경로가 아니라, Request와 Planner에서 명시적으로 등록하고 검증하는 typed 경로다.
- 같은 세트는 수정 후에도 `cinematics/background-layer-sets/<id>/`를 유지한다. `source.json`은 활성 revision, `<sha256>.png`는 해시 고정 원본·레이어, `versions/<official-request-id>/`는 검증 이력이다. 공통 목록 규칙 `meta/content.json`의 `itemIds`와 `entries[id].sha256`가 정확한 source.json을 지정한다. 갱신은 예상 revision을 검증하고 인덱스를 마지막으로 게시한다.
- 서비스 테스트는 로컬 정식 등록부터 Planner, Image Worker 어댑터, PDS, 인증된 Filex HTTP 저장까지 실행해 신규/수정과 해시·순서 제약을 검증한다. 이미지 바이트만 테스트 픽스처로 대체하므로 실제 이미지 품질 확인은 별도다.
- 운영 요청은 새 Request·Planner·이미지 워커·PDS·Filex와 게시된 레이어 마스터 컨셉이 모두 준비를 증명할 때만 열린다. 공식 Filex 이미지 준비에는 이 변경을 포함한 OPS 준비기가 먼저 필요하다. 기존 스코프와 일반 배경은 바뀌지 않는다.

## 화풍·해상도·레이어별 셰이더는 함께 판정
하나의 제작 시안은 `마스터 구도 및 레이어 원본 묶음 + 해상도 프로필 + 깊이별 셰이더 프로필`을 같은 렌더에서 비교한다. 생성 워커는 픽셀·셰이더 효과를 PNG에 굽지 않는다. 원본과 레이어는 2560×1440 캔버스, 알파 및 기준 위치를 유지한다. 사용 해상도는 유니티/웹의 파생 캐시에서 가로·세로 동일 비율로 적용하며 원본 좌표에 재투영한다.

공통 화풍·광원·팔레트를 한 곳에서 정의한다. 레이어별 차이는 같은 계열 내에서 적용한다. 기준 조합 A는 비나리 담채/먹선으로, 원경은 입력 50% 및 멀어지는 대비 완화, 중경은 75% 및 부드러운 결/가장자리, 근경은 100% 및 짙은 접지와 절제된 붓결이다. 이 수치는 비교 시작값이지 마스터 규정이 아니다. 캐릭터 스프라이트 시트 해상도는 이 설정으로 강제 축소하지 않는다.

프로필은 원본/hash, 샘플링, 셰이더 ID+버전 및 역할별 파라미터를 참조하는 별도 버전 데이터다. 같은 원본으로도 프로필을 교체할 수 있어야 한다. 첫 화면은 동일 카메라/서진 크기로 QHD 비교, 다음은 옆걸음과 깊이 진입으로 시차·보행 가독성·알파 경계·해상도 이질감을 검수한다. Unity/Web의 프로필 값과 기준 좌표는 공유하되 셰이더 구현 자체는 플랫폼별로 구분한다.

### Pilot art direction: soft scenery across the full view

Treat the composition as one expansive painted environment with subdued detail throughout. Far < middle < near is a *relative* sharpness ordering inside that soft range, not a license to make near scenery crisp. Use large value shapes and silhouettes in the far plane; preserve the path by value and silhouette in the middle plane; keep slightly clearer broad edges/brush texture and ground contact at the near perimeter. The independently rendered player and interactive props should read more crisply. Do not use uniform blur or heavy fog as a substitute for this art direction.

Judge art direction, derived sampling resolution and per-layer shader together at QHD; do not bake the sampling or shader profile into the PNG. Compare the soft baseline at rest and in lateral/depth motion. Reject legibility lost through blur, halos on transparent edges, or a near background layer competing with interactables.

### Review the generated set before enabling shaders

The one composed original defines palette, light direction, value grouping, brushwork and how edges soften with depth. The generation worker derives each transparent plane from that exact reference. Layers form one authored set before rendering; they are never independent illustrations with a shared color filter. In the first QHD check, composite without shaders at the original camera pose. Reject visible changes in style, lighting, layout, or seam/alpha behavior and revise the generated layer instead of masking them in a shader. In the second check, use the jointly versioned art reference, runtime sampling and role-specific shader profile. Add only missing brush grain, subtle atmospheric separation and contact accents. Compare the two at rest, in side travel and on depth entry. A stronger shader is not an acceptable substitute for a failed first check.

### Single-pilot hold

Produce only the mountain-gate pilot before any scale-up. Compare the QHD original, the plain stack in the same camera with separate gate/house props in place, and that same stack with the render profile. Check the same floor lane and lantern focal point while moving sideways and into depth. Deliver the comparison for explicit art-direction approval; do not submit another background set or animation batch just because this one passes technical validation. Existing published maps and already submitted loop jobs stay unchanged.

### Pilot movement and reveal acceptance

Use the original project proof camera and its actual limits, not an assumed pixel offset. In the no-shader pass compare four views: reference alignment, leftmost camera pose, rightmost camera pose, and the second-row reveal after the specific foreground cover clears. Capture the two traversals as well so brief gaps do not pass between stills. The far and middle art must extend continuously under whatever the actual camera or reveal uncovers. Derive hidden content from the same original’s structure, palette, light, and materials; leave visible anchors unchanged and keep the output canvas fixed. Inspect for gaps, old foreground silhouettes burned into the backing, and seams. Separately inspect premultiplied/filter edges: a clean edge does not recreate scenery missing behind a layer. Failures go back to layer artwork, not shader strength. This is part of the single pilot, with no live-map or pre-existing loop changes.

### 현재 Local 생성 계약: 정식 요청 한 건

새 요청은 원본과 함께 `far`, `middle`, `near`를 이 순서로 전부 작성한다. UI는 레이어별 요청 사항만 받고 ID·역할은 고정한다. 각 PNG는 원래 정식 요청 ID 아래에 완전한 의존성으로 계획되며, 이전 단계의 게시가 확인된 후 같은 원본으로 다음 단계가 실행된다. 내부 보관 슬롯의 식별자는 운영 기록을 위한 것이며 별도 정식 요청을 만들지 않는다. 기존 독립 하위 요청 방식으로 접수된 건만 종전 경로로 마무리한다. 생성·수정 모두 마지막 단계 검증 후 한 세트를 게시한다.

### 기존 깊이 원본을 여섯 장으로 다시 분리

`background.layer.workflow`에 `depthGroup: "split-six"`를 넣고, `reference`에 게시된 원경·중경·근경 세트의 번들 ID, 정식 요청 ID, 메인 원본 SHA를 지정합니다. 비율 옵션은 없으며 동일한 풀 캔버스에 순서대로 `sky`, `distant-scenery`, `middle-path`, `middle-props`, `near-path`, `near-props`를 새 이미지로 그립니다. 이전 세트를 수정하지 않습니다.

메인 원본 체크포인트(복사)는 비교용이며 실제 이미지 생성 6단계에 포함하지 않습니다. 각 2장 작업은 그 거리에 해당하는 원경·중경·근경의 원본 한 장을 사용합니다. 하늘만 불투명이며 나머지 다섯 장은 실제 사용 영역 밖을 투명하게 둡니다. 각 결과의 저장이 확인된 뒤 다음 단계가 실행되고 최종 게시에 여섯 장이 함께 들어갑니다. 재합성 화면에서 각 레이어 표시 여부를 독립적으로 조절할 수 있습니다.

### 원경 3장 · 총 7장
`depthGroup: "split-seven"`은 기존 `split-six`를 보존하는 별도 정식 계약이다.
원본(유지) 뒤에 `sky → distant-scenery → near-backdrop → middle-path → middle-props → near-path → near-props`가 순차 실행된다.
하늘만 불투명하고 나머지는 진짜 알파를 가진 QHD 레이어다. 가까운 배경은 원경 그룹의 앞쪽에서 중경 프랍 뒤를 이어 주며, 중경 원본 해시에 고정한다. 하늘과 먼 풍경은 원경 원본, 중경 길·프랍은 중경 원본, 근경 길·프랍은 근경 원본을 각자 사용한다. 결과는 하나의 공식 세트로만 게시한다.

배포 순서: Filex 저장 계약이 바뀐 릴리스는 OPS의 Filex 대상에서 PDS와 함께 먼저 적용한다. 동일 SHA의 Backend Stack을 독립적으로 앞서 적용하면 Filex 후보가 서로 다른 선행/후속 릴리스 경로를 요구하는 검증에서 거절될 수 있다. 파일 저장 계약과 이미지 워커가 함께 확인되기 전에는 신규 7장 요청을 접수하지 않는다.

### 영안 레이어 후속 변환
- `vision-six`와 `vision-seven`은 게시된 `split-six` 또는 `split-seven`의 동일 ID와 순서를 그대로 사용한다. 요청은 새 세트를 게시하며 비영안 원본 및 충돌 데이터는 변경하지 않는다.
- PDS는 같은 ID의 비영안 레이어 SHA-256과 전용 마스터 컨셉 `영안 배경 레이어 디자인 설계`를 고정한다. 레이어 작업은 이전 작업의 게시 확인 뒤 진행하지만, 이전 영안 결과를 다음 장의 참조로 쓰지 않는다. 비교에 쓰는 메인 원본만 복사한다.
- Filex는 요청된 원본 세트의 현재 게시 증명과 레이어별 다이제스트를 확인한다. 영안 결과에는 `sourceLayerSha256`을 기록하여 Local NGS에서 동일 위치·순서로 양쪽을 재합성한다.
- 같은 구도 안에서 먹빛·재질·조명만 바꾼다. 하늘은 불투명이며, 투명 레이어는 후보 실루엣이 벗어나면 재시도하고 통과 시 원본 알파를 유지한다.

### 원경 공통 원본 분리 (`split-seven-far`)
- 새 NGS 7장 분리는 기존의 원경·중경·근경 원본 3장을 그대로 이용한다. 하늘·먼 풍경·가까운 배경은 원경의 동일 해시를 입력으로 사용하며, 중경 길·프랍과 근경 길·프랍은 이전과 같다.
- 원경 원본은 게시된 결과 세트에 참조 자산으로 복사한다. `farSourceAsset`에 별도로 기록하되 7장의 재합성 대상인 `assets`에는 넣지 않는다. 옛 `split-seven`의 입력 계약을 바꾸지 않는다. 기존 및 신규 7장 결과에 대한 영안 후속 생성은 각각의 게시된 레이어 이미지를 그대로 참조한다.
- 상단 구도는 실제 캔버스를 자르지 않는다. 하늘은 상단에 구름과 질감을 두고 아래는 톤만 이어 전체 화면을 불투명하게 받친다. 먼 풍경은 지평선 주변의 넓고 낮은 띠와 필요한 겹침 여유만 남기고 아래는 투명하게 둔다. 생성된 먼 풍경은 가까운 배경의 입력이 아니다.

### 기본 신규 제작
- 기본 신규 접수는 한 정식 요청 안에서 첫 원본 1장 → 원경·중경·근경 3단 → 최종 7장을 순서대로 만든다. 신규 팝업은 `depthGroup` 또는 외부 배경 참조를 제출하지 않는다. 이미 등록된 이전 계약과 게시 결과는 그대로 보존한다.
- 신규 팝업의 원경 세부 지시는 하늘·먼 풍경·가까운 배경 입력란으로 나뉜다. 원경 중간본은 세 지시를 합쳐 참고하지만, 최종 세 단계에는 각각의 입력만 전달한다. 세 단계 모두 같은 원경 중간본 파일을 참조한다.
- 원경은 첫 원본을 참조한다. 중경은 첫 원본과 확정된 원경을, 근경은 첫 원본과 확정된 원경·중경을 순서대로 받는다. 이미 확정된 깊이의 이미지는 중복을 제외하는 데만 쓰며, 남은 근경 요소가 전혀 없을 때만 원본 화풍에 맞는 낮은 프랍과 이어지는 짧은 길을 보완한다. 하늘·먼 풍경·가까운 배경은 해당 요청에서 새로 만든 원경 단계, 중경 길·프랍은 중경 단계, 근경 길·프랍은 근경 단계의 파일과 해시를 참조한다. 새로 나오는 7장만 최종 합성에 쓰며, 3단 합성본은 검수용으로 별도 저장한다. 첫 원본은 양쪽 합성에 넣지 않는다. 하늘·먼 풍경·가까운 배경 3장의 생성 목표는 2560×960(8:3)이다. 도구가 다른 가로형 크기(예: 1536×1024)로 반환해도 원본 PNG를 자르거나 확대·패딩하지 않고 그대로 검증·저장한다. 게시 데이터의 width/height는 실제 PNG 크기, placement는 별도의 2560×1440 합성 좌표계 안 배치 영역을 나타낸다. 비교 뷰에서만 종횡비를 유지해 각 영역에 맞춘다. 하늘만 빈 좌우·하단을 뷰에서 가장자리 색으로 채우며, 먼 풍경과 가까운 배경의 알파는 그대로 사용한다. 기존 QHD 등록 결과에는 배치 메타가 없으므로 그대로 표시한다.
- 근경의 경계는 이미지 행이 아니라 카메라 거리와 가까운 물체의 접지 위치 및 그 길 구간으로 정한다. 물체는 프랍, 물체가 가렸던 지면은 길에만 넣는다. 달·해·별·구름 등 하늘 요소는 근경에서 제외한다.

### Local background-layer workspace

The workspace creates only a new source set (original → far → near → middle),
a pinned three-depth variation, or a pinned detailed split. Old request
implementations remain compatible with already-admitted jobs and historical
catalog rows but are not offered or admitted by the new Local workspace.

A variation copies the first original as a comparison reference and redraws
each depth from that depth's verified published plate. Camera, coordinates,
depth ownership and opacity coverage stay fixed. It publishes a separate
set and does not update or delete the selected baseline. Filex rejects
deletion of published baseline sets that contain the three verified depths.

Detailed split is one official request with exactly three ordered image-worker
jobs (far → middle → near). Each job receives one verified depth PNG and its
own brief. The default contract produces two PNGs per job: sky and remaining
distance; path and remaining middle; path and remaining near. The image worker
uses two per-plane model renders within each job, not one model call that
returns multiple images. The first job adopts the comparison original without
rendering it. All files in a job use one PDS save reservation and immutable
Filex slots. On retry, existing verified per-image receipts are reused.
The detail catalog appears only after all three jobs and all six outputs have
verified receipts. Catalog order remains far-to-near; old rows still render.

### Sequential scene continuation

The existing background.layer.workflow request can optionally carry
`sceneReference: {bundleId, officialRequestId, sha256, viewpoint}` for the staged
original → far → near → middle flow. This is not the split/regeneration `reference`.
NGS pins a published layer set's original; the viewpoint describes where the
player stands and looks, while `scene` describes the new composition. Stage zero
uses the pinned previous original as an Edit reference, reframing to the next
view. It must render a new opaque original and publish to a new set. The other
three stages refer to the new original and use their existing exclusions. The
same existing image worker and request graph are reused; no new worker routing,
implicit queueing, or detail-layer reference changes.

### 원경 유지 + 통바닥·전체 프랍

장면 이어 만들기에서 공개 옵션으로 고르는 `background.layer.workflow`의 입력 구성입니다.
`sceneReference`(게시 원본 핀 + 시점)와 함께 `far:far`, `whole-ground:middle`,
`whole-props:near`를 요청합니다. 뒤의 두 role은 합성 순서/알파 검증용으로만 쓰며,
장면을 거리상 근·중경으로 잘라내지 않습니다. 기존 요청과 게시본은 바뀌지 않습니다.

플래너는 신규 원본을 먼저 생성하고, 기존 원경 방식과 두 분리 작업을 각각 새 원본에만
의존하도록 등록합니다. 통바닥은 가려진 땅을 복원하고 원래 좌표를 유지합니다. 전체
프랍은 본채·자연물 등을 원래 좌표에 분리합니다. 검증된 사전 판단에서 분리할 프랍이
없으면 `no_props`로 정상 완료하고 빈 PNG를 게시하지 않습니다.

### 통프랍 스프라이트 시트 상세 분리

게시된 `far / whole-ground / whole-props` 세트를 참조하는 정식 생성 옵션 `detail-prop-sheet`입니다.
Request/Planner는 참조 원본 연결 후 서로 독립적인 `sky:far`, `distant-scenery:middle`, `prop-sheet:near` 작업을 등록합니다.
PDS가 해시를 검증한 같은 `far` PNG를 하늘판과 나머지 원경판에 각각 전달하고, 시트 작업에는 `whole-props` PNG만 전달합니다. 땅 작업은 없으며 기존 자산을 변경하지 않습니다.
하늘판은 채워진 배경, 나머지 원경판은 하늘을 뺀 투명 PNG입니다. 기존 시트 전용 게시본은 목록에서 그대로 읽을 수 있지만 새 요청은 세 작업을 모두 등록합니다.
워커는 투명 시트를 한 장만 요청하고, 투명 여백으로 위쪽의 집·언덕과 아래 양쪽의 돌 구역을 나눌 수 있는지 확인합니다.
시트는 Filex로 게시하고, NGS 결과의 개별 PNG 준비는 시트를 무손실로 잘라 내려받기만 합니다. 자동 배치·좌표 내보내기·후속 생성은 없습니다.

### 3단 변형과 상세 분리 배치

- 3단 생성은 선택한 기준 세트의 원본을 유지하고 같은 종류의 레이어 세트를 별도 폴더에 추가합니다. 원·중·근경 또는 원경·통바닥·통프랍은 기준 세트의 슬롯과 각각 대응합니다.
- 통프랍 상세 분리는 기준 통프랍 원본을 편집해 시트 PNG를 만들고, 하늘과 하늘 외 원경을 별도 생성합니다. Filex는 투명 여백으로 시트를 무손실 분리하고, 같은 결과 폴더에 개별 프랍 PNG들과 선택한 기준의 땅 PNG를 원본 그대로 게시합니다. 시트는 보관용이며 배치 파일 목록에는 포함하지 않습니다.
- 맵 배치 메타는 해당 상세 분리 세트의 개별 이미지 해시, 표시 순번, 좌표, 크기, 가시성을 담습니다. `placement.json`은 현재 배치이며 `placements/<revision>.json`을 고르면 후속 맵 제작에서 고정 참조할 수 있습니다.

### 상세 분리 부분 교체

`background.layer.update`에서 `depthGroup: "detail-prop-sheet"` 및
`replaceSection: "far" | "props"`를 지정한다. 기존 게시 대상의 `targetId`,
`expectedRevision`, 원경/통프랍이 들어 있는 상위 기준의 `reference`를 함께 고정한다.
레이어 선언은 기존 슬롯 순서를 유지하지만, Planner는 원경이면 하늘·산 두 작업,
프랍이면 시트 작업 하나만 등록한다. 원본 복사나 땅 생성 작업이 추가되지 않는다.
원경 두 작업은 각자 같은 상위 원경을, 시트 작업은 기존 상위 통프랍을 참고한다.
선택 작업에 대한 파일과 게시 증명이 모두 확인된 뒤, Filex에서 해당 슬롯만 교체한다.
