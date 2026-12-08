import os
import pathlib
import time
from datetime import datetime

import cv2
import requests

# 저장소 루트의 .env를 읽는다 (Edge_System/yolov5/ 기준 두 단계 위).
# python-dotenv가 없으면 셸에 설정된 환경변수만 쓴다.
try:
    from dotenv import load_dotenv
    load_dotenv(pathlib.Path(__file__).resolve().parents[2] / '.env')
except ImportError:
    pass


class ChangeDetection:
    """객체가 새로 나타난 순간에만 서버로 게시물을 전송한다.

    프레임 단위 검출은 깜빡임이 심해서 강의자료 방식(직전 프레임 0 -> 현재 1)으로는
    오검출 하나에도 게시물이 올라간다. 클래스마다 상태를 두고
      - min_conf 이상으로 appear_frames 프레임 연속 보여야 '출현'
      - vanish_frames 프레임 연속 안 보여야 '퇴장'
      - 같은 클래스는 cooldown 초 안에 다시 전송하지 않음
    으로 판정한다.
    """

    HOST = os.environ['BLOG_HOST']
    USERNAME = os.environ['BLOG_USERNAME']
    PASSWORD = os.environ['BLOG_PASSWORD']
    AUTHOR_ID = 1

    MIN_CONF = 0.5
    APPEAR_FRAMES = 3
    VANISH_FRAMES = 15
    COOLDOWN_SEC = 10.0
    REPORT_EVERY = 100
    RETRY_SEC = 10.0   # 서버에 닿지 않을 때 다시 로그인을 시도하는 간격
    TIMEOUT_SEC = 5
    LOGIN_TIMEOUT_SEC = 15   # 클라우드 로그인은 평소 2초 남짓, 첫 요청은 더 걸린다

    def __init__(self, names):
        n = len(names)
        self.result_prev = [0] * n
        self.present = [False] * n
        self.on_streak = [0] * n
        self.off_streak = [0] * n
        self.last_sent = [0.0] * n
        self.title = ''
        self.text = ''
        self.token = ''

        self.frames = 0
        self.raw_events = 0
        self.sent_events = 0

        self.next_login = 0.0   # 이 시각(monotonic) 전에는 다시 로그인하지 않는다

        print('[ChangeDetection] min_conf={} appear={}f vanish={}f cooldown={}s'.format(
            self.MIN_CONF, self.APPEAR_FRAMES, self.VANISH_FRAMES, self.COOLDOWN_SEC))
        # 서버에 닿지 않아도 프로그램은 계속한다 (검출과 화면 표시는 그대로, 게시만 건너뜀)
        self.ensure_login()

    def ensure_login(self):
        """토큰이 있으면 True. 없으면 RETRY_SEC 간격으로 다시 로그인한다 (실패해도 예외를 내지 않는다)."""
        if self.token:
            return True
        now = time.monotonic()
        if now < self.next_login:
            return False
        try:
            res = requests.post(self.HOST + '/api-token-auth/', {
                'username': self.USERNAME,
                'password': self.PASSWORD,
            }, timeout=self.LOGIN_TIMEOUT_SEC)
            res.raise_for_status()
            self.token = res.json()['token']
        except (requests.RequestException, ValueError, KeyError) as e:
            self.next_login = now + self.RETRY_SEC
            print('[ChangeDetection] 서버 로그인 실패, 게시를 건너뛰고 {:.0f}초 뒤 다시 시도: {}'.format(
                self.RETRY_SEC, type(e).__name__))
            return False
        print('[ChangeDetection] login ok, token = <masked>')  # 토큰은 로그에 남기지 않는다
        return True

    def logout(self):
        """서버가 토큰을 거부하거나 닿지 않으면 다음 게시 때 다시 로그인한다."""
        self.token = ''
        self.next_login = time.monotonic() + self.RETRY_SEC

    def add(self, names, detected_current, save_dir, image, confs=None):
        if confs is None:
            confs = [1.0 if d else 0.0 for d in detected_current]
        now = time.monotonic()
        self.frames += 1

        appeared = []
        for i in range(len(names)):
            # 강의자료 방식이었다면 전송됐을 횟수 (비교용)
            if self.result_prev[i] == 0 and detected_current[i] == 1:
                self.raw_events += 1

            if detected_current[i] and confs[i] >= self.MIN_CONF:
                self.on_streak[i] += 1
                self.off_streak[i] = 0
            else:
                self.off_streak[i] += 1
                self.on_streak[i] = 0

            if not self.present[i] and self.on_streak[i] >= self.APPEAR_FRAMES:
                self.present[i] = True
                wait = self.COOLDOWN_SEC - (now - self.last_sent[i])
                if self.last_sent[i] and wait > 0:
                    print('[ChangeDetection] skip {} (cooldown {:.1f}s left)'.format(names[i], wait))
                else:
                    appeared.append(i)
            elif self.present[i] and self.off_streak[i] >= self.VANISH_FRAMES:
                self.present[i] = False
                print('[ChangeDetection] vanish', names[i])

        self.result_prev = list(detected_current)

        if appeared:
            appeared.sort(key=lambda i: confs[i], reverse=True)
            self.title = names[appeared[0]]
            self.text = ', '.join('{} {:.2f}'.format(names[i], confs[i]) for i in appeared)
            for i in appeared:
                self.last_sent[i] = now
            self.sent_events += len(appeared)
            self.send(save_dir, image)

        if self.frames % self.REPORT_EVERY == 0:
            self.report()

    def report(self):
        suppressed = 1 - self.sent_events / self.raw_events if self.raw_events else 0
        print('[ChangeDetection] frames={} raw={} sent={} suppressed={:.1%}'.format(
            self.frames, self.raw_events, self.sent_events, suppressed))

    def send(self, save_dir, image):
        if not self.ensure_login():
            print('[ChangeDetection] skip post (서버 연결 없음):', '5667 ' + self.title)
            return
        now = datetime.now().isoformat()
        today = datetime.now()

        save_path = (pathlib.Path(os.getcwd()) / str(save_dir) / 'detected'
                     / str(today.year) / str(today.month) / str(today.day))
        save_path.mkdir(parents=True, exist_ok=True)

        full_path = save_path / '{0}-{1}-{2}-{3}.jpg'.format(
            today.hour, today.minute, today.second, today.microsecond)

        dst = cv2.resize(image, dsize=(320, 240), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(full_path), dst)

        headers = {
            'Authorization': 'Token ' + self.token,
            'Accept': 'application/json',
        }

        data = {
            'author': self.AUTHOR_ID,
            'title': '5667 ' + self.title,
            'text': self.text,
            'created_date': now,
            'published_date': now,
        }

        try:
            with open(full_path, 'rb') as f:
                files = {'image': f}
                res = requests.post(self.HOST + '/api_root/Post/',
                                    data=data, files=files, headers=headers, timeout=self.TIMEOUT_SEC * 2)
        except requests.RequestException as e:
            self.logout()
            print('[ChangeDetection] skip post (서버에 닿지 않음 {}): {}'.format(type(e).__name__, data['title']))
            return

        print('[ChangeDetection]', res.status_code, data['title'], '|', self.text)
        if res.status_code == 401:
            self.logout()
        if res.status_code >= 400:
            print(res.text[:200])
