# 문제 해결 기록

오류가 나면 고치기 전에 화면을 먼저 캡처해 docs/captures/ 에 넣는다.

## 양식

### (날짜) 제목

- 증상 : 오류 메시지나 잘못된 동작 (캡처 파일명)
- 원인 : 무엇이었고 어떻게 찾았는가
- 해결 : 바꾼 파일과 줄, 바꾼 내용
- 확인 : 고친 뒤 정상 동작 (캡처 파일명)

## 기록

### (2026-12-05) Edge 로그에 API 토큰이 평문으로 찍힘

- 증상 : `detect.py`를 실행하면 콘솔과 로그 파일(`docs/logs/`)에 `[ChangeDetection] token = <토큰 전체>`가 출력되었다. 로그를 증빙으로 올리면 토큰이 공개된다. (고치기 전 화면 캡처 없음. 토큰이 보이는 화면이라 남기지 않았다)
- 원인 : 공통평가 02 원본 `changedetection.py`가 인증 직후 디버그용으로 토큰을 그대로 `print` 했다. 로그를 증빙용으로 정리하다가 발견했다.
- 해결 : `Edge_System/yolov5/changedetection.py` 61행을 `print('[ChangeDetection] token = <masked>')`로 바꿨다. (커밋 9d79f42)
- 확인 : 이후 로그(`docs/logs/f1_live_20261207_012414.log`)에는 `token = <masked>`만 남는다.

### (2026-12-06) 자정 직후에 날짜 필터 테스트가 실패함

- 증상 : 0시 10분쯤 `manage.py test blog`를 돌리자 `ImageApiTest.test_filter_by_date`가 실패했다. `?date=오늘` 결과에 기대한 글 `5667 오늘`이 없었다. 낮에는 통과하던 테스트다.
- 원인 : 테스트가 "오늘 12시 00분"으로 글을 만들었다. 이미지 API는 `published_date <= 지금`인 글만 보여 준다. 0시대에는 오늘 정오가 아직 미래라서 미공개 글로 빠졌다. 즉 코드가 아니라 테스트가 실행 시각에 의존했다.
- 해결 : `Service_System/blog/tests.py` 459행(당시 458행)을 `timezone.localtime() - timedelta(seconds=1)`로 바꿨다. (커밋 6755029)
- 확인 : 고친 직후(0시대) 전체 59개 통과. 이후 낮 실행에서도 통과.

### (2026-12-07) 앱 시간 막대가 전부 초록으로만 그려짐

- 증상 : 세션 카드의 시간 막대에 휴대폰, 졸음, 자리 이탈 구간이 하나도 표시되지 않고 전체가 순공(초록)으로 나왔다.
- 원인 : 세션 목록 API에 새로 넣은 `timeline` 필드가 구간 시각을 UTC(`...Z`)로 보냈다. 세션 시각은 한국 시간(`+09:00`)이라, 앱이 둘을 같은 기준으로 비교하자 구간이 9시간 밖으로 밀려 막대 범위를 벗어났다. API 응답을 직접 받아 두 시각 형식을 비교해서 찾았다.
- 해결 : `Service_System/blog/serializers.py`의 `get_timeline`이 세션 시각과 같은 `serializers.DateTimeField().to_representation`으로 시각을 내보내게 했다. 테스트 `test_list_includes_timeline`에 한국 시간 문자열(`2026-12-05T10:01:00`)인지 확인하는 줄을 넣었다. (커밋 c9160bb, 커밋 전에 고쳐 별도 오류 커밋은 없다)
- 확인 : 앱에서 휴대폰(빨강), 졸음(파랑), 자리 이탈(회색) 구간이 제 위치에 그려졌다. Service 테스트 73개 통과.

### (2026-12-08) 클라우드 admin 로그인이 CSRF 403으로 막힘

- 증상 : PythonAnywhere에 배포한 뒤 휴대폰 Chrome에서 `https://elponchis.pythonanywhere.com/admin/`에 로그인하자 `Forbidden (403) CSRF verification failed. Request aborted.`가 나왔다. (docs/captures/cloud_csrf_403_124100.png)
- 원인 : PythonAnywhere는 HTTPS를 앞단 프록시에서 끝내고 Django에는 HTTP로 넘긴다. 로그인 폼이 보낸 Origin(`https://...`)과 Django가 보는 주소(`http://...`)가 달라 Django 4 이후의 Origin 검사에 걸렸다. 로컬(HTTP)에서는 둘이 같아 드러나지 않았다.
- 해결 : `Service_System/mysite/settings.py`에 `CSRF_TRUSTED_ORIGINS = ['https://*.pythonanywhere.com']`를 추가했다. (커밋 f0edf5d) 클라우드에서 `git pull` 후 웹앱 Reload.
- 확인 : 로그인 POST가 403 없이 처리되었고, 휴대폰에서 admin 로그인과 토큰 확인이 되었다. 테스트 73개 통과.

### (2026-12-08) 클라우드 게시물 사진이 404로 안 보임

