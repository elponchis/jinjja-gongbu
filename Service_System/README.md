# Service_System

세션, 구간, 근거 캡처, 판정 설정을 보관하고 REST API로 제공한다. PythonAnywhere(https://elponchis.pythonanywhere.com)에서 구동.

## 구성

새 앱을 만들지 않고 공통평가 01에서 가져온 `blog` 앱 안에 추가했다.

| 위치 | 내용 | 구분 |
|---|---|---|
| mysite/, blog/ 의 Post, 게시 API(`/api_root/Post/`), 웹 목록 | Image Blog, 토큰 로그인, 게시 API | 공통평가 01에서 가져옴 (별도 커밋 ef86f71) |
| mysite/settings.py | SECRET_KEY, DEBUG 환경변수, CSRF_TRUSTED_ORIGINS(PythonAnywhere HTTPS) | 수정 |
| blog/models.py | StudySession, Segment, DetectorConfig, `compute_use_conf`(임계값 산출) | 신규 (F1, F2, F3) |
| blog/views.py | 이미지 목록/획득(2-4), 세션, 구간, 설정, 캘리브레이션 API | 신규 |
| blog/serializers.py | 위 API의 입력 검사와 출력 | 신규 |
| blog/tests.py | API, 재계산, 임계값 산출 시험 (74개) | 신규 |

## 실행

저장소 루트 README의 "실행 - Service_System"을 따른다. 시험:

    cd Service_System
    .\venv\Scripts\python.exe manage.py test blog
