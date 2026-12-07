# Edge_System

노트북 웹캠 입력을 YOLOv5로 검출하고, 착석/휴대폰 사용/졸음/이탈을 판정해 서버에 게시한다.

## 파일

| 파일 | 내용 | 구분 |
|---|---|---|
| yolov5/ | YOLOv5 원본 | 외부 원본 (별도 커밋) |
| yolov5/detect.py | 원본에 `# added` 표시한 줄만 추가 (게시, 세션, 휴대폰 판정 연결) | 원본 수정 |
| yolov5/changedetection.py | 상태 변화 시점 게시 | 공통평가 02에서 가져옴 |
| yolov5/study_session.py | 좌석 ROI 착석 판정, 세션 분할, 세션/구간/설정 API 호출 | 신규 (F1, F2, F3) |
| yolov5/phone_usage.py | 휴대폰 사용 후보 판정(모양, 신뢰도, 등록 외형), 사용 구간 상태 기계 | 신규 (F2) |
| yolov5/drowsy.py | 착석 person 박스의 엎드림(높이)과 정지(중심 이동) 판정, 졸음 구간 상태 기계 | 신규 (F3) |
| tools/calibrate.py | 초기 설정: 내 펜과 휴대폰 등록 (40초), 서버가 임계값 산출. 기준 자세 높이 h0도 여기서 잰다 | 신규 (F2) |
| tools/phone_probe.py, tools/mixed_test.py | 휴대폰 검출 특성 측정, 10분 혼합 측정 (T11) | 측정 도구 |
| tests/ | 카메라와 서버 없이 시각만 넣어 돌리는 판정 시험 | 시험 |

## 실행

저장소 루트의 `.env`에 `BLOG_HOST`, `BLOG_USERNAME`, `BLOG_PASSWORD`를 둔다. 카메라 앱은 끈다.

    cd Edge_System/yolov5
    ..\venv\Scripts\python.exe ..\tools\calibrate.py          # 최초 1회: 내 펜과 휴대폰 등록
    ..\venv\Scripts\python.exe detect.py --weights yolov5s.pt --source 0 --view-img
                                                              # 검출 창에서 q로 끝내면 세션을 닫는다

시험

    Edge_System\venv\Scripts\python.exe -m unittest discover -s Edge_System/tests