- 증상 : Edge가 클라우드에 올린 첫 게시물(`/post/1/`)에서 제목과 본문은 보이는데 사진 자리가 깨졌다. 사진 주소 `/media/images/2026/12/08/13-44-46-393114.jpg`를 직접 열자 404였다.
- 원인 : 파일은 서버 `Service_System/media/images/...`에 정상 저장되어 있었다(PythonAnywhere Files 화면에서 확인). DEBUG=0이라 Django는 미디어를 서비스하지 않고, 웹앱 설정의 정적 파일 매핑(`/media/` → `.../Service_System/media`)이 처리해야 한다. 매핑을 넣은 설정이 웹앱에 아직 반영되지 않은 상태였던 것으로 본다(정확한 시점은 확인하지 못함).
- 해결 : 코드 변경 없이 Web 탭에서 웹앱을 Reload했다.
- 확인 : 같은 주소가 `200 image/jpeg`로 열리고, 게시물 페이지와 앱 목록에 사진이 나왔다. (docs/captures/cloud_linkage_edge_service_134933.jpg)

### (2026-12-08) 접근성 검사 제안 27개

- 증상 : Google Accessibility Scanner로 앱 다섯 화면을 검사하자 터치 영역 부족, 글자 명암비 부족, 라벨 없음 등 제안 27개가 나왔다. (docs/a11y/scanner_home_before.png, scanner_calib_before.png)
- 원인 : 글자만 있는 작은 버튼(↻, ←, 연결)과 입력란이 48dp보다 작았고, 회색 `#888888`은 밝은 배경에서 명암비가 약 3.4:1로 기준 4.5:1에 못 미쳤다. 목록 컨테이너에 스크린 리더 설명이 없었다.
- 해결 : 최소 48dp, 회색 `#616161`과 안내 글씨 `#6B6B6B`, 목록 설명 추가 등. 자세한 내용은 docs/a11y/README.md. (커밋 ac263fd)
- 확인 : 다시 검사하자 다섯 화면 모두 "제안사항 없음". (docs/a11y/scanner_home_after.png)

### (2026-12-08) 등록 도구가 서버 전송 직전에 JSON 변환 오류로 멈춤

- 증상 : 실제 카메라로 `tools/calibrate.py` 4단계(당시)를 모두 마친 뒤 `TypeError: Object of type bool is not JSON serializable`로 종료되어 서버에 샘플이 가지 않았다. (docs/logs/calib_fail_20261208_141336/run.log)
- 원인 : YOLO 검출 좌표는 numpy 값이라 `phone_usage.is_wide()`의 비교 결과가 파이썬 bool이 아닌 `numpy.bool_`이었다. 좌석 영역 중앙값도 `numpy.float32`였다. `json.dumps`는 둘 다 변환하지 못한다. 시험은 파이썬 숫자로 만든 가짜 데이터를 써서 드러나지 않았다.
- 해결 : `is_wide()`가 `bool(...)`을 돌려주고, `calibrate.py`의 중앙값을 `float(...)`로 바꿨다. numpy 좌표로 재현하는 시험 `JsonTypeTest`를 추가했다. (커밋 5802956)
- 확인 : 다시 실행해 서버가 version 1을 저장했다 (docs/logs/calib_20261208_142635/response.json). Edge 시험 32개 통과.

### (2026-12-08) F3 엎드린 자세가 졸음으로 판정되지 않음

- 증상 : 실제 카메라 앞에서 엎드려도 졸음 구간이 생기지 않았다. 1차에는 엎드리자 자리 이탈로 처리되어 2분 뒤 세션이 끝났다. (docs/logs/f3_live_20261208_143616.log)
- 원인 : 두 가지였다. (1) 엎드리면 YOLO가 사람을 덜 확신해 person conf가 착석 기준 0.5 밑으로 떨어졌다. (2) 2차 실행에 넣은 진단 로그로 보니, 노트북 웹캠은 얼굴 바로 앞에 있어서 엎드리면 머리와 팔이 화면을 채워 박스가 h0의 0.6배 미만으로 줄지 않고 **1.19배로 커졌다**. 규칙이 "카메라가 멀리 위에 있는 구도"를 가정했고, 시뮬레이션 시험도 그 가정대로 숫자를 넣어 드러나지 않았다. (docs/logs/f3_live_20261208_144722.log, docs/captures/f3_lying_box_grows_144905.jpg)
- 해결 : 세션 중 착석 유지 기준을 0.3으로 낮추고 5초 진단 로그를 넣었다 (a83092b). 초기 설정에 "책상에 엎드려 가만히 있기" 단계를 추가해 엎드린 박스 높이를 재고, h0와 엎드린 높이 중 가까운 쪽으로 엎드림을 판정한다. 엎드림+정지 중 사람이 안 보이면 계속 엎드린 것으로 본다 (e73e725 Service, 2cf5d23 Edge, 7e98b10 Client).
- 확인 : 다시 등록(v2, 엎드린 높이 h0의 1.22배)하고 실행하자 졸음 131초가 엎드린 시각부터 차감되었다. (docs/logs/f3_live_20261208_150720.log, docs/captures/f3_evidence_post88_150912.jpg) Service 74개, Edge 40개 시험 통과 (당시 기준, 지금은 Edge 46개).
