# Client_System

순공 시간 조회, 구간 확인, 판정 설정 확인을 하는 Android 네이티브 앱 (Java). 앱 이름 "진짜공부".

## 화면

| 화면 | 파일 | 내용 | 구분 |
|---|---|---|---|
| 순공 (첫 화면) | SessionActivity.java, TimelineBar.java | 하루 순공, 세션 목록, 세션 상세(시간 막대, 구간별 근거 캡처) | 신규 (F1, F2, F3) |
| 게시물 | MainActivity.java, ImageAdapter.java, PostItem.java | 이미지 목록 API(2-4)로 목록, 검색, 날짜, 상세 | 공통평가 01에서 가져와 수정 (2eb3bb6) |
| 연결 | SettingsDialog.java, Api.java | 서버 주소와 아이디, 비밀번호로 토큰 받기 (비밀번호는 저장하지 않음) | 신규 (원본은 토큰 직접 입력, 69e16a4에서 바꿈) |
| 판정 설정 | CalibrationActivity.java | 초기 설정 5단계 안내, 휴대폰 기준, 엎드린 자세 등록 여부, 색 띠 | 신규 (F2, F3) |

## 실행

저장소 루트 README의 "실행 - Client_System"을 따른다.
