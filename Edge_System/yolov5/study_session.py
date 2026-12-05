"""F1 순공 세션 (docs/SPEC.md 3. 판정 F1)

detect.py가 프레임마다 person 박스를 넘기면
  1) 착석 판정 : person 박스 중심이 좌석 ROI 안에 있으면 착석
  2) 세션 분할 : SessionTracker 상태 기계로 세션 시작, 짧은 이탈, 세션 종료를 만든다
  3) 서버 게시 : 세션 시작(POST), 이탈 구간(POST segments), 세션 종료(PATCH)

규칙 (초기값, 환경변수로 바꿀 수 있다)
  - 착석이 START_SEC(5초) 이어지면 세션 시작. 시작 시각은 처음 앉은 시각
  - 이탈이 BLIP_SEC(5초) 미만이면 무시 (앞 구간에 병합)
  - 이탈이 BLIP_SEC 이상 AWAY_SEC(120초) 미만이면 같은 세션의 away 구간
  - 이탈이 AWAY_SEC 이상이면 세션 종료. 종료 시각은 마지막으로 앉아 있던 시각
"""
import atexit
import os
from datetime import datetime, timedelta

import cv2
import requests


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


def is_seated(person_boxes, roi, img_w, img_h):
    """person 박스 중 하나라도 중심이 ROI 안이면 착석."""
    x1, y1, x2, y2 = roi
    for bx1, by1, bx2, by2 in person_boxes:
        cx = (bx1 + bx2) / 2 / img_w
        cy = (by1 + by2) / 2 / img_h
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            return True
    return False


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


class SessionClient:
    """서버 API 호출. 실패해도 검출은 계속되도록 예외를 삼키고 로그만 남긴다."""

    def __init__(self, host, token):
        self.host = host
        self.headers = {'Authorization': 'Token ' + token, 'Accept': 'application/json'}
        self.session_id = None

    def _call(self, method, path, data):
        try:
            res = requests.request(method, self.host + path, json=data, headers=self.headers, timeout=5)
            if res.status_code >= 400:
                print('[StudySession]', method, path, res.status_code, res.text[:200])
                return None
            return res.json()
        except requests.RequestException as e:
            print('[StudySession]', method, path, 'failed:', e)
            return None

    def close_leftovers(self):
        """지난 실행이 강제 종료되어 열린 채 남은 세션을 닫는다.
        언제 끝났는지 알 수 없으므로 마지막 구간 끝(없으면 시작 시각)으로 닫는다."""
        try:
            res = requests.get(self.host + '/api_root/sessions/?open=1', headers=self.headers, timeout=5)
            res.raise_for_status()
        except requests.RequestException as e:
            print('[StudySession] leftover check failed:', e)
            return
        for ses in res.json():
            detail = self._call('GET', '/api_root/sessions/{}/'.format(ses['id']), None) or {}
            ends = [seg['ended_at'] for seg in detail.get('segments', [])]
            end = max(ends) if ends else ses['started_at']
            if self._call('PATCH', '/api_root/sessions/{}/'.format(ses['id']), {'ended_at': end}):
                print('[StudySession] closed leftover session', ses['id'], 'at', end)

    def handle(self, event):
        kind = event[0]
        if kind == 'start':
            data = self._call('POST', '/api_root/sessions/', {'started_at': event[1].isoformat()})
            self.session_id = data['id'] if data else None
            print('[StudySession] start', self.session_id, event[1].strftime('%H:%M:%S'))
        elif kind == 'away' and self.session_id:
            self._call('POST', '/api_root/segments/', {
                'session': self.session_id, 'kind': 'away',
                'started_at': event[1].isoformat(), 'ended_at': event[2].isoformat()})
            print('[StudySession] away {:.0f}s'.format((event[2] - event[1]).total_seconds()))
        elif kind == 'end' and self.session_id:
            data = self._call('PATCH', '/api_root/sessions/{}/'.format(self.session_id),
                              {'ended_at': event[1].isoformat()})
            if data:
                print('[StudySession] end {} seated={}s net={}s'.format(
                    self.session_id, data['seated_sec'], data['net_sec']))
            self.session_id = None


class StudySessionRecorder:
    """detect.py에서 쓰는 묶음: 착석 판정 + 상태 기계 + 서버 게시 + 화면 표시."""

    PERSON_CONF = 0.5

    def __init__(self, host, token):
        self.roi = parse_roi(os.environ.get('SEAT_ROI', ''))
        self.tracker = SessionTracker(
            start_sec=env_float('SEAT_START_SEC', 5),
            blip_sec=env_float('SEAT_BLIP_SEC', 5),
            away_sec=env_float('SEAT_AWAY_SEC', 120))
        self.client = SessionClient(host, token)
        self.client.close_leftovers()
        self.seated = False
        print('[StudySession] roi={} start={}s blip={}s away={}s'.format(
            self.roi, self.tracker.start_sec.seconds, self.tracker.blip_sec.seconds,
            self.tracker.away_sec.seconds))
        atexit.register(self.close)   # Ctrl+C로 끝나도 세션을 닫는다

    @staticmethod
    def now():
        return datetime.now().astimezone()   # 시간대가 붙은 시각 (서버가 그대로 저장)

    def add(self, person_boxes, image):
        h, w = image.shape[:2]
        self.seated = is_seated(person_boxes, self.roi, w, h)
        for event in self.tracker.update(self.seated, self.now()):
            self.client.handle(event)
        self.draw(image)
        return image

    def close(self):
        for event in self.tracker.close(self.now()):
            self.client.handle(event)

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
