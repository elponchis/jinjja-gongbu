# SPEC

## 1. 정의

순공 시간 = 착석 시간 - 휴대폰 사용 시간 - 졸음 시간 - 자리 이탈 시간

- 착석 : 좌석 ROI 안에서 person이 검출된 상태. 엎드려 가만히 있는 중에는 사람이 안 보여도 착석으로 본다 (3절 F1)
- 휴대폰 사용 : 착석 중 손에 든 휴대폰이 검출되는 구간 (화면을 보는지는 구분하지 않는다). 책상에 놓여만 있는 휴대폰과 필기하는 손의 오검출은 차감하지 않는다
- 졸음 : 착석 중 엎드린 자세로 움직임이 없는 상태가 drowsy_sec 이상 이어진 구간
- 이탈 : ROI 안에 person이 없는 구간. away_sec 이상 지속되면 세션 종료

## 2. 자유 기능 (최대 3개)

| 번호 | 이름 | 해결하는 문제 | Edge | Service | Client |
|---|---|---|---|---|---|
| F1 | 순공 세션 측정 | 기본 시스템은 검출 순간마다 게시물만 쌓이고, 얼마나 앉아 있었는지는 알 수 없다 | ROI 착석 판정, 세션 분할, 상태가 바뀌는 순간 캡처 게시 | 세션 모델, 목록/획득 API, 재계산 | 오늘 순공, 세션 목록/상세 |
| F2 | 휴대폰 거치/사용 구분 | 검출 여부만 쓰면 책상에 놓인 휴대폰도 사용으로 집계된다 | 내 펜과 휴대폰 등록, 사용 후보 판정(박스 모양, 신뢰도, 외형), 상태 전이, 근거 캡처, 캘리브레이션 샘플 수집 | 구간 모델, 임계값 산출 | 구간 표시, 캘리브레이션 화면 |
| F3 | 졸음 판정 | 엎드려 자도 person이 검출되어 공부 시간으로 기록된다 | 엎드린 자세 등록(초기 설정 4단계), 엎드림과 정지 판정, 근거 캡처 | 구간 종류 추가, 엎드린 자세 높이 저장(lie_height, lie_conf), 재계산 | 졸음 구간 표시, 엎드린 자세 등록 여부 표시 |

캘리브레이션(초기 설정)은 F2와 같은 문제를 푸는 것이라 F2에 포함하고, 엎드린 자세 등록 단계는 F3에 속한다.
앱에서 구간을 교정해 임계값을 다시 맞추는 기능은 계획만 하고 구현하지 않았다 (10절 한계).

줄 번호는 커밋 a959464 기준이다.

## 3. 판정 (Edge)

### F1 착석과 세션

모든 위치는 `Edge_System/yolov5/study_session.py` 기준이다.

- 착석 : 중심이 ROI 안인 person 박스 중 가장 큰 것 (`seated_box` :46)
- 착석 conf 기준은 둘이다 (`pick_seated` :60, `StudySessionRecorder.PERSON_CONF`, `KEEP_CONF` :274-275)
  - 세션이 시작되기 전 : conf >= 0.5
  - 세션 중 : conf >= 0.3 (엎드리면 conf가 0.5 밑으로 떨어지기 때문, TEST_LOG F3 1차)
  - detect.py는 conf >= 0.3인 person 박스만 넘긴다 (`detect.py:270`)
- 엎드림+정지가 이어지는 중에는 사람이 안 보여도 착석으로 본다 (`add` :379, `drowsy.py` `holding` :82). 최대 1800초 (`DrowsyTracker` `hidden_max` :39)
- ROI는 환경변수 SEAT_ROI > 판정 설정의 roi(초기 설정 값) > 기본값 (0.2, 0.0, 0.8, 1.0) 순서로 정한다 (`__init__` :284-290, `parse_roi` :35-43)
  - 초기 설정 1단계의 person 박스 중앙값을 좌우로 화면 폭의 0.1씩 넓히고, 세로는 0~1 전체로 둔다 (`tools/calibrate.py` `ROI_MARGIN` :54, :166-171)
