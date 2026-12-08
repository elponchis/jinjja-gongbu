# 진짜 공부해?

웹캠 기반 순공 시간 계측 서비스.
모바일/웹서비스 프로젝트 기말 과제.

## 무엇을 하는가

공부시간 앱은 시작과 끝 버튼을 누르는 자기신고 방식이라, 자리에 앉아 휴대폰을 본 시간도 공부 시간으로 기록된다.
이 서비스는 노트북 웹캠으로 착석, 휴대폰 사용, 졸음을 판정해 순수 공부 시간만 남긴다. 버튼은 누르지 않는다.

    순공 시간 = 착석 시간 - 휴대폰 사용 시간 - 졸음 시간 - 자리 이탈 시간

## 자유 기능

| 번호 | 이름 | 내용 |
|---|---|---|
| F1 | 순공 세션 측정 | 좌석 영역 안의 착석을 판정하고, 짧은 이탈은 흡수하며 세션 단위로 기록한다. 착석, 휴대폰 사용, 졸음, 자리 이탈, 공부 끝 순간에만 그 화면을 `5667 <사건> 시각` 제목으로 게시한다 |
| F2 | 휴대폰 거치/사용 구분 | 처음 설정할 때 내 펜과 휴대폰을 카메라에 보여 등록하고, 검출 박스의 모양, 신뢰도, 등록한 외형으로 손에 든 휴대폰만 사용으로 판정한다. 책상에 놓인 휴대폰과 필기하는 손의 오검출은 뺀다. 초기 설정은 5단계(앉기, 펜 필기, 휴대폰 사용, 엎드리기, 자리 비우기), 약 1분 30초 |
| F3 | 졸음 판정 | 초기 설정에서 엎드린 자세를 등록하고, 그 자세로 움직임이 없는 구간을 졸음으로 판정해 공부 시간에서 뺀다 |

판정 수식, 데이터 모델, API, 계획과 달라진 점, 한계는 docs/SPEC.md에 있다.

## 구성

| 폴더 | 역할 | 기술 |
|---|---|---|
| Edge_System | 웹캠 영상에서 착석, 휴대폰 사용, 졸음, 이탈을 판정하고 서버에 게시 | Python, YOLOv5, OpenCV |
| Service_System | 세션, 구간, 근거 캡처, 설정값을 보관하고 API로 제공 | Django, DRF, PythonAnywhere |
| Client_System | 순공 시간 조회, 구간 확인, 캘리브레이션 | Android (Java) |

    노트북 웹캠 -> Edge (판정) -> Service (보관, 제공) -> Client (조회, 설정)
                     ^                                      |
                     +---------- 설정, 임계값 --------------+

영상 원본은 Edge 밖으로 나가지 않는다. 서버로 가는 것은 판정 결과와 축소 캡처뿐이다.

## 진행 상태

- [x] 구조와 문서
- [x] 외부 원본 코드 가져오기
- [x] 기준 측정
- [x] 기본 요구조건 (목록, 획득 API와 앱 연동)
- [x] F1 (순공 세션: Edge 판정, Service 저장·계산, 앱 화면)
- [x] F2 (휴대폰 사용: 초기 설정으로 기준 산출, 사용 구간과 근거 캡처)
- [x] F3 (졸음: 엎드린 자세 등록, 졸음 구간과 근거 캡처)
- [x] 실제 카메라 확인 (F1, F2, F3 각 1회, 클라우드 단계 연결, docs/TEST_LOG.md)
- [x] 자동 시험 (Service 74개, Edge 46개)
- [x] 시연 (세션 10, docs/TEST_LOG.md "시연", "동작 확인 요약")

## 가져온 원본

외부 코드는 원본 그대로 별도 커밋으로 가져온 뒤 수정한다. 비교 기준은 아래 원본 커밋이다.

