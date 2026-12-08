"""F3 졸음 판정 (docs/SPEC.md 3. 판정 F3)

착석 중인 person 박스 하나를 프레임마다 받아
  엎드림 : 박스 높이 < low_ratio(0.6) * h0          h0 = 기준 자세 높이 (캘리브레이션 1단계)
  정지   : 최근 still_win(10초) 박스 중심 이동 범위 / 박스 대각선 < still_ratio(0.05)
  엎드림과 정지가 함께 drowsy_sec(180초) 이어지면 졸음. 구간 시작은 조건이 처음 맞은 시각
  박스 높이가 high_ratio(0.8) * h0 이상으로 recover_sec(2초) 이어지면 졸음 끝 (끝은 처음 돌아온 시각)
  고개를 숙여 필기하는 자세는 높이 감소가 작고 손과 머리가 움직여 해당하지 않는다.

엎드린 자세를 초기 설정에서 등록했으면(lie_height) 위의 0.6, 0.8 대신 "h0와 lie_height 중 어느 쪽에 더 가까운가"로
엎드림을 판정한다. 노트북 웹캠처럼 카메라가 가까우면 엎드릴 때 박스가 오히려 커지기 때문이다 (2026-12-08 실제 측정 h/h0 1.19).
엎드림+정지가 이어지는 중에 사람이 검출되지 않으면(엎드려 얼굴이 가려져 conf가 떨어짐) 계속 엎드려 있는 것으로 본다.

검출이 잠깐 빠지거나 높이가 경계에서 흔들리는 것은 grace_sec(3초)까지 봐준다.
h0가 없으면(캘리브레이션 전) 세션 첫 auto_sec(30초) 동안의 박스 높이 중앙값을 h0로 쓴다.

카메라, 서버와 무관해서 시각을 넣어 시험할 수 있다 (Edge_System/tests/test_drowsy.py).
"""
from collections import deque
from datetime import timedelta
from statistics import median


def box_metrics(box, img_w, img_h):
    """(x1,y1,x2,y2) 픽셀 -> (높이 비율, 중심 x, 중심 y, 대각선) 모두 화면 비율."""
    x1, y1, x2, y2 = box
    w, h = (x2 - x1) / img_w, (y2 - y1) / img_h
    return h, (x1 + x2) / 2 / img_w, (y1 + y2) / 2 / img_h, (w * w + h * h) ** 0.5


