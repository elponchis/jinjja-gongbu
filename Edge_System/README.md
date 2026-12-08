# Edge_System

노트북 웹캠 입력을 YOLOv5로 검출하고, 착석/휴대폰 사용/졸음/이탈을 판정해 서버에 기록한다.
상태가 바뀌는 순간(착석, 휴대폰 사용, 졸음, 자리 이탈, 공부 끝)에만 그 화면을 게시한다.

## 파일

| 파일 | 내용 | 구분 |
|---|---|---|
| yolov5/ | YOLOv5 원본 | 외부 원본 (별도 커밋 bc82848) |
| yolov5/detect.py | 원본에 `# added` 줄을 넣어 세션, 휴대폰, 졸음 판정을 연결. 물체 게시를 끈 한 줄은 `# changed` (:331) | 원본 수정 |
| yolov5/changedetection.py | 로그인과 재로그인(서버가 꺼져도 종료하지 않음), 물체가 나타날 때 게시(기본 꺼짐, `OBJECT_POSTS=1`) | 공통평가 02에서 가져와 수정 (e5dc4ad) |
| yolov5/study_session.py | 좌석 ROI 착석 판정, 세션 분할, 상태가 바뀌는 순간 캡처 게시, 세션/구간/설정 API 호출 | 신규 (F1, F2, F3) |
| yolov5/phone_usage.py | 휴대폰 사용 후보 판정(모양, 신뢰도, 등록 외형), 사용 구간 상태 기계 | 신규 (F2) |
| yolov5/drowsy.py | 착석 person 박스의 엎드림(등록한 엎드린 높이와 비교)과 정지(중심 이동) 판정, 졸음 구간 상태 기계 | 신규 (F3) |
| tools/calibrate.py | 초기 설정 5단계(앉기, 펜 필기, 휴대폰 사용, 엎드리기, 자리 비우기), 약 1분 30초. 서버가 임계값을 산출한다 | 신규 (F2, F3) |
| tools/phone_probe.py, tools/mixed_test.py | 휴대폰 검출 특성 측정, 10분 혼합 측정 (만들었지만 실행하지 않음) | 측정 도구 |
| tests/ | 카메라와 서버 없이 시각만 넣어 돌리는 판정 시험, 서버 꺼짐 시험 (46개) | 시험 |

## 실행

저장소 루트의 `.env`에 `BLOG_HOST`, `BLOG_USERNAME`, `BLOG_PASSWORD`를 둔다. 카메라 앱은 끈다.

    cd Edge_System/yolov5
    ..\venv\Scripts\python.exe ..\tools\calibrate.py          # 최초 1회, 자리나 카메라가 바뀌면 다시
    ..\venv\Scripts\python.exe detect.py --weights yolov5s.pt --source 0 --view-img
                                                              # 검출 창에서 q로 끝내면 세션을 닫는다

시험

    Edge_System\venv\Scripts\python.exe -m unittest discover -s Edge_System/tests