| 가져온 커밋 | 위치 | 원본 | 원본 커밋 | 가져올 때 바꾼 것 |
|---|---|---|---|---|
| `bc82848` | Edge_System/yolov5 | [ultralytics/yolov5](https://github.com/ultralytics/yolov5) | `5c36b55` | 없음 (`.git`만 제거) |
| `ef86f71` | Service_System | [elponchis/photoblog-common01](https://github.com/elponchis/photoblog-common01) `PhotoBlogServer/` | `93e6a07` | `SECRET_KEY`, `DEBUG`를 환경변수로 (`settings.py`, `requirements.txt`에 python-dotenv). 원본 README는 `README_original.md` |
| `e5dc4ad` | Edge_System/yolov5 의 `detect.py`, `changedetection.py` | [elponchis/photoblog-common02](https://github.com/elponchis/photoblog-common02) `YOLOv5/` | `a009905` | 서버 주소, 계정, 비밀번호를 환경변수로 (`changedetection.py`) |
| `2eb3bb6` | Client_System | [elponchis/photoblog-common01](https://github.com/elponchis/photoblog-common01) `PhotoViewer/` | `93e6a07` | 없음 |

## 실행

먼저 저장소 루트에서 `.env.example`을 `.env`로 복사해 값을 채운다. Windows PowerShell 기준.

### Service_System

```powershell
cd Service_System
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py createsuperuser   # BLOG_USERNAME / BLOG_PASSWORD와 같게
.\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

### Edge_System

CPU 버전 torch를 쓴다. 가중치 `yolov5s.pt`는 저장소에 없으므로 `Edge_System/yolov5/`에 받아 둔다 (처음 실행 시 자동으로 받아지기도 한다).

```powershell
cd Edge_System
python -m venv venv
.\venv\Scripts\python.exe -m pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
.\venv\Scripts\python.exe -m pip install -r yolov5\requirements.txt python-dotenv
cd yolov5
..\venv\Scripts\python.exe detect.py --weights yolov5s.pt --source 0 --view-img
```

### Client_System

Android Studio로 `Client_System`을 열어 실행하거나, 명령으로 빌드해 설치한다 (minSdk 24).

```powershell
cd Client_System
.\gradlew.bat assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

앱 첫 화면(순공)의 [연결]에서 서버 주소와 아이디, 비밀번호를 넣으면 토큰을 받아 저장한다. 비밀번호는 저장하지 않는다.

### 초기 설정과 시험

```powershell
cd Edge_System\yolov5
..\venv\Scripts\python.exe ..\tools\calibrate.py      # 최초 1회, 카메라 앞에서 5단계 (약 1분 30초)
cd ..\..
Edge_System\venv\Scripts\python.exe -m unittest discover -s Edge_System/tests
cd Service_System
.\venv\Scripts\python.exe manage.py test blog
```

## 환경변수

값은 저장소에 올리지 않는다. `.env.example`을 `.env`로 복사해 채운다.

| 이름 | 사용처 | 설명 |
|---|---|---|
| BLOG_HOST | Edge | 서버 주소 |
| BLOG_USERNAME | Edge | 게시용 계정 |
| BLOG_PASSWORD | Edge | 게시용 계정 비밀번호 |
| DJANGO_SECRET_KEY | Service | Django SECRET_KEY |
| DJANGO_DEBUG | Service | 개발 시 1 |
| SEAT_ROI | Edge (선택) | 좌석 영역 `x1,y1,x2,y2` (0~1). 없으면 초기 설정 값, 그것도 없으면 0.2,0.0,0.8,1.0 |
| SEAT_START_SEC | Edge (선택) | 세션 시작까지 이어 앉는 시간, 기본 5 |
| SEAT_BLIP_SEC | Edge (선택) | 무시하는 짧은 이탈, 기본 5 |
| SEAT_AWAY_SEC | Edge (선택) | 세션 종료까지 비우는 시간, 기본 120 (판정 설정 값) |
| DROWSY_SEC | Edge (선택) | 졸음 확정까지의 시간, 기본 60 (판정 설정 값). 시연에서 줄일 때 쓴다 |
| OBJECT_POSTS | Edge (선택) | 1이면 물체가 나타날 때마다 게시하던 예전 방식도 켠다. 기본 꺼짐 |

## 문서

| 파일 | 내용 |
|---|---|
| docs/SPEC.md | 기능 정의, 데이터 모델, API, 판정 수식, 검증 계획 |
| docs/TEST_LOG.md | 기준 측정, 실제 카메라 확인, 시연 결과 |
| docs/demo/demo_5667_final.mp4 | 데모 영상 (2분 50초): 시연 세션 10 (2.25배속) + 실시간 반영 세션 13 (1배속) |
| docs/TROUBLESHOOTING.md | 문제 해결 기록 |