- 착석이 5초 이어지면 세션 시작, 시작 시각은 처음 앉은 시각 (`SessionTracker.update` :92-107). 1초 넘게 끊기면 처음부터 다시 센다 (:97)
- 이탈이 5초 미만이면 무시 (:110)
- 이탈이 5초 이상 away_sec(기본 120초) 미만이면 같은 세션의 away 구간으로 게시 (:110-111)
- 이탈이 away_sec 이상이면 세션 종료, 종료 시각은 마지막으로 앉아 있던 시각 (:116-118)
- 5초, 5초, 120초는 환경변수 SEAT_START_SEC, SEAT_BLIP_SEC, SEAT_AWAY_SEC로 바꿀 수 있다 (:291-294). away_sec는 판정 설정에서도 읽는다
- 프로그램 종료(q, Ctrl+C) 때 열린 세션을 닫는다 (`close` :421, `atexit` :320). 강제 종료로 남은 세션은 다음 실행 때 마지막 구간 끝(없으면 시작 시각)으로 닫는다 (`SessionClient.close_leftovers` :217)

게시 (기본 요구조건 1-2 Change Detection, 1-4 게시 API)

상태가 바뀌는 순간에만 그 순간의 화면을 Image Blog 게시물(`POST /api_root/Post/`)로 올린다 (`SessionClient.handle` :230-269, `post_evidence` :203).

| 순간 | 제목 (`event_title` :139-143) | 캡처 | 위치 |
|---|---|---|---|
| 착석 (세션 시작) | `5667 착석 HH:MM:SS` | 5초 이어 앉아 세션이 시작된 프레임 | :233-239 |
| 휴대폰 사용 구간 끝 | `5667 휴대폰 사용 HH:MM:SS~HH:MM:SS (N초)` | 구간 안 conf가 가장 높은 프레임 (`phone_usage.py` `update` :93-96) | :247-257 |
| 졸음 구간 끝 | `5667 졸음 HH:MM:SS~HH:MM:SS (N초)` | 졸음이 확정된 프레임 (`drowsy.py` :154-157) | :247-257 |
| 자리 이탈 구간 끝 | `5667 자리 이탈 HH:MM:SS~HH:MM:SS (N초)` | 자리로 돌아온 프레임 | :240-246 |
| 공부 끝 (세션 종료) | `5667 공부 끝 HH:MM:SS`, 본문 "착석 N초, 순공 M:SS" | 종료 프레임 | :258-269 |

- 물체가 새로 나타날 때마다 게시하던 공통평가 02의 방식(`changedetection.py` `add`, `send`)은 남겨 두되 기본으로 끈다. 환경변수 `OBJECT_POSTS=1`이면 켜진다 (`detect.py:35`, `:331`)
- 로그인과 재로그인은 `changedetection.py`의 `ChangeDetection.ensure_login`(:65)이 맡는다. 서버에 닿지 않으면 종료하지 않고 검출을 계속하며, 게시는 건너뛰고 10초(`RETRY_SEC` :39, `SessionClient.RETRY_SEC` :154)마다 다시 시도한다 (`SessionClient._call` :173-197). 건너뛴 게시는 다시 보내지 않는다 (10절 한계)

- 시험: `Edge_System/tests/test_study_session.py`, `test_server_down.py`

### F2 휴대폰 사용

처음에는 박스 이동량으로 거치와 사용을 나누려 했으나, 검출 특성 측정(docs/TEST_LOG.md)에서 전제가 반대로 나왔다.
사용 중인 휴대폰은 손에 들려 거의 움직이지 않고(3초 흔들림 0.002), 움직이는 것은 필기하는 손이었다(0.016).
또 펜을 쥔 손이 cell phone으로 자주 잡히고(필기만 해도 프레임의 50%), 엎어 둔 휴대폰은 remote로 잡혔다.
그래서 이동량 대신 박스 모양과 신뢰도로 프레임마다 사용 후보를 고르고, 지속 시간으로 구간을 만든다.
여기에 초기 설정에서 등록한 '내 펜', '내 휴대폰'의 외형과 비교하는 조건을 더한다.

