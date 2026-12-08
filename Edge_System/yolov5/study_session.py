"""F1 순공 세션 (docs/SPEC.md 3. 판정 F1)

detect.py가 프레임마다 person 박스를 넘기면
  1) 착석 판정 : person 박스 중심이 좌석 ROI 안에 있으면 착석
  2) 세션 분할 : SessionTracker 상태 기계로 세션 시작, 짧은 이탈, 세션 종료를 만든다
  3) 서버 게시 : 세션 시작(POST), 이탈 구간(POST segments), 세션 종료(PATCH)
  4) F2 휴대폰 사용 : 세션 중에만 phone_usage.PhoneTracker로 사용 구간을 만들고 근거 캡처와 함께 게시
  5) F3 졸음 : 세션 중에만 drowsy.DrowsyTracker로 착석 person 박스의 엎드림과 정지를 보고 졸음 구간을 게시

규칙 (초기값, 환경변수로 바꿀 수 있다)
  - 착석이 START_SEC(5초) 이어지면 세션 시작. 시작 시각은 처음 앉은 시각
  - 이탈이 BLIP_SEC(5초) 미만이면 무시 (앞 구간에 병합)
  - 이탈이 BLIP_SEC 이상 AWAY_SEC(120초) 미만이면 같은 세션의 away 구간
  - 이탈이 AWAY_SEC 이상이면 세션 종료. 종료 시각은 마지막으로 앉아 있던 시각
"""
import atexit
import os
import time
from datetime import datetime, timedelta

import cv2
import requests

from drowsy import DrowsyTracker, box_metrics
from phone_usage import PhoneTracker, crop_of, hist, is_use_candidate, sim


def env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def parse_roi(text):
    """'x1,y1,x2,y2' (0~1 비율) -> 튜플. 틀리면 기본값."""
    try:
        x1, y1, x2, y2 = (float(v) for v in text.split(','))
        if 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1:
            return x1, y1, x2, y2
    except (ValueError, AttributeError):
        pass
    return 0.2, 0.0, 0.8, 1.0


def seated_box(person_boxes, roi, img_w, img_h):
    """중심이 ROI 안인 person 박스 중 가장 큰 것 (착석한 사람). 없으면 None."""
    x1, y1, x2, y2 = roi
    best = None
    for box in person_boxes:
        bx1, by1, bx2, by2 = box
        cx = (bx1 + bx2) / 2 / img_w
        cy = (by1 + by2) / 2 / img_h
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            if best is None or (bx2 - bx1) * (by2 - by1) > (best[2] - best[0]) * (best[3] - best[1]):
                best = box
    return best


def pick_seated(persons, roi, img_w, img_h, keeping, start_conf=0.5, keep_conf=0.3):
    """persons: [((x1,y1,x2,y2), conf)]. 착석 박스와 그 conf, 없으면 (None, None).
    처음 앉을 때(keeping=False)는 start_conf 이상만 보고, 세션 중(keeping=True)에는 keep_conf까지 낮춘다.
    엎드리면 사람 모양이 덜 분명해져 conf가 0.5 밑으로 떨어지는데, 이때 자리를 비운 것으로 보지 않으려고 둔 이력 기준이다."""
    th = keep_conf if keeping else start_conf
    boxes = [(tuple(b), c) for b, c in persons if c >= th]
    box = seated_box([b for b, _ in boxes], roi, img_w, img_h)
    if box is None:
        return None, None
    return box, max(c for b, c in boxes if b == box)


