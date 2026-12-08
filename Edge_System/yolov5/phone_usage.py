"""F2 휴대폰 사용 판정 (docs/SPEC.md 3. 판정 F2)

1) 프레임 판정 : cell phone 박스가 '사용 후보'인가
     가로 박스 (h/w < ar_max)            필기하는 손의 오검출은 세로 박스가 많다
     conf >= use_conf                   놓인 휴대폰, 가로로 잡힌 펜은 신뢰도가 낮다
     등록한 휴대폰과 더 닮음 (sim_phone > sim_pen)   등록 외형이 있을 때만
2) 구간 판정 : PhoneTracker 상태 기계
     use_ratio = 최근 win_sec(3초) 프레임 중 사용 후보 프레임 비율
     use_ratio >= start_ratio(0.6) 가 start_sec(2초) 이어지면 사용 시작 (시작 시각은 조건이 처음 맞은 때)
     use_ratio <  end_ratio(0.2)   가 end_sec(5초) 이어지면 사용 종료 (끝 시각은 조건이 처음 맞은 때)
   구간이 끝나면 metric(구간 안 사용 후보 conf 중앙값)과 근거 캡처(conf가 가장 높았던 프레임)를 함께 돌려준다.

카메라, 서버와 무관해서 시각을 넣어 시험할 수 있다 (Edge_System/tests/test_phone_usage.py).
"""
from collections import deque
from datetime import timedelta
from statistics import median

import cv2
import numpy as np

HIST_BINS = (18, 8)   # HSV 색 분포 (H 18칸 x S 8칸) = 144칸, 서버 DetectorConfig와 같다


def hist(crop):
    """박스 이미지의 HSV 색 분포 (정규화한 144칸). 빈 이미지면 None."""
    if crop is None or crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1], None, list(HIST_BINS), [0, 180, 0, 256])
    return cv2.normalize(h, None).flatten()


def sim(h, ref):
    """두 색 분포의 상관계수 (-1~1). 어느 한쪽이 없으면 None."""
    if h is None or ref is None:
        return None
    return float(cv2.compareHist(np.asarray(h, np.float32), np.asarray(ref, np.float32), cv2.HISTCMP_CORREL))


def crop_of(frame, x1, y1, x2, y2):
    H, W = frame.shape[:2]
    return frame[max(0, int(y1)):min(H, int(y2)), max(0, int(x1)):min(W, int(x2))]


def is_wide(x1, y1, x2, y2, ar_max=1.0):
    # 검출 좌표는 numpy 값이라 비교 결과가 numpy.bool_이 된다. JSON으로 보낼 수 있게 파이썬 bool로 돌려준다
    return bool((y2 - y1) / max(1.0, x2 - x1) < ar_max)


def is_use_candidate(box, conf, use_conf, ar_max=1.0, sim_phone=None, sim_pen=None):
    """cell phone 박스 하나가 사용 후보인가. 등록 외형(sim)이 없으면 모양과 신뢰도만 본다."""
    if not is_wide(*box, ar_max=ar_max) or conf < use_conf:
        return False
    if sim_phone is not None and sim_pen is not None:
        return sim_phone > sim_pen
    return True


class PhoneTracker:
    """프레임별 사용 후보 여부를 휴대폰 사용 구간으로 바꾼다.

    update(cand, now, conf, image) 와 close(now) 는 끝난 구간 목록을 돌려준다.
      (시작 시각, 끝 시각, metric, 근거 이미지)
    """

    def __init__(self, win_sec=3.0, start_ratio=0.6, end_ratio=0.2, start_sec=2.0, end_sec=5.0):
        self.win_sec = timedelta(seconds=win_sec)
        self.start_sec, self.end_sec = timedelta(seconds=start_sec), timedelta(seconds=end_sec)
        self.start_ratio, self.end_ratio = start_ratio, end_ratio
        self.window = deque()      # (시각, 사용 후보 여부)
        self.active = False
        self.reset()

    def reset(self):
        self.window.clear()
        self.active = False
        self.on = None             # 시작 조건이 처음 맞은 시각
        self.off = None            # 종료 조건이 처음 맞은 시각
        self.start = None
        self.confs = []            # (시각, conf) 시작 조건이 맞은 뒤의 사용 후보
        self.best = None           # (conf, 이미지) 근거 캡처 후보

    def ratio(self):
        return sum(c for _, c in self.window) / len(self.window) if self.window else 0.0

    def update(self, cand, now, conf=None, image=None):
        self.window.append((now, bool(cand)))
        while self.window[0][0] <= now - self.win_sec:   # 최근 win_sec 초만 남긴다
            self.window.popleft()
        r = self.ratio()

        if cand and conf is not None and (self.on is not None or self.active or r >= self.start_ratio):
            self.confs.append((now, conf))
            if image is not None and (self.best is None or conf > self.best[0]):
                self.best = (conf, image.copy())

        if not self.active:
            if r >= self.start_ratio:
                if self.on is None:
                    self.on = now
                if now - self.on >= self.start_sec:
                    self.active, self.start, self.off = True, self.on, None
            else:
                self.on, self.confs, self.best = None, [], None
            return []

        if r < self.end_ratio:
            if self.off is None:
                self.off = now
            if now - self.off >= self.end_sec:
                return [self._finish(self.off)]
        else:
            self.off = None
        return []

    def close(self, now):
        """세션이 끝나거나 프로그램을 끝낼 때. 사용 중이면 그 구간을 닫는다."""
        if not self.active:
            self.reset()
            return []
        return [self._finish(self.off if self.off is not None else now)]

    def _finish(self, end):
        confs = [c for t, c in self.confs if self.start <= t <= end]
        seg = (self.start, end, round(median(confs), 3) if confs else None,
               self.best[1] if self.best else None)
        self.reset()
        return seg