프레임 판정

| 판정 | 조건 | 근거 (측정값) |
|---|---|---|
| 사용 후보 | cell phone, 박스 h/w < ar_max, conf >= use_conf, sim_phone > sim_pen | 사용 중은 가로 박스, 중앙값 0.84 |
| 필기 오검출 (무시) | cell phone, 세로 박스 또는 conf < use_conf, 또는 등록한 펜과 더 닮음 | 펜을 쥔 손은 세로 박스(최대 0.85), 가로로 잡혀도 중앙값 0.29 |
| 거치 (무시) | remote, 또는 conf < use_conf 인 cell phone | 놓인 휴대폰은 비스듬히 보여 0.36~0.44, 엎어 두면 remote 0.81 |

- sim_phone, sim_pen : 박스 이미지의 HSV 색 분포(H 18칸 x S 8칸)와 등록 분포의 상관계수
- 위치(책상선) 조건은 쓰지 않는다. 두 측정 로그에서 책상선 조건을 넣고 뺀 결과가 모든 조건에서 같았고,
  휴대폰을 옮기면 의미가 없어지기 때문이다
- 등록 외형은 펜과 휴대폰을 구분하는 데 쓴다. 놓인 내 휴대폰도 외형은 같으므로, 거치와 사용은 신뢰도와 구간 규칙으로 구분한다

구간

    use_ratio = 최근 3초 프레임 중 사용 후보 프레임 비율

- use_ratio >= 0.6 이 2초 지속 : 사용 시작
- use_ratio < 0.2 가 5초 지속 : 사용 종료
- 구간 종료 시 근거 캡처 1장과 metric(구간 내 사용 후보 박스 conf 중앙값)을 함께 게시
- 3초, 0.6, 0.2, 2초, 5초는 `PhoneTracker.__init__`의 기본값이다 (`phone_usage.py:67`). 측정으로 바꾸지 않았다
- 프레임 판정은 `phone_usage.py` `is_wide`(:46, h/w < ar_max), `is_use_candidate`(:51-57), 구간은 `PhoneTracker.update`(:87)

초기 설정 (`Edge_System/tools/calibrate.py`): 최초 1회, 5단계. 단계마다 준비 8초(`--prep` :75) 뒤 10초 측정(`--step-sec` :74), 각 단계 첫 1초는 버림. 모두 약 1분 30초

| 단계 | 안내 (`STEPS` :45-51) | 얻는 값 |
|---|---|---|
| 1 | 평소처럼 앉기 | person 박스(conf >= 0.5) 중앙값으로 ROI 생성, 기준 박스 높이 h0 (:166-171) |
| 2 | 펜을 들고 필기 (휴대폰은 치우기) | 펜 오검출 가로 박스 conf 상위값 c_pen, 펜 박스 색 분포 hist_pen |
| 3 | 휴대폰을 들고 사용 | 사용 박스 conf 하위값 c_use, 휴대폰 가로 박스 색 분포 hist_phone |
| 4 | 책상에 엎드려 가만히 있기 (F3) | 1단계 박스 중심 근처(가로 0.3 이내)에서 가장 큰 person 박스 높이와 conf의 중앙값 → lie_height, lie_conf (:122-132, :173-175). 프레임의 30% 이상에서 보였을 때만 등록 |
| 5 | 자리 비우기 | 빈 좌석 확인 (ROI 안 person 프레임 비율, 출력만) |

    use_conf = ( c_pen + c_use ) / 2       c_pen은 가로 박스 conf 95퍼센타일, c_use는 10퍼센타일
                                           (Service_System/blog/models.py `compute_use_conf` :139-157)
    ar_max   = 1.0 (고정, 측정값 기준)
    hist_pen, hist_phone = 단계 2, 3에서 잡힌 cell phone 박스 색 분포의 평균

