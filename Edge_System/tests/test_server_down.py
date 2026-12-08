"""서버가 꺼져 있을 때 Edge가 종료되지 않고 버티는지 시험 (네트워크 없이 requests를 바꿔 끼운다)

- 시작할 때 서버가 꺼져 있어도 ChangeDetection, StudySessionRecorder가 만들어지고 검출(add)이 계속된다
- 꺼져 있는 동안 게시는 건너뛰고, RETRY_SEC 간격으로만 다시 시도한다 (매 프레임 timeout으로 멈추지 않는다)
- 서버가 살아나면 다시 로그인하고 판정 설정을 받아 게시를 재개한다
- 실행 도중 서버가 꺼져도 같은 방식으로 버틴다
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import requests

os.environ.setdefault('BLOG_HOST', 'http://test.invalid')
os.environ.setdefault('BLOG_USERNAME', 'u')
os.environ.setdefault('BLOG_PASSWORD', 'p')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'yolov5'))
import changedetection  # noqa: E402
import study_session  # noqa: E402

NAMES = ['person', 'cell phone']


class FakeServer:
    """requests.post / requests.request 대신 쓰는 가짜 서버. up=False면 ConnectionError."""

    def __init__(self):
        self.up = False
        self.calls = []
        self.next_id = 1

    def _resp(self, code, body):
        r = mock.Mock()
        r.status_code = code
        r.ok = code < 400
        r.json.return_value = body
        r.text = str(body)
        r.raise_for_status = mock.Mock() if code < 400 else mock.Mock(side_effect=requests.HTTPError(code))
        return r

    def handle(self, method, url, **kw):
        self.calls.append((method, url))
        if not self.up:
            raise requests.ConnectionError('server down')
        path = url.split('test.invalid', 1)[-1]
        if path == '/api-token-auth/':
            return self._resp(200, {'token': 'x' * 40})
        if path == '/api_root/config/':
            return self._resp(200, {'version': 2, 'use_conf': 0.51, 'base_height': 0.7, 'lie_height': 0.87})
        if path.startswith('/api_root/sessions/?open=1'):
            return self._resp(200, [])
        self.next_id += 1
        if path == '/api_root/sessions/':
            return self._resp(201, {'id': self.next_id})
        return self._resp(201, {'id': self.next_id, 'seated_sec': 10, 'net_sec': 10})

    def post(self, url, *a, **kw):
        return self.handle('POST', url, **kw)

    def request(self, method, url, **kw):
        return self.handle(method, url, **kw)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class ServerDownTest(unittest.TestCase):

    def setUp(self):
        self.server = FakeServer()
        self.clock = Clock()
        self.wall = study_session.datetime(2026, 12, 8, 16, 0, 0).astimezone()
        patches = [
            mock.patch.object(requests, 'post', self.server.post),
            mock.patch.object(requests, 'request', self.server.request),
            mock.patch.object(changedetection.time, 'monotonic', self.clock),
            mock.patch.object(study_session.time, 'monotonic', self.clock),
            mock.patch.object(study_session.atexit, 'register', lambda f: None),
            mock.patch('builtins.print'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def make(self):
        cd = changedetection.ChangeDetection(NAMES)
        rec = study_session.StudySessionRecorder(cd.HOST, cd, cd.USERNAME)
        return cd, rec

    def frames(self, rec, n, seated=True):
        """10fps로 n프레임을 넣는다 (recorder의 시계도 0.1초씩 간다)."""
        img = np.zeros((480, 640, 3), np.uint8)
        person = [((200, 50, 440, 470), 0.9)] if seated else []
        for _ in range(n):
            self.wall += study_session.timedelta(seconds=0.1)
            with mock.patch.object(rec, 'now', lambda: self.wall):
                rec.add(person, img, [], img)

    def test_start_with_server_down_keeps_running(self):
        cd, rec = self.make()   # 예전에는 여기서 ConnectionError로 종료됐다
        self.assertEqual(cd.token, '')
        self.assertFalse(rec.config_loaded)
        self.assertEqual(rec.use_conf, rec.DEFAULT_USE_CONF)   # 기본값으로 판정
        n_calls = len(self.server.calls)
        self.frames(rec, 30)   # 검출은 계속되고, 재시도 간격 전에는 서버에 요청하지 않는다
        self.assertEqual(len(self.server.calls), n_calls)

    def test_object_post_skipped_then_resumes(self):
        cd, _ = self.make()
        img = np.zeros((480, 640, 3), np.uint8)
        with mock.patch.object(changedetection.cv2, 'imwrite'), \
                mock.patch.object(changedetection.pathlib.Path, 'mkdir'), \
                mock.patch('builtins.open', mock.mock_open(read_data=b'jpg')):
            cd.title = 'person'
            cd.send('runs', img)   # 꺼져 있으면 건너뛴다 (예외 없음)
            posts = [c for c in self.server.calls if c[1].endswith('/api_root/Post/')]
            self.assertEqual(posts, [])
            self.server.up = True
            self.clock.t += cd.RETRY_SEC
            cd.send('runs', img)   # 다시 로그인하고 게시한다
            self.assertTrue(cd.token)
            posts = [c for c in self.server.calls if c[1].endswith('/api_root/Post/')]
            self.assertEqual(len(posts), 1)

    def test_server_comes_back_config_and_posts_resume(self):
        cd, rec = self.make()
        self.frames(rec, 70)   # 세션 시작(5초)이 서버 없이 지나간다
        self.assertTrue(rec.tracker.open)
        self.assertIsNone(rec.client.session_id)   # 꺼진 동안의 세션은 기록되지 않는다 (재전송 없음)
        self.server.up = True
        self.clock.t += study_session.SessionClient.RETRY_SEC
        self.frames(rec, 1)
        self.assertTrue(rec.config_loaded)   # 살아나면 판정 설정을 받아 적용
        self.assertEqual(rec.use_conf, 0.51)
        self.assertEqual(rec.lie_height, 0.87)

    def test_server_goes_down_mid_run(self):
        self.server.up = True
        cd, rec = self.make()
        self.assertTrue(rec.config_loaded)
        self.frames(rec, 70)
        self.assertIsNotNone(rec.client.session_id)   # 세션이 서버에 기록됨
        self.server.up = False
        before = len(self.server.calls)
        ev = ('away', study_session.datetime.now().astimezone(), study_session.datetime.now().astimezone())
        rec.client.handle(ev, None)   # 첫 실패로 down_until 설정
        failed = len(self.server.calls) - before
        self.assertGreaterEqual(failed, 1)
        rec.client.handle(ev, None)   # 재시도 간격 안에서는 요청하지 않고 건너뛴다
        self.assertEqual(len(self.server.calls) - before, failed)
        self.frames(rec, 20)   # 검출은 계속된다
        self.server.up = True
        self.clock.t += study_session.SessionClient.RETRY_SEC
        self.assertIsNotNone(rec.client._call('GET', '/api_root/config/', None))   # 다시 요청이 나간다


if __name__ == '__main__':
    unittest.main()