class SessionTracker:
    """착석 여부의 시간열을 세션 이벤트로 바꾼다. 서버, 카메라와 무관해서 시간을 넣어 시험할 수 있다.

    update()와 close()는 이벤트 목록을 돌려준다.
      ('start', 시작 시각)
      ('away', 이탈 시작, 이탈 끝)
      ('end', 종료 시각)
    """

    def __init__(self, start_sec=5.0, blip_sec=5.0, away_sec=120.0):
        self.start_sec = timedelta(seconds=start_sec)
        self.blip_sec = timedelta(seconds=blip_sec)
        self.away_sec = timedelta(seconds=away_sec)
        self.open = False
        self.started_at = None
        self.cand_start = None     # 세션 시작 전, 앉기 시작한 시각
        self.cand_seen = None      # 세션 시작 전, 마지막으로 앉아 있던 시각
        self.last_seen = None      # 세션 중, 마지막으로 앉아 있던 시각
        self.absent = False        # 세션 중, 지금 자리에 없는가

    def update(self, seated, now):
        events = []
        if not self.open:
            if seated:
                # 1초 넘게 끊기면 처음부터 다시 센다 (검출이 한두 프레임 빠지는 것은 봐준다)
                if self.cand_start is None or now - self.cand_seen > timedelta(seconds=1):
                    self.cand_start = now
                self.cand_seen = now
                if now - self.cand_start >= self.start_sec:
                    self.open = True
                    self.started_at = self.cand_start
                    self.last_seen = now
                    self.absent = False
                    self.cand_start = self.cand_seen = None
                    events.append(('start', self.started_at))
            return events

        if seated:
            if self.absent and now - self.last_seen >= self.blip_sec:
                events.append(('away', self.last_seen, now))
            self.absent = False
            self.last_seen = now
        else:
            self.absent = True
            if now - self.last_seen >= self.away_sec:
                events.append(('end', self.last_seen))
                self.open = False
        return events

    def close(self, now):
        """프로그램 종료. 열린 세션을 닫는다. 자리에 없던 중이면 마지막으로 앉아 있던 시각에 닫는다."""
        if not self.open:
            return []
        self.open = False
        return [('end', self.last_seen if self.absent else now)]


# 공부 상태가 바뀌는 순간의 캡처를 게시한다. 제목: "5667 <사건> <시각>"
EVENT_NAME = {'start': '착석', 'phone': '휴대폰 사용', 'drowsy': '졸음', 'away': '자리 이탈', 'end': '공부 끝'}
EVIDENCE_TITLE = {'phone': EVENT_NAME['phone'], 'drowsy': EVENT_NAME['drowsy']}   # 구간에 근거로 붙이는 종류
METRIC_TEXT = {'phone': '휴대폰 conf 중앙값', 'drowsy': '높이/h0 중앙값'}


def hms(t):
    return t.strftime('%H:%M:%S')


def event_title(kind, start, end=None):
    """게시물 제목. 구간이면 '시작~끝 (N초)'."""
    if end is None:
        return '5667 {} {}'.format(EVENT_NAME[kind], hms(start))
    return '5667 {} {}~{} ({:.0f}초)'.format(EVENT_NAME[kind], hms(start), hms(end), (end - start).total_seconds())