- use_conf는 [0.5, 0.9]로 제한한다 (models.py:157)
- c_pen >= c_use 이거나 단계 3에서 가로 박스가 없으면 캘리브레이션 실패로 알리고 카메라 위치를 바꿔 다시 한다 (models.py:152-156, views.py `calibrate` :249-257)
- 성공하면 version이 1 오르고 roi, base_height, lie_height, lie_conf, 색 분포를 함께 저장한다 (views.py:258-267)
- 판정 설정이 없을 때(등록 전) Edge는 use_conf 0.735를 쓴다 (`StudySessionRecorder.DEFAULT_USE_CONF` :277)
- 1차 측정 데이터에 적용하면 use_conf = (0.69 + 0.78) / 2 = 0.735.
  이 값(외형 조건 제외)으로 필기 0%, 엎어 둔 거치 0%, 화면 위 거치 1.9%, 사용 98.6% 프레임이 사용 후보가 되고,
  구간 규칙까지 적용하면 필기, 거치, 펜 들고 생각은 모두 0초, 사용은 59.9초/60초로 판정된다
- 외형 조건의 효과는 10분 혼합 측정(T11)에서 외형 조건이 있는 규칙과 없는 규칙을 비교해 확인한다
  (`Edge_System/tools/mixed_test.py`)

남은 문제

- 펜을 들고 생각하는 자세 : 2차 측정(턱 괴고 생각, 펜을 가로로 쥐고 생각)에서 사용 후보 프레임은 1.3%, 1.7%였고
  흩어져 있어 구간 규칙에서 모두 걸러졌다 (사용 판정 0초, docs/TEST_LOG.md). 화면 밝기 조건은 넣지 않는다.
  카메라 위치나 사용자가 바뀌면 다시 확인이 필요하다.
- 휴대폰을 들고만 있고 화면을 보지 않는 경우는 사용과 구분되지 않는다 (2차 측정에서 57.6초/60초 사용 판정).
  손에 든 휴대폰은 사용으로 본다고 정의한다. 교정 기능은 구현하지 않았다 (10절 한계).
- 외부 비전 API(Claude 등)로 판정하는 방안은 쓰지 않는다. 영상이 Edge 밖으로 나가고,
  판정 근거를 수식으로 설명하거나 재현할 수 없기 때문이다.

교정 (계획만 하고 구현하지 않음. 서버의 `dismissed` 필드와 재계산은 있으나 앱의 교정 화면과 `recalibrate` API는 없다)

- 오탐으로 교정된 구간의 metric 최대값 m_fp, 놓친 구간의 metric 최소값 m_fn
- m_fn 없음 : use_conf = m_fp + 0.05
- m_fn 있음 : use_conf = (m_fp + m_fn) / 2
- [0.5, 0.9]로 제한, 교정 샘플 3개 미만이면 보정하지 않음, 보정마다 version 증가
- 앱은 metric이 임계값 근처인 구간만 확인 카드로 올린다. 무시하면 시스템 판정 유지

### F3 졸음

모든 위치는 `Edge_System/yolov5/drowsy.py` 기준이다. h0는 초기 설정 1단계의 기준 높이, lie_height는 4단계의 엎드린 자세 높이(둘 다 화면 높이 대비 비율)다.

- 엎드림 (`DrowsyTracker.lying` :71-74)
  - 엎드린 자세를 등록했고 lie_height가 h0와 5% 넘게 다르면(`lie_mode` :66-69) : 지금 박스 높이가 h0보다 lie_height에 더 가까우면 엎드림.
    카메라 구도에 따라 엎드릴 때 박스가 작아지기도 커지기도 해서(노트북 웹캠에서는 h0의 1.19~1.22배) 직접 잰 값과 비교한다
  - 등록하지 않았으면 : 박스 높이 < 0.6 * h0 (`low_ratio` :37)
