"""F3 졸음 판정 시험 (카메라, 서버 없이 시각과 박스 값만 넣어 돌린다)

    Edge_System/venv/Scripts/python.exe -m unittest discover -s Edge_System/tests
"""
import math
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'yolov5'))
from drowsy import DrowsyTracker, box_metrics  # noqa: E402

T0 = datetime(2026, 12, 7, 10, 0, 0)
FPS = 5
H0 = 0.8          # 기준 자세 박스 높이 (화면 비율)
DIAG = 0.9


def frame(height, sway=0.0, t=0.0):
    """높이 비율과 좌우 흔들림(화면 비율)으로 box_metrics 형태를 만든다. 흔들림은 1.5초 주기."""
    return height, 0.5 + sway * math.sin(t * 2 * math.pi / 1.5), 0.5, DIAG


def run(pattern, tracker=None, drowsy_sec=180):
    """pattern: [(초, 높이 또는 None(자리에 없음), 흔들림)] -> 구간 [(시작초, 끝초, metric)]"""
    tr = tracker or DrowsyTracker(h0=H0, drowsy_sec=drowsy_sec)
    out, t = [], 0.0
    for sec, height, sway in pattern:
        for _ in range(int(sec * FPS)):
            out += tr.update(None if height is None else frame(height, sway, t), T0 + timedelta(seconds=t))
            t += 1.0 / FPS
    out += tr.close(T0 + timedelta(seconds=t))
    return [((s - T0).total_seconds(), (e - T0).total_seconds(), m) for s, e, m, _ in out]


SIT = (H0, 0.03)            # 바로 앉아 공부: 높이 그대로, 손과 머리가 움직인다
WRITE = (0.7 * H0, 0.03)    # 고개 숙여 필기: 높이 0.7배, 움직임 있음
SLEEP = (0.45 * H0, 0.002)  # 엎드림: 높이 0.45배, 거의 정지


class BoxMetricsTest(unittest.TestCase):
    def test_ratio_of_screen(self):
        h, cx, cy, d = box_metrics((160, 120, 480, 480), 640, 480)
        self.assertAlmostEqual(h, 0.75)
        self.assertAlmostEqual(cx, 0.5)
        self.assertAlmostEqual(cy, 0.625)
        self.assertAlmostEqual(d, math.hypot(0.5, 0.75))


class DrowsyTrackerTest(unittest.TestCase):
    def test_t8_five_minutes_asleep(self):
        # T8: 1분 공부 -> 5분 엎드림 -> 1분 공부. 엎드린 시간이 졸음 구간 (시작은 엎드린 시각)
        segs = run([(60, *SIT), (300, *SLEEP), (60, *SIT)])
        self.assertEqual(len(segs), 1)
        s, e, m = segs[0]
        self.assertAlmostEqual(s, 60, delta=1.5)
        self.assertAlmostEqual(e, 360, delta=0.5)
        self.assertAlmostEqual(m, 0.45, delta=0.01)

    def test_t9_head_down_writing(self):
        # T9: 고개를 숙여 5분 필기 -> 졸음 아님 (높이 감소가 작고 움직임이 있다)
        self.assertEqual(run([(60, *SIT), (300, *WRITE), (60, *SIT)]), [])

    def test_low_but_moving_is_not_drowsy(self):
        # 엎드렸어도 계속 움직이면 (책을 보며 뒤척임) 정지 조건이 맞지 않는다
        self.assertEqual(run([(30, *SIT), (300, 0.45 * H0, 0.03), (30, *SIT)]), [])

    def test_shorter_than_drowsy_sec(self):
        # 2분 엎드렸다 일어나면 drowsy_sec(3분) 미만이라 구간 없음
        self.assertEqual(run([(30, *SIT), (120, *SLEEP), (30, *SIT)]), [])

    def test_brief_rise_keeps_one_segment(self):
        # 졸다가 1초만 고개를 들면 (회복 조건 2초 미만) 구간은 하나
        segs = run([(30, *SIT), (200, *SLEEP), (1, *SIT), (100, *SLEEP), (30, *SIT)])
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][1] - segs[0][0], 301, delta=2)

    def test_close_while_drowsy(self):
        # 세션이 끝날 때 졸고 있으면 그 시각에 닫는다
        segs = run([(30, *SIT), (240, *SLEEP)])
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][1], 270, delta=0.3)

    def test_leaving_ends_at_last_seen(self):
        # 졸다가 자리를 뜨면 마지막으로 보인 시각에 끝난다 (이탈은 F1이 away로 기록)
        segs = run([(30, *SIT), (240, *SLEEP), (20, None, 0)])
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][1], 270, delta=0.3)

    def test_auto_h0_without_calibration(self):
        # 캘리브레이션 전: 첫 30초 앉은 높이로 h0를 정한 뒤 같은 규칙으로 판정
        tr = DrowsyTracker(h0=None, drowsy_sec=180)
        segs = run([(60, *SIT), (300, *SLEEP), (60, *SIT)], tracker=tr)
        self.assertAlmostEqual(tr.h0, H0)
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][0], 60, delta=1.5)


if __name__ == '__main__':
    unittest.main()
