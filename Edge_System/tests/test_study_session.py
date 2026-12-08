"""F1 세션 상태 기계 시험 (카메라, 서버 없이 시각을 넣어 돌린다)

    Edge_System/venv/Scripts/python.exe -m unittest discover -s Edge_System/tests -v
"""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'yolov5'))
from study_session import SessionClient, SessionTracker, event_title, pick_seated, seated_box, parse_roi  # noqa: E402

T0 = datetime(2026, 12, 6, 10, 0, 0).astimezone()
FPS = 10


def run(tracker, timeline, start=T0):
    """timeline = [(초, 착석 여부), ...] 를 10fps로 흘려 넣고 (이벤트 목록, 끝 시각)을 돌려준다."""
    events, t = [], start
    for sec, seated in timeline:
        for _ in range(int(sec * FPS)):
            events += tracker.update(seated, t)
            t += timedelta(seconds=1 / FPS)
    return events, t


def offset(t):
    return round((t - T0).total_seconds(), 1)


class TrackerTest(unittest.TestCase):
    def test_t1_continuous_10min(self):
        tr = SessionTracker()
        events, end = run(tr, [(600, True)])
        events += tr.close(end)
        self.assertEqual([e[0] for e in events], ['start', 'end'])
        self.assertEqual(offset(events[0][1]), 0.0)          # 처음 앉은 시각부터
        self.assertAlmostEqual(offset(events[1][1]), 600, delta=0.2)

    def test_needs_5s_to_start(self):
        tr = SessionTracker()
        events, _ = run(tr, [(4, True), (3, False)])
        self.assertEqual(events, [])

    def test_short_dropouts_do_not_reset_start(self):
        # 앉아 있는 동안 검출이 0.5초 빠져도 시작 후보가 유지된다
        tr = SessionTracker()
        events, _ = run(tr, [(3, True), (0.5, False), (3, True)])
        self.assertEqual([e[0] for e in events], ['start'])
        self.assertEqual(offset(events[0][1]), 0.0)

    def test_blip_under_5s_ignored(self):
        tr = SessionTracker()
        events, end = run(tr, [(60, True), (3, False), (60, True)])
        events += tr.close(end)
        self.assertEqual([e[0] for e in events], ['start', 'end'])

    def test_t2_30s_away_same_session(self):
        tr = SessionTracker()
        events, end = run(tr, [(120, True), (30, False), (120, True)])
        events += tr.close(end)
        self.assertEqual([e[0] for e in events], ['start', 'away', 'end'])
        _, s, e = events[1]
        self.assertAlmostEqual((e - s).total_seconds(), 30, delta=0.2)

    def test_t3_3min_away_two_sessions(self):
        tr = SessionTracker()
        events, end = run(tr, [(120, True), (180, False), (120, True)])
        events += tr.close(end)
        self.assertEqual([e[0] for e in events], ['start', 'end', 'start', 'end'])
        self.assertAlmostEqual(offset(events[1][1]), 120, delta=0.2)   # 마지막으로 앉아 있던 시각에 종료
        self.assertAlmostEqual(offset(events[2][1]), 300, delta=0.2)   # 다시 앉은 시각에 시작

    def test_close_while_away_uses_last_seen(self):
        tr = SessionTracker()
        events, end = run(tr, [(60, True), (40, False)])
        events += tr.close(end)
        self.assertAlmostEqual(offset(events[-1][1]), 60, delta=0.2)


class SeatTest(unittest.TestCase):
    def test_center_inside_roi(self):
        roi = (0.2, 0.0, 0.8, 1.0)
        self.assertEqual(seated_box([(200, 100, 440, 480)], roi, 640, 480), (200, 100, 440, 480))  # 중심 x=0.5
        self.assertFalse(seated_box([(0, 100, 200, 480)], roi, 640, 480))      # 중심 x=0.16
        self.assertFalse(seated_box([], roi, 640, 480))

    def test_parse_roi(self):
        self.assertEqual(parse_roi('0.1,0.2,0.9,1'), (0.1, 0.2, 0.9, 1.0))
        self.assertEqual(parse_roi('bad'), (0.2, 0.0, 0.8, 1.0))
        self.assertEqual(parse_roi('0.9,0,0.1,1'), (0.2, 0.0, 0.8, 1.0))    # x1 > x2