- 정지 : 최근 10초 박스 중심 이동 범위 / 박스 대각선 중앙값 < 0.05 (`still` :86-94, `still_win`, `still_ratio` :37-38)
- 엎드림과 정지가 함께 drowsy_sec(기본 180초) 이어지면 졸음. 구간 시작은 정지 판정에 쓴 10초 창의 시작 시각(엎드린 시각) (`update` :147-157)
- 졸음 끝 (`recovered` :76-79, `update` :137-145)
  - 등록한 경우 : 엎드림이 아니게 된 상태가 2초 이어지면 끝 (`recover_sec` :38)
  - 등록하지 않은 경우 : 박스 높이 >= 0.8 * h0 가 2초 이어지면 끝 (`high_ratio` :37)
  - 끝 시각은 처음 돌아온 시각
- 엎드림+정지 중에 사람이 안 보이면(얼굴이 가려져 conf 0.3 미만) 계속 엎드린 것으로 보고 조건을 이어 간다. 최대 1800초 (`hidden_max` :39, `update` :106-113). 그동안 F1도 착석으로 본다
- 그 밖에 높이가 경계에서 흔들리거나 검출이 잠깐 빠지는 것은 3초까지 봐준다 (`grace_sec` :38, :114-117, :158-160)
- 고개를 숙여 필기하는 자세는 손과 머리가 움직여 정지 조건에 걸리지 않는다
- 대상 박스 : F1 착석 박스와 같다 (`study_session.py` `add` :376-377, :391)
- h0가 없으면(등록 전) 세션 첫 30초 박스 높이 중앙값을 쓴다 (`auto_sec` :38, :126-132)
- metric : 구간 안 박스 높이 / h0 의 중앙값 (`_finish` :170-174). 근거 캡처 : 졸음이 확정된 프레임 (:154-157), 게시물 제목 `5667 졸음 HH:MM:SS~HH:MM:SS (N초)`
- drowsy_sec 는 판정 설정(DetectorConfig)에서 읽고, 환경변수 DROWSY_SEC로 바꿀 수 있다 (`study_session.py:305`, :343). 실제 카메라 확인과 시연에서는 60초, 20초로 줄였다
- 0.6, 0.8, 0.05, 10초, 2초, 3초는 `DrowsyTracker.__init__`의 기본값이다 (:37-39). 측정으로 바꾸지 않았다

## 4. 데이터 모델 (Service)

| 모델 | 필드 |
|---|---|
| StudySession | author, started_at, ended_at, seated_sec, net_sec, config_ver |
| Segment | session, kind(phone/drowsy/away), started_at, ended_at, metric, evidence(Post), dismissed, corrected_at |
| DetectorConfig | author, version, roi, base_height, lie_height, lie_conf, use_conf, ar_max, hist_pen, hist_phone, c_pen, c_use, n_pen, n_phone, away_sec, drowsy_sec, calibrated_at (Service_System/blog/models.py:160-178) |

    seated_sec = ended_at - started_at (진행 중이면 지금까지)
    net_sec = seated_sec - (dismissed가 아닌 구간들의 합집합 길이)

겹친 구간(예: 휴대폰 사용 중 졸음)은 한 번만 뺀다. 구간이 게시되거나 교정되면 서버가 바로 다시 계산한다.

근거 캡처는 기존 Image Blog의 Post를 그대로 쓴다.

## 5. API

| 메서드, 경로 | 용도 | 호출 |
|---|---|---|
| POST /api-token-auth/ | 토큰 발급 | Edge, App |
| POST /api_root/Post/ | 캡처 게시 | Edge |
| GET /api_root/images/?date=&q=&author=&page=&size= | 이미지 목록 (2-4, 최신순 10개씩, 인증 필요) | App |
| GET /api_root/images/<id>/ | 이미지 획득 (2-4, 본문, 크기, 파일 크기) | App |
| POST /api_root/sessions/ | 세션 시작 | Edge |
| PATCH /api_root/sessions/<id>/ | 세션 종료 | Edge |
| POST /api_root/segments/ | 구간 게시 | Edge |
| GET /api_root/sessions/?date=&open=1 | 목록 (open=1은 진행 중만) | App, Edge |
| GET /api_root/sessions/summary/?date= | 하루 합계 (순공, 착석, 종류별 차감) | App |
| GET /api_root/sessions/<id>/ | 획득 (구간 포함) | App |
| PATCH /api_root/segments/<id>/ | 교정 (API만 있고 앱에서 호출하지 않음) | - |
| GET /api_root/config/ | 설정 조회 | Edge, App |
| POST /api_root/config/calibrate/ | 캘리브레이션 샘플로 임계값 산출 | Edge |