class DrowsyTracker:
    """update(box, now, image) 와 close(now) 는 끝난 졸음 구간 목록을 돌려준다.
      (시작 시각, 끝 시각, metric = 구간 안 높이/h0 중앙값, 근거 이미지)
    box: box_metrics()의 결과, 이 프레임에 착석 person이 없으면 None
    """

    def __init__(self, h0=None, drowsy_sec=180.0, low_ratio=0.6, high_ratio=0.8, still_ratio=0.05,
                 still_win=10.0, recover_sec=2.0, grace_sec=3.0, auto_sec=30.0, lie_height=None,
                 hidden_max=1800.0):
        self.h0 = h0
        self.lie_height = lie_height   # 초기 설정에서 잰 엎드린 자세 높이 (없으면 0.6 * h0 규칙)
        # 엎드린 채 안 보여도 계속 엎드린 것으로 보는 최대 시간. 이 시간은 졸음으로 차감되므로 길게 잡아도 순공이 늘지 않는다
        self.hidden_max = timedelta(seconds=hidden_max)
        self.last_ratio = None   # 화면 표시용: 마지막 프레임의 높이/h0
        self.drowsy_sec = timedelta(seconds=drowsy_sec)
        self.low_ratio, self.high_ratio, self.still_ratio = low_ratio, high_ratio, still_ratio
        self.still_win = timedelta(seconds=still_win)
        self.recover_sec = timedelta(seconds=recover_sec)
        self.grace_sec = timedelta(seconds=grace_sec)
        self.auto_sec = timedelta(seconds=auto_sec)
        self.auto_heights = []
        self.auto_start = None
        self.hist = deque()   # (시각, 중심 x, 중심 y, 대각선)
        self.reset()

    def reset(self):
        self.active = False
        self.cond_start = None   # 엎드림+정지가 처음 맞은 시각
        self.cond_last = None    # 엎드림+정지가 마지막으로 맞은 시각
        self.up_since = None     # 졸음 중 높이가 돌아온 시각
        self.last_seen = None
        self.ratios = []         # (시각, 높이/h0)
        self.evidence = None

    # ---- 프레임 판정
    def lie_mode(self):
        """등록한 엎드린 자세를 쓰는가. h0와 5% 이상 달라야 구분할 수 있다."""
        return (self.h0 is not None and self.lie_height is not None
                and abs(self.lie_height - self.h0) > 0.05 * self.h0)

    def lying(self, height):
        if self.lie_mode():
            return abs(height - self.lie_height) < abs(height - self.h0)
        return self.h0 is not None and height < self.low_ratio * self.h0

    def recovered(self, height):
        if self.lie_mode():
            return not self.lying(height)
        return height >= self.high_ratio * self.h0

    @property
    def holding(self):
        """엎드림+정지가 이어지는 중 (사람이 안 보여도 앉아 있는 것으로 볼 때)."""
        return self.active or self.cond_start is not None

    def still(self, now):
        """최근 still_win 동안 중심 이동 범위가 대각선의 still_ratio 미만. 기록이 still_win만큼 쌓여야 판정."""
        if not self.hist or now - self.hist[0][0] < self.still_win - timedelta(seconds=0.5):
            return False
        xs = [p[1] for p in self.hist]
        ys = [p[2] for p in self.hist]
        diag = median(p[3] for p in self.hist)
        move = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2) ** 0.5
        return diag > 0 and move / diag < self.still_ratio

    def motion(self):
        """화면 표시용: 최근 중심 이동 범위 / 대각선."""
        if len(self.hist) < 2:
            return 0.0
        xs = [p[1] for p in self.hist]
        ys = [p[2] for p in self.hist]
        diag = median(p[3] for p in self.hist)
        return ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2) ** 0.5 / diag if diag else 0.0

    def update(self, box, now, image=None):
        if box is None:   # 착석 person이 없는 프레임 (자리 이탈은 F1이 처리)
            if self.holding and (self.last_seen is None or now - self.last_seen <= self.hidden_max):
                # 엎드려 얼굴이 가려진 것으로 본다: 조건이 계속 이어진다
                if not self.active:
                    self.cond_last = now
                    if now - self.cond_start >= self.drowsy_sec:
                        self.active = True
                return []
            if self.last_seen is not None and now - self.last_seen > self.grace_sec:
                if self.active:
                    return [self._finish(self.last_seen)]
                self.cond_start = self.cond_last = None
            return []

        height, cx, cy, diag = box
        self.last_seen = now
        self.hist.append((now, cx, cy, diag))
        while self.hist[0][0] < now - self.still_win:
            self.hist.popleft()

        if self.h0 is None:   # 캘리브레이션 전: 세션 첫 auto_sec 동안의 높이 중앙값을 기준으로
            if self.auto_start is None:
                self.auto_start = now
            if now - self.auto_start < self.auto_sec:
                self.auto_heights.append(height)
                return []
            self.h0 = median(self.auto_heights) if self.auto_heights else height

        self.last_ratio = height / self.h0
        self.ratios.append((now, self.last_ratio))

        if self.active:
            if self.recovered(height):
                if self.up_since is None:
                    self.up_since = now
                if now - self.up_since >= self.recover_sec:
                    return [self._finish(self.up_since)]
            else:
                self.up_since = None
            return []

        if self.lying(height) and self.still(now):
            if self.cond_start is None:
                self.cond_start = self.hist[0][0]   # 정지는 10초 창이 기준이므로 창의 시작부터 엎드려 있었다
                self.ratios = [r for r in self.ratios if r[0] >= self.cond_start]
            self.cond_last = now
            if self.evidence is None and image is not None:
                self.evidence = image.copy()
            if now - self.cond_start >= self.drowsy_sec:
                self.active = True
                if image is not None:
                    self.evidence = image.copy()   # 졸음이 확정된 프레임
        elif self.cond_last is None or now - self.cond_last > self.grace_sec:
            self.cond_start = self.cond_last = None
            self.ratios, self.evidence = [], None
        return []

    def close(self, now):
        """세션이 끝나거나 프로그램을 끝낼 때. 졸음 중이면 그 구간을 닫는다."""
        if self.active:
            return [self._finish(self.up_since or now)]
        self.reset()
        return []

    def _finish(self, end):
        rs = [r for t, r in self.ratios if self.cond_start <= t <= end]
        seg = (self.cond_start, end, round(median(rs), 3) if rs else None, self.evidence)
        self.reset()
        return seg
