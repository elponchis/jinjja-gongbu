"""F2 휴대폰 사용 판정 시험 (카메라, 서버 없이 시각만 넣어 돌린다)

    Edge_System/venv/Scripts/python.exe -m unittest discover -s Edge_System/tests
"""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'yolov5'))
from phone_usage import PhoneTracker, hist, is_use_candidate, sim  # noqa: E402

T0 = datetime(2026, 12, 7, 10, 0, 0)
FPS = 10


def run(pattern, tracker=None):
    """pattern: [(초, 사용 후보 여부, conf)] 를 FPS로 펼쳐 넣고, 나온 구간을 (시작초, 끝초, metric)로 돌려준다."""
    tr = tracker or PhoneTracker()
    out, t = [], 0.0
    for sec, cand, conf in pattern:
        for _ in range(int(sec * FPS)):
            now = T0 + timedelta(seconds=t)
            out += tr.update(cand, now, conf if cand else None, np.zeros((4, 4, 3), np.uint8))
            t += 1.0 / FPS
    out += tr.close(T0 + timedelta(seconds=t))
    return [((s - T0).total_seconds(), (e - T0).total_seconds(), m) for s, e, m, _ in out]


class CandidateTest(unittest.TestCase):
    def test_wide_and_confident(self):
        self.assertTrue(is_use_candidate((0, 0, 100, 60), 0.80, use_conf=0.735))

    def test_tall_box_is_writing_hand(self):
        # 펜을 쥔 손은 세로 박스로 잡힌다
        self.assertFalse(is_use_candidate((0, 0, 60, 100), 0.95, use_conf=0.735))

    def test_low_conf_is_resting_or_pen(self):
        self.assertFalse(is_use_candidate((0, 0, 100, 60), 0.60, use_conf=0.735))

    def test_appearance_condition(self):
        box = (0, 0, 100, 60)
        self.assertTrue(is_use_candidate(box, 0.8, 0.735, sim_phone=0.7, sim_pen=0.2))
        self.assertFalse(is_use_candidate(box, 0.8, 0.735, sim_phone=0.2, sim_pen=0.7))

    def test_hist_similarity(self):
        red = np.zeros((20, 20, 3), np.uint8)
        red[:] = (0, 0, 255)
        blue = np.zeros((20, 20, 3), np.uint8)
        blue[:] = (255, 0, 0)
        self.assertEqual(len(hist(red)), 144)
        self.assertGreater(sim(hist(red), hist(red)), sim(hist(red), hist(blue)))
        self.assertIsNone(hist(red[:0]))
        self.assertIsNone(sim(None, hist(red)))


class PhoneTrackerTest(unittest.TestCase):
    def test_t5_no_candidate_no_segment(self):
        # T5: 휴대폰을 책상에 둔 채 착석 (사용 후보 없음) -> 구간 없음
        self.assertEqual(run([(60, False, None)]), [])

    def test_t4_one_minute_use(self):
        # T4: 1분 사용 -> 구간 1개, 길이 약 60초 (시작은 조건이 처음 맞은 때, 끝은 후보가 사라진 때)
        segs = run([(30, False, None), (60, True, 0.82), (30, False, None)])
        self.assertEqual(len(segs), 1)
        s, e, m = segs[0]
        self.assertAlmostEqual(e - s, 60, delta=2)
        self.assertAlmostEqual(s, 31.8, delta=0.5)   # 3초 창에서 비율 0.6을 넘는 시점
        self.assertEqual(m, 0.82)

    def test_t6_two_pickups(self):
        # T6: 두 번 들었다 놓기 -> 구간 2개
        segs = run([(10, False, None), (20, True, 0.8), (20, False, None), (15, True, 0.9), (10, False, None)])
        self.assertEqual(len(segs), 2)
        self.assertEqual([m for *_, m in segs], [0.8, 0.9])

    def test_short_flash_ignored(self):
        # 1.5초 잠깐 잡힌 것은 사용이 아니다 (2초 지속 조건)
        self.assertEqual(run([(10, False, None), (1.5, True, 0.9), (10, False, None)]), [])

    def test_scattered_candidates_ignored(self):
        # 펜을 들고 생각할 때처럼 흩어진 후보(10프레임에 1번)는 비율 0.6을 넘지 못한다
        pattern = [(0.1, i % 10 == 0, 0.8) for i in range(600)]
        self.assertEqual(run(pattern), [])

    def test_brief_dropouts_keep_one_segment(self):
        # 사용 중 검출이 2초 끊겨도 (종료 조건 5초 미만) 구간은 하나
        segs = run([(10, False, None), (20, True, 0.8), (2, False, None), (20, True, 0.8), (10, False, None)])
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][1] - segs[0][0], 42, delta=2)

    def test_close_while_using(self):
        # 세션이 끝날 때 사용 중이면 그 시각에 닫는다
        segs = run([(5, False, None), (30, True, 0.8)])
        self.assertEqual(len(segs), 1)
        self.assertAlmostEqual(segs[0][1], 35, delta=0.2)

    def test_evidence_is_best_conf_frame(self):
        tr = PhoneTracker()
        out = []
        for i in range(100):
            img = np.full((2, 2, 3), i, np.uint8)
            cand = i < 60
            out += tr.update(cand, T0 + timedelta(seconds=i / FPS), 0.7 + i / 1000 if cand else None,
                             img)
        out += tr.close(T0 + timedelta(seconds=100))
        self.assertEqual(len(out), 1)
        self.assertEqual(int(out[0][3][0, 0, 0]), 59)   # conf가 가장 높았던 프레임


if __name__ == '__main__':
    unittest.main()


class JsonTypeTest(unittest.TestCase):
    """2026-12-08 실제 등록에서 numpy.bool_ 때문에 request.json 저장이 실패한 문제의 재발 방지."""

    def test_is_wide_returns_python_bool_for_numpy_coords(self):
        import json
        from phone_usage import is_wide
        x1, y1, x2, y2 = np.array([10, 20, 110, 70], dtype=np.float32)   # YOLO 검출 좌표와 같은 형
        wide = is_wide(x1, y1, x2, y2)
        self.assertIs(type(wide), bool)
        self.assertEqual(json.dumps({'wide': wide}), '{"wide": true}')