`POST /api_root/config/recalibrate/`(교정 이력으로 보정)는 계획했으나 구현하지 않았다.

인증은 Authorization: Token <key>.

## 6. 검증

아래 T1~T11은 계획한 시나리오다. 실제로는 F1~F3를 실제 카메라로 한 번씩 확인했고(docs/TEST_LOG.md), 시나리오 대부분은 시각을 넣어 돌리는 자동 시험으로 대신했다. 대응 관계는 docs/TEST_LOG.md "시나리오 결과"에 있다.

기준 측정 : ch08 기본 시스템(공통평가 02 코드)을 같은 자리에서 실행해 게시 건수와 오집계를 기록한다. 보고서의 "직접 관찰한 문제"와 각 기능의 "적용 전"에 쓴다.

| 번호 | 시나리오 | 기대 | 관련 |
|---|---|---|---|
| T1 | 10분 연속 착석, 휴대폰 없음 | 순공 10:00 | F1 |
| T2 | 착석 중 30초 이탈 | 같은 세션 유지 | F1 |
| T3 | 착석 중 3분 이탈 | 세션 2개 | F1 |
| T4 | 착석 5분 중 1분 휴대폰 사용 | 순공 4:00 | F2 |
| T5 | 휴대폰을 책상에 둔 채 5분 착석 | 순공 5:00, 차감 0 | F2 |
| T6 | T5 상태에서 2회 들었다 놓기 | 사용 구간 2개 | F2 |
| T7 | 기준 방식(cell phone 검출 여부)과 캘리브레이션 임계값으로 T4~T6, T10 반복 | 오차 감소 | F2 |
| T8 | 착석 중 5분 엎드림 | 순공에서 엎드린 시간 차감 | F3 |
| T9 | 고개를 숙여 5분 필기 | 차감 0 | F3 |
| T10 | 휴대폰 없이 5분 필기 | 순공 5:00, 휴대폰 차감 0 | F2 |
| T11 | 10분 혼합 (필기, 생각, 거치, 사용 1분 x 2), 스페이스바로 정답 기록 | 사용 판정 오차 ±10초, 외형 조건 유무 비교 | F2 |

지표 : 순공 시간 오차(초, %), 휴대폰 사용 판정 Precision/Recall, 거치 오탐률, 필기 자세 오탐률, 필기 손의 휴대폰 오탐률.
직접 측정은 키 입력으로 구간 시작과 끝을 기록하는 스크립트로 한다.

## 7. 증빙 규칙 (보고서 양식 v2.0)

- 실행 중인 화면을 직접 캡처. 주소창, 터미널 경로, 계정, 시각 중 두 가지 이상
- 본인 웹캠 입력만 사용. 테스트 데이터에 학번 뒤 4자리
- 오류가 나면 고치기 전에 먼저 캡처 (문제 해결 기록)
- 비밀번호, 토큰은 환경변수로만
- 외부 원본 코드와 이전 과제 코드는 본인 작업과 분리된 커밋으로 가져온다

## 8. 커밋 단계

1. 구조와 문서
2. 외부 원본 가져오기 (yolov5 / 공통평가 서버 / 공통평가 앱, 각각 별도 커밋)
3. 기준 측정 기록
4. 기본 요구조건 (2-4 목록/획득 API, 3.2 앱 연동)
5. F1, F2, F3 순서로 구현
6. 테스트 결과, 수정

## 9. 계획과 달라진 점

