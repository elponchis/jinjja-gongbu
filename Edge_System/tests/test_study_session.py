"""F1 세션 상태 기계 시험 (카메라, 서버 없이 시각을 넣어 돌린다)

    Edge_System/venv/Scripts/python.exe -m unittest discover -s Edge_System/tests -v
"""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'yolov5'))
from study_session import SessionTracker, seated_box, parse_roi  # noqa: E402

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