if __name__ == '__main__':
    unittest.main()


class KeepConfTest(unittest.TestCase):
    """2026-12-08 F3 실제 확인: 엎드리자 person conf가 0.5 밑으로 떨어져 자리 이탈로 세션이 끝난 문제."""
    roi = (0.2, 0.0, 0.8, 1.0)
    lying = [((200, 300, 440, 480), 0.38)]   # 엎드린 자세: 낮은 박스, conf 0.38

    def test_low_conf_does_not_start_session(self):
        self.assertEqual(pick_seated(self.lying, self.roi, 640, 480, keeping=False), (None, None))

    def test_low_conf_keeps_seat_during_session(self):
        box, conf = pick_seated(self.lying, self.roi, 640, 480, keeping=True)
        self.assertEqual(box, (200, 300, 440, 480))
        self.assertAlmostEqual(conf, 0.38)

    def test_below_keep_conf_is_absent(self):
        self.assertEqual(pick_seated([((200, 300, 440, 480), 0.2)], self.roi, 640, 480, keeping=True), (None, None))

    def test_lying_3min_stays_one_session(self):
        """앉기 30초 -> 엎드림(conf 0.38) 3분 -> 고개 듦 30초: 세션 하나로 이어진다."""
        tracker = SessionTracker()
        events, t = [], T0
        for sec in range(0, 240):
            persons = [((200, 100, 440, 480), 0.9)] if sec < 30 or sec >= 210 else self.lying
            box, _ = pick_seated(persons, self.roi, 640, 480, tracker.open)
            events += tracker.update(box is not None, t + timedelta(seconds=sec))
        kinds = [e[0] for e in events]
        self.assertEqual(kinds, ['start'])


class EventPostTest(unittest.TestCase):
    """공부 상태가 바뀌는 순간(착석, 휴대폰 사용, 졸음, 자리 이탈, 공부 끝)만 제목과 시각을 붙여 게시한다."""

    def test_titles(self):
        t = datetime(2026, 12, 8, 15, 7, 35)
        self.assertEqual(event_title('start', t), '5667 착석 15:07:35')
        self.assertEqual(event_title('away', t, t + timedelta(seconds=30)), '5667 자리 이탈 15:07:35~15:08:05 (30초)')
        self.assertEqual(event_title('drowsy', t, t + timedelta(seconds=131)), '5667 졸음 15:07:35~15:09:46 (131초)')

    def test_each_event_posts_once_with_image(self):
        import numpy as np
        posts, calls = [], []
        c = SessionClient('http://x', 't', 'me')
        c._call = lambda m, p, d, files=None: (calls.append((m, p, d)) or
                                               ({'id': 7} if p != '/api_root/sessions/7/' else
                                                {'seated_sec': 300, 'net_sec': 270}))
        c.post_evidence = lambda image, kind, title, text: posts.append(title) or 9
        img = np.zeros((4, 4, 3), np.uint8)
        t = T0
        c.handle(('start', t), img)
        c.handle(('away', t + timedelta(seconds=60), t + timedelta(seconds=90)), img)
        c.handle(('phone', t + timedelta(seconds=100), t + timedelta(seconds=120), 0.8, img))
        c.handle(('end', t + timedelta(seconds=300)), img)
        self.assertEqual([p.split()[1] for p in posts], ['착석', '자리', '휴대폰', '공부'])
        away_seg = [d for m, p, d in calls if p == '/api_root/segments/' and d['kind'] == 'away'][0]
        self.assertEqual(away_seg['evidence'], 9)