| 대상 | 처음 계획 | 바꾼 것 | 바꾼 이유 | 근거 |
|---|---|---|---|---|
| F2 휴대폰 사용 | cell phone 박스의 이동량으로 거치(정지)와 사용(움직임)을 나눈다 | 박스 모양(가로), 신뢰도(use_conf), 등록한 펜과 휴대폰의 색 분포로 프레임마다 사용 후보를 고르고, 지속 시간으로 구간을 만든다 (`phone_usage.py` `is_use_candidate` :51, `PhoneTracker` :60) | 측정해 보니 전제가 반대였다. 손에 든 휴대폰은 거의 움직이지 않았고(3초 흔들림 0.002), 움직이는 것은 필기하는 손이었다(0.016). 펜을 쥔 손이 cell phone으로 잡혔고(기준 측정 42.7%, 74.4% 프레임), 그 박스는 세로였으며 사용 중 휴대폰은 가로였다 | docs/logs/probe_20261204_034043.csv, probe_20261204_170336.csv, base1.log, base2.log, docs/TEST_LOG.md "휴대폰 검출 특성 측정" |
| F3 졸음 | 엎드리면 박스가 낮아진다고 보고, 높이 < 0.6·h0 이면 엎드림, 0.8·h0 이상이면 끝 | 초기 설정에 "책상에 엎드려 가만히 있기" 단계를 넣어 엎드린 높이(lie_height)를 재고, h0와 lie_height 중 가까운 쪽으로 판정한다 (`drowsy.py` `lying` :71-74). 세션 중 착석 conf 기준을 0.3으로 낮추고, 엎드림+정지 중 사람이 안 보이면 계속 엎드린 것으로 본다 | 노트북 웹캠은 얼굴 바로 앞에 있어서, 엎드리면 머리와 팔이 화면을 채워 박스가 오히려 h0의 1.19배로 커졌다. 또 엎드리면 person conf가 0.5 밑으로 떨어져 자리 이탈로 처리되었다 | docs/logs/f3_live_20261208_143616.log, f3_live_20261208_144722.log, docs/captures/f3_lying_box_grows_144905.jpg (실패), docs/logs/f3_live_20261208_150720.log, docs/captures/f3_evidence_post88_150912.jpg (성공). 커밋 a83092b, e73e725, 2cf5d23, 7e98b10 |
| 게시 방식 (1-2, 1-4) | 공통평가 02의 방식 그대로, 새 물체가 나타날 때마다 `5667 person`, `5667 bottle` 같은 게시물을 올린다 | 착석, 휴대폰 사용, 졸음, 자리 이탈, 공부 끝 순간에만 `5667 <사건> 시각` 제목으로 그 순간 화면을 게시한다 (`study_session.py` `handle` :230-269). 물체 게시는 `OBJECT_POSTS=1`일 때만 (`detect.py:35`, :331) | 물체 게시물은 순공과 무관한 사물(병, 포크, 의자)까지 5분에 4~17건씩 쌓였고, 무엇이 왜 차감되었는지 알려 주지 못했다. 상태가 바뀐 순간의 캡처는 그 자체로 차감 구간의 근거가 된다 | docs/logs/base1~3.log, docs/captures/base1_bloglist (5분 17, 13, 4건), docs/TEST_LOG.md "기준 측정". 커밋 68d4834 |

## 10. 한계