class SessionClient:
    """서버 API 호출. 실패해도 검출은 계속되도록 예외를 삼키고 로그만 남긴다.

    auth: 토큰 문자열, 또는 token 속성과 ensure_login()/logout()이 있는 로그인 객체(ChangeDetection).
    서버에 닿지 않으면 RETRY_SEC 동안은 요청하지 않고 바로 건너뛴다 (검출 루프가 timeout으로 멈추지 않게).
    실패한 요청은 쌓아 두지 않는다 (재전송 없음).
    """

    RETRY_SEC = 10.0

    def __init__(self, host, auth, username=''):
        self.host = host
        self.auth = auth
        self.username = username
        self.session_id = None
        self.config_ver = None
        self.down_until = 0.0   # 이 시각(monotonic)까지는 서버가 꺼진 것으로 보고 건너뛴다

    def token(self):
        if isinstance(self.auth, str):
            return self.auth
        return self.auth.token if self.auth.ensure_login() else ''

    def ready(self):
        """지금 서버에 요청을 보낼 수 있는가 (토큰이 있고, 최근에 연결 실패가 없었다)."""
        return time.monotonic() >= self.down_until and bool(self.token())

    def _call(self, method, path, data, files=None):
        if time.monotonic() < self.down_until:
            print('[StudySession] skip', method, path, '(서버 연결 없음)')
            return None
        token = self.token()
        if not token:
            print('[StudySession] skip', method, path, '(로그인 전)')
            return None
        headers = {'Authorization': 'Token ' + token, 'Accept': 'application/json'}
        try:
            if files:   # 근거 캡처 (multipart)
                res = requests.post(self.host + path, data=data, files=files, headers=headers, timeout=10)
            else:
                res = requests.request(method, self.host + path, json=data, headers=headers, timeout=5)
            if res.status_code == 401 and not isinstance(self.auth, str):
                self.auth.logout()   # 토큰이 거부되면 다시 로그인
            if res.status_code >= 400:
                print('[StudySession]', method, path, res.status_code, res.text[:200])
                return None
            return res.json()
        except requests.RequestException as e:
            self.down_until = time.monotonic() + self.RETRY_SEC
            print('[StudySession]', method, path, '서버에 닿지 않음, {:.0f}초 동안 건너뜀: {}'.format(
                self.RETRY_SEC, type(e).__name__))
            return None

    def get_config(self):
        """F2 판정 설정 (GET /api_root/config/). 서버에 닿지 않으면 None (기본값으로 판정)."""
        return self._call('GET', '/api_root/config/', None)

    def post_evidence(self, image, kind, title, text):
        """상태가 바뀐 순간의 캡처를 Image Blog 게시물로 올리고 번호를 돌려준다."""
        if image is None:
            return None
        ok, buf = cv2.imencode('.jpg', image)
        if not ok:
            return None
        now = datetime.now().astimezone().isoformat()
        data = self._call('POST', '/api_root/Post/', {
            'author_name': self.username, 'title': title, 'text': text,
            'created_date': now, 'published_date': now,
        }, files={'image': (kind + '.jpg', buf.tobytes(), 'image/jpeg')})
        return data.get('id') if data else None

    def close_leftovers(self):
        """지난 실행이 강제 종료되어 열린 채 남은 세션을 닫는다.
        언제 끝났는지 알 수 없으므로 마지막 구간 끝(없으면 시작 시각)으로 닫는다."""
        data = self._call('GET', '/api_root/sessions/?open=1', None)
        if not isinstance(data, list):
            return
        for ses in data:
            detail = self._call('GET', '/api_root/sessions/{}/'.format(ses['id']), None) or {}
            ends = [seg['ended_at'] for seg in detail.get('segments', [])]
            end = max(ends) if ends else ses['started_at']
            if self._call('PATCH', '/api_root/sessions/{}/'.format(ses['id']), {'ended_at': end}):
                print('[StudySession] closed leftover session', ses['id'], 'at', end)

    def handle(self, event, image=None):
        """image: 그 순간의 화면 (start, away, end). phone, drowsy는 event 안에 근거 이미지가 있다."""
        kind = event[0]
        if kind == 'start':
            data = self._call('POST', '/api_root/sessions/', {'started_at': event[1].isoformat(),
                                                               'config_ver': self.config_ver})
            self.session_id = data['id'] if data else None
            post = self.post_evidence(image, kind, event_title('start', event[1]),
                                      '세션 {} 시작 (5초 이어 앉음)'.format(self.session_id))
            print('[StudySession] start', self.session_id, hms(event[1]), 'post={}'.format(post))
        elif kind == 'away' and self.session_id:
            post = self.post_evidence(image, kind, event_title('away', event[1], event[2]),
                                      '세션 {} 자리 비움 (돌아온 순간 캡처)'.format(self.session_id))
            self._call('POST', '/api_root/segments/', {
                'session': self.session_id, 'kind': 'away', 'evidence': post,
                'started_at': event[1].isoformat(), 'ended_at': event[2].isoformat()})
            print('[StudySession] away {:.0f}s post={}'.format((event[2] - event[1]).total_seconds(), post))
        elif kind in EVIDENCE_TITLE and self.session_id:   # phone (F2), drowsy (F3): 근거 캡처와 함께
            _, start, end, metric, image = event
            sec = (end - start).total_seconds()
            evidence = None
            if image is not None:
                evidence = self.post_evidence(image, kind, event_title(kind, start, end),
                                              '세션 {}, {} {}'.format(self.session_id, METRIC_TEXT[kind], metric))
            self._call('POST', '/api_root/segments/', {
                'session': self.session_id, 'kind': kind, 'metric': metric, 'evidence': evidence,
                'started_at': start.isoformat(), 'ended_at': end.isoformat()})
            print('[StudySession] {} {:.0f}s metric={} evidence={}'.format(kind, sec, metric, evidence))
        elif kind == 'end' and self.session_id:
            data = self._call('PATCH', '/api_root/sessions/{}/'.format(self.session_id),
                              {'ended_at': event[1].isoformat()})
            if data:
                net = data['net_sec']
                post = self.post_evidence(image, kind, event_title('end', event[1]),
                                          '세션 {}: 착석 {}초, 순공 {}:{:02d}'.format(
                                              self.session_id, data['seated_sec'], net // 60, net % 60))
                print('[StudySession] end {} seated={}s net={}s post={}'.format(
                    self.session_id, data['seated_sec'], net, post))
            self.session_id = None


class StudySessionRecorder:
    """detect.py에서 쓰는 묶음: 착석 판정 + 세션 상태 기계 + 휴대폰 사용(F2) + 졸음(F3) + 서버 게시 + 화면 표시."""

    PERSON_CONF = 0.5   # 처음 앉을 때 (세션 시작 판정)
    KEEP_CONF = 0.3     # 세션 중 착석 유지 (엎드린 자세는 conf가 낮게 나온다)
    DIAG_SEC = 5        # 진단 로그 간격
    DEFAULT_USE_CONF = 0.735   # 캘리브레이션 전 기본값 (1차 측정 데이터에서 얻은 값)

    def __init__(self, host, auth, username=''):
        self.client = SessionClient(host, auth, username)
        config = self.client.get_config() or {}
        self.config_loaded = bool(config)   # False면 서버가 살아났을 때 다시 받는다
        self.config_retry_at = 0.0
        # 좌석 ROI: 환경변수 > 캘리브레이션 값 > 기본값
        if os.environ.get('SEAT_ROI'):
            self.roi = parse_roi(os.environ['SEAT_ROI'])
        elif config.get('roi'):
            self.roi = parse_roi(','.join(str(v) for v in config['roi']))
        else:
            self.roi = parse_roi('')
        self.tracker = SessionTracker(
            start_sec=env_float('SEAT_START_SEC', 5),
            blip_sec=env_float('SEAT_BLIP_SEC', 5),
            away_sec=env_float('SEAT_AWAY_SEC', config.get('away_sec', 120)))
        # F2 판정 설정 (GET /api_root/config/)
        self.use_conf = float(config.get('use_conf', self.DEFAULT_USE_CONF))
        self.ar_max = float(config.get('ar_max', 1.0))
        self.hist_pen = config.get('hist_pen')
        self.hist_phone = config.get('hist_phone')
        self.client.config_ver = config.get('version')
        self.phone = PhoneTracker()
        # F3 졸음: 기준 높이 h0 (캘리브레이션 1단계, 없으면 세션 첫 30초로 자동), 지속 시간
        self.base_height = config.get('base_height')
        self.lie_height = config.get('lie_height')   # 초기 설정 4단계에서 잰 엎드린 자세 (없으면 0.6 * h0 규칙)
        self.drowsy_sec = env_float('DROWSY_SEC', config.get('drowsy_sec', 180))
        self.drowsy = self.new_drowsy()
        self.client.close_leftovers()
        self.seated = False
        self.phone_cand = False
        self.diag_at = None
        self.last_image = None   # 마지막으로 그린 화면 (프로그램 종료 때 '공부 끝' 캡처)
        print('[StudySession] roi={} start={}s blip={}s away={}s'.format(
            self.roi, self.tracker.start_sec.seconds, self.tracker.blip_sec.seconds,
            self.tracker.away_sec.seconds))
        print('[StudySession] phone: config v{} use_conf={:.3f} ar_max={} appearance={}'.format(
            config.get('version', '-'), self.use_conf, self.ar_max,
            'on' if self.hist_pen and self.hist_phone else 'off'))
        print('[StudySession] drowsy: h0={} lie={} drowsy_sec={:.0f}s'.format(
            self.base_height or 'auto (first 30s)', self.lie_height or '-', self.drowsy_sec))
        atexit.register(self.close)   # Ctrl+C로 끝나도 세션을 닫는다

    def reload_config(self):
        """시작할 때 서버에 닿지 않아 기본값으로 판정하던 중 서버가 살아나면, 판정 설정을 받아 적용한다.
        환경변수로 정한 값은 그대로 둔다. 진행 중인 세션의 졸음 판정 기록은 유지한다."""
        if self.config_loaded or time.monotonic() < self.config_retry_at or not self.client.ready():
            return
        config = self.client.get_config()
        if not config:
            self.config_retry_at = time.monotonic() + self.client.RETRY_SEC
            return
        self.config_loaded = True
        if not os.environ.get('SEAT_ROI') and config.get('roi'):
            self.roi = parse_roi(','.join(str(v) for v in config['roi']))
        if not os.environ.get('SEAT_AWAY_SEC') and config.get('away_sec'):
            self.tracker.away_sec = timedelta(seconds=float(config['away_sec']))
        self.use_conf = float(config.get('use_conf', self.use_conf))
        self.ar_max = float(config.get('ar_max', self.ar_max))
        self.hist_pen = config.get('hist_pen')
        self.hist_phone = config.get('hist_phone')
        self.client.config_ver = config.get('version')
        self.base_height = config.get('base_height')
        self.lie_height = config.get('lie_height')
        if not os.environ.get('DROWSY_SEC') and config.get('drowsy_sec'):
            self.drowsy_sec = float(config['drowsy_sec'])
        if not self.tracker.open:
            self.drowsy = self.new_drowsy()
        print('[StudySession] 서버 연결됨, 판정 설정 v{} 적용 (use_conf={:.3f}, h0={}, lie={})'.format(
            config.get('version', '-'), self.use_conf, self.base_height, self.lie_height))
        self.client.close_leftovers()

    def new_drowsy(self):
        return DrowsyTracker(h0=self.base_height, drowsy_sec=self.drowsy_sec, lie_height=self.lie_height)

    @staticmethod
    def now():
        return datetime.now().astimezone()   # 시간대가 붙은 시각 (서버가 그대로 저장)

    def phone_candidate(self, phones, raw):
        """이 프레임에 사용 후보 cell phone이 있는가. 있으면 가장 높은 conf도 돌려준다."""
        best = None
        for box, conf in phones:
            sp = sn = None
            if raw is not None and self.hist_phone and self.hist_pen:
                h = hist(crop_of(raw, *box))
                sp, sn = sim(h, self.hist_phone), sim(h, self.hist_pen)
            if is_use_candidate(box, conf, self.use_conf, self.ar_max, sp, sn):
                best = conf if best is None else max(best, conf)
        return best is not None, best

    def add(self, persons, image, phones=(), raw=None):
        """persons: [((x1,y1,x2,y2), conf)] person 박스 (conf >= KEEP_CONF),
        phones: [((x1,y1,x2,y2), conf)] cell phone 박스, raw: 박스를 그리기 전 프레임 (등록 외형 비교용)."""
        h, w = image.shape[:2]
        now = self.now()
        self.reload_config()
        box, pconf = pick_seated(persons, self.roi, w, h, self.tracker.open,
                                 self.PERSON_CONF, self.KEEP_CONF)
        # 엎드림+정지 중에 사람이 안 보이면(얼굴이 가려져 conf 하락) 자리를 비운 것이 아니라 계속 엎드린 것으로 본다
        self.seated = box is not None or (self.tracker.open and self.drowsy.holding)
        events = self.tracker.update(self.seated, now)
        self.phone_cand, conf = self.phone_candidate(phones, raw)
        self.draw(image)
        self.last_image = image.copy()
        for event in events:   # 착석, 자리 이탈(돌아온 순간), 공부 끝: 그 순간 화면을 함께 게시
            if event[0] == 'end':
                self.close_segments(event[1])
            self.client.handle(event, self.last_image)
        if self.tracker.open:   # 휴대폰 사용은 세션 중에만 판정한다
            for seg in self.phone.update(self.phone_cand, now, conf, image):
                self.client.handle(('phone',) + seg)
            for seg in self.drowsy.update(box_metrics(box, w, h) if box else None, now, image):
                self.client.handle(('drowsy',) + seg)
            self.diag(now, box, pconf, h)
        return image

    def diag(self, now, box, pconf, img_h):
        """세션 중 DIAG_SEC마다 착석 박스 conf, 높이/h0, 움직임을 한 줄 남긴다 (실제 카메라 문제 분석용)."""
        if self.diag_at is not None and (now - self.diag_at).total_seconds() < self.DIAG_SEC:
            return
        self.diag_at = now
        d = self.drowsy
        if box is None:
            print('[StudySession] diag {} seated={} (no person >= {}) drowsy={}'.format(
                now.strftime('%H:%M:%S'), 'hold' if self.seated else '-', self.KEEP_CONF,
                'active' if d.active else ('cond {:.0f}s'.format((now - d.cond_start).total_seconds())
                                           if d.cond_start else '-')))
            return
        ratio = (box[3] - box[1]) / img_h / d.h0 if d.h0 else None
        print('[StudySession] diag {} conf={:.2f} h/h0={} move={:.3f} drowsy={}'.format(
            now.strftime('%H:%M:%S'), pconf, '{:.2f}'.format(ratio) if ratio else '-', d.motion(),
            'active' if d.active else ('cond {:.0f}s'.format((now - d.cond_start).total_seconds())
                                       if d.cond_start else '-')))

    def close_segments(self, end):
        """세션이 끝날 때 진행 중인 휴대폰, 졸음 구간을 세션 끝 시각에 닫는다."""
        for kind, tracker in (('phone', self.phone), ('drowsy', self.drowsy)):
            for seg in tracker.close(end):
                self.client.handle((kind, seg[0], min(seg[1], end), seg[2], seg[3]))
        self.drowsy = self.new_drowsy()   # 다음 세션은 정지 판정 기록, 자동 h0를 새로 시작

    def close(self):
        end = self.tracker.close(self.now())
        if end:
            self.close_segments(end[0][1])
        for event in end:
            self.client.handle(event, self.last_image)

    def draw(self, image):
        h, w = image.shape[:2]
        x1, y1, x2, y2 = self.roi
        color = (0, 200, 0) if self.seated else (0, 0, 255)
        cv2.rectangle(image, (int(x1 * w), int(y1 * h)), (int(x2 * w) - 1, int(y2 * h) - 1), color, 2)
        t = self.tracker
        if t.open:
            sec = int((self.now() - t.started_at).total_seconds())
            text = 'SESSION {:02d}:{:02d}:{:02d}'.format(sec // 3600, sec // 60 % 60, sec % 60)
            if t.absent:
                text += '  away {:.0f}s'.format((self.now() - t.last_seen).total_seconds())
        else:
            text = 'NO SESSION'
        cv2.putText(image, '5667 ' + text, (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        # F2: 휴대폰 사용 상태 (use_ratio, 사용 중이면 빨간색)
        p = self.phone
        if t.open:
            state = 'PHONE USE' if p.active else ('phone?' if p.on is not None else 'phone -')
            pcolor = (0, 0, 255) if p.active else ((0, 200, 255) if self.phone_cand else (200, 200, 200))
            cv2.putText(image, '{} ratio {:.2f} (conf>={:.2f})'.format(state, p.ratio(), self.use_conf),
                        (8, h - 36), cv2.FONT_HERSHEY_SIMPLEX, 0.6, pcolor, 2)
            # F3: 졸음 상태 (높이/h0, 움직임, 조건 지속 시간)
            d = self.drowsy
            if d.h0 is None:
                text, dcolor = 'drowsy - learning h0', (200, 200, 200)
            else:
                hr = d.last_ratio or 0.0
                if d.active:
                    text, dcolor = 'DROWSY', (0, 0, 255)
                elif d.cond_start is not None:
                    text, dcolor = 'drowsy? {:.0f}s'.format((self.now() - d.cond_start).total_seconds()), (0, 200, 255)
                else:
                    text, dcolor = 'drowsy -', (200, 200, 200)
                text += ' h/h0 {:.2f} move {:.3f}'.format(hr, d.motion())
            cv2.putText(image, text, (8, h - 62), cv2.FONT_HERSHEY_SIMPLEX, 0.6, dcolor, 2)