| 한계 | 내용 | 근거 |
|---|---|---|
| 서버가 꺼진 동안의 기록 유실 | Edge는 종료하지 않고 검출을 계속하지만, 그동안의 세션 시작, 구간, 게시물은 다시 보내지 않는다. 서버가 살아나도 그 세션은 서버에 없다 | `study_session.py` `SessionClient._call` :173-197, `Edge_System/tests/test_server_down.py` `test_server_comes_back_config_and_posts_resume` |
| 게시물 API에 소유자 검사 없음 | `/api_root/Post/`는 로그인만 하면 누구나 남의 게시물을 고치거나 지울 수 있다 (공통평가 01 코드 그대로). 조회용 계정으로 근거 게시물을 지울 수도 있다 | `Service_System/blog/views.py` `IntruderImage` :117-119 |
| 좌석 영역은 가로만 본다 | ROI 세로는 0~1 전체라, 같은 가로 범위 뒤쪽을 지나가는 사람도 착석 후보가 된다. 가장 큰 박스 하나만 보므로 한 사람, 한 자리만 다룬다 | `study_session.py` `seated_box` :46-57, `tools/calibrate.py` :166-171 |
| 색 분포의 조명 의존 | 등록한 펜, 휴대폰 색 분포(H, S)는 등록할 때의 조명에서 잰 값이다. 조명이 크게 바뀌면 sim_phone과 sim_pen 비교가 틀릴 수 있다. 다시 등록해야 한다 | `phone_usage.py` `hist` :25, `sim` :34 |
| 앉는 거리가 바뀌면 엎드림을 잘못 판정한다 | 엎드림은 등록한 h0와 lie_height 중 가까운 쪽으로 정한다. 등록할 때보다 카메라에 가까이 앉으면 똑바로 앉아도 h/h0가 1.37이 되어 엎드린 자세(1.22)에 더 가깝다. 시연에서 필기 중 졸음 조건이 켜졌고, 졸음이 확정된 뒤 고개를 들어도 끝나지 않았다 | docs/logs/demo_20261208_173749.log (17:38:49 `h/h0=1.26 drowsy=cond`, 17:42:15 `h/h0=1.39 drowsy=active`). 촬영 자리에서 다시 등록한 뒤에도, 자리로 돌아와 당겨 앉자 h/h0 1.14~1.17로 경계(1.135)를 넘어 똑바로 앉은 30초가 졸음으로 판정되었다 (docs/logs/demo_20261208_192512.log 19:32:02~19:32:32, 게시물 #100) |
| 엎드린 채 자리를 뜨면 최대 30분 졸음으로 남는다 | 엎드림+정지 중 사람이 안 보이면 1800초까지 계속 엎드린 것으로 본다. 그동안은 자리 이탈도, 세션 종료(120초)도 일어나지 않는다. 순공은 늘지 않지만 세션이 늦게 끝난다 | `drowsy.py` `hidden_max` :39, `update` :106-113, docs/logs/demo_20261208_173749.log (17:42:56부터 `seated=hold`) |
| 휴대폰을 들고만 있어도 사용 | 화면을 보는지는 판정하지 않는다. 2차 측정에서 들고만 있기 57.6초/60초가 사용으로 판정되었다 | docs/TEST_LOG.md "휴대폰 검출 특성 측정 2차" |
| 교정 기능 미구현 | 앱에서 잘못된 구간을 지우거나 임계값을 다시 맞추는 기능은 없다. 서버의 `dismissed` 필드와 재계산, `PATCH /api_root/segments/<id>/`만 있다 | `Service_System/blog/models.py` :96, 앱에 호출 없음 |
| Edge 시계 기준 | 세션과 구간 시각은 노트북 시계(`datetime.now()`)로 정해 서버에 보낸다. 노트북 시계가 틀리면 기록도 틀린다 | `study_session.py` `now` :354-356 |
| 강제 종료한 세션의 끝 시각 | 창을 강제로 닫으면 세션이 열린 채 남고, 다음 실행 때 마지막 구간 끝(없으면 시작 시각)으로 닫는다. 실제보다 짧게 기록된다 | `study_session.py` `close_leftovers` :217-228 |
| 다른 계정의 세션은 보이지 않는다 | 세션, 구간, 판정 설정은 로그인한 계정 본인 것만 보인다. 조회용 계정(grader)으로는 elponchis의 세션을 볼 수 없다 | `Service_System/blog/views.py` `SessionViewSet.get_queryset` :190, `SegmentViewSet.get_queryset` :232 |
| 기본 졸음 기준 180초는 실제 카메라로 확인하지 않았다 | 실제 카메라 확인은 DROWSY_SEC 60초, 시연은 20초로 했다. 판정 규칙은 같고 지속 시간만 다르다 | docs/TEST_LOG.md "F3 실제 카메라 확인" |
| 시나리오 T1~T11의 오차는 재지 않았다 | 스톱워치로 정답을 재서 오차를 구하는 측정은 하지 않았다. F1~F3 실제 카메라 확인 각 1회와 자동 시험으로 대신했다 | docs/TEST_LOG.md "시나리오 결과" |
