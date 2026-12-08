from django.db import models
from django.utils import timezone

class Post(models.Model):
    author = models.ForeignKey('auth.User', on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    text = models.TextField()
    created_date = models.DateTimeField(default=timezone.now)
    published_date = models.DateTimeField(blank=True, null=True)
    image = models.ImageField(upload_to='images/%Y/%m/%d/', default='images/default_error.png')

    @property
    def author_name(self):
        return self.author.username

    def publish(self):
        self.published_date = timezone.now()
        self.save()

    def __str__(self):
        return self.title


# ---------------------------------------------------------------------------
# F1 순공 세션 (docs/SPEC.md 4. 데이터 모델)
#   세션 = 자리에 앉아 있던 한 덩어리의 시간
#   구간 = 세션 안에서 순공에서 빼는 시간 (휴대폰 사용, 졸음, 짧은 이탈)
#   net_sec = seated_sec - (dismissed가 아닌 구간들의 합집합 길이)

def merged_seconds(intervals):
    """(시작, 끝) 목록을 겹치는 부분은 한 번만 세어 합한 초. 휴대폰 사용과 졸음이 겹쳐도 두 번 빼지 않는다."""
    total = 0.0
    cur_s = cur_e = None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += (cur_e - cur_s).total_seconds()
            cur_s, cur_e = s, e
        elif e > cur_e:
            cur_e = e
    if cur_e is not None:
        total += (cur_e - cur_s).total_seconds()
    return total


class StudySession(models.Model):
    author = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='study_sessions')
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(blank=True, null=True)   # null이면 진행 중
    seated_sec = models.IntegerField(default=0)               # 세션 길이 (ended_at - started_at)
    net_sec = models.IntegerField(default=0)                  # 순공 = seated_sec - 차감 구간
    config_ver = models.IntegerField(blank=True, null=True)   # 판정에 쓴 설정 버전 (F2)

    class Meta:
        ordering = ['-started_at', '-pk']

    def recompute(self, now=None, save=True):
        """세션 길이와 순공을 다시 계산한다. 진행 중이면 지금(now)까지로 계산한다."""
        end = self.ended_at or now or timezone.now()
        seated = max(0.0, (end - self.started_at).total_seconds())
        clipped = []
        for seg in self.segments.filter(dismissed=False):
            s = max(seg.started_at, self.started_at)      # 세션 밖으로 나간 부분은 자른다
            e = min(seg.ended_at, end)
            if e > s:
                clipped.append((s, e))
        self.seated_sec = int(round(seated))
        self.net_sec = max(0, int(round(seated - merged_seconds(clipped))))
        if save:
            self.save(update_fields=['seated_sec', 'net_sec'])
        return self

    def deducted_by_kind(self, now=None):
        """종류별 차감 초 (앱의 요약 표시용, 겹침은 종류 안에서만 합친다)."""
        end = self.ended_at or now or timezone.now()
        out = {kind: [] for kind, _ in Segment.KIND_CHOICES}
        for seg in self.segments.filter(dismissed=False):
            s, e = max(seg.started_at, self.started_at), min(seg.ended_at, end)
            if e > s:
                out[seg.kind].append((s, e))
        return {kind: int(round(merged_seconds(v))) for kind, v in out.items()}

    def __str__(self):
        return '{} {}'.format(self.author.username, self.started_at)


class Segment(models.Model):
    KIND_CHOICES = [('phone', '휴대폰 사용'), ('drowsy', '졸음'), ('away', '자리 이탈')]

    session = models.ForeignKey(StudySession, on_delete=models.CASCADE, related_name='segments')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    metric = models.FloatField(blank=True, null=True)          # 판정 근거 값 (예: 휴대폰 conf 중앙값)
    evidence = models.ForeignKey(Post, on_delete=models.SET_NULL, blank=True, null=True)  # 근거 캡처
    dismissed = models.BooleanField(default=False)             # 앱에서 '잘못된 판정'으로 교정 (선택)
    corrected_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['started_at', 'pk']

    @property
    def duration_sec(self):
        return int(round((self.ended_at - self.started_at).total_seconds()))

    # 구간이 생기거나 바뀌면 세션의 순공을 바로 다시 계산한다
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.session.recompute()

    def delete(self, *args, **kwargs):
        session = self.session
        result = super().delete(*args, **kwargs)
        session.recompute()
        return result

    def __str__(self):
        return '{} {} {}s'.format(self.session_id, self.kind, self.duration_sec)


# ---------------------------------------------------------------------------
# F2 판정 설정과 캘리브레이션 (docs/SPEC.md 3. F2 초기 설정)

DEFAULT_USE_CONF = 0.735   # 1차 측정 데이터로 얻은 값 (캘리브레이션 전 기본값)
HIST_BINS = 18 * 8         # HSV 색 분포 칸 수 (H 18칸 x S 8칸)


def percentile(values, q):
    """numpy.percentile(기본 linear)과 같은 방식의 백분위수."""
    xs = sorted(values)
    if not xs:
        raise ValueError('empty')
    pos = (len(xs) - 1) * q / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def compute_use_conf(pen, phone):
    """캘리브레이션 샘플로 use_conf를 산출한다.

    pen, phone : 단계 2(펜 필기), 단계 3(휴대폰 사용)에서 잡힌 cell phone 박스 [{'conf', 'wide'}]
      c_pen = 펜 단계 가로 박스 conf 95퍼센타일 (가로 박스가 없으면 0)
      c_use = 휴대폰 단계 가로 박스 conf 10퍼센타일
      use_conf = (c_pen + c_use) / 2, [0.5, 0.9]로 제한
    실패 : 휴대폰 단계에 가로 박스가 없거나 c_pen >= c_use (펜과 휴대폰이 신뢰도로 갈리지 않음)
    돌려주는 값 : (성공 여부, use_conf 또는 None, c_pen, c_use, 실패 이유)
    """
    pen_wide = [float(s['conf']) for s in pen if s.get('wide')]
    use_wide = [float(s['conf']) for s in phone if s.get('wide')]
    c_pen = percentile(pen_wide, 95) if pen_wide else 0.0
    if not use_wide:
        return False, None, c_pen, None, '휴대폰 단계에서 가로 박스가 잡히지 않았습니다.'
    c_use = percentile(use_wide, 10)
    if c_pen >= c_use:
        return False, None, c_pen, c_use, '펜 오검출 신뢰도가 휴대폰보다 높아 구분할 수 없습니다.'
    return True, min(0.9, max(0.5, (c_pen + c_use) / 2)), c_pen, c_use, ''


class DetectorConfig(models.Model):
    """사용자별 Edge 판정 설정. 캘리브레이션에 성공할 때마다 version이 1씩 오른다."""
    author = models.OneToOneField('auth.User', on_delete=models.CASCADE, related_name='detector_config')
    version = models.IntegerField(default=0)                   # 0 = 캘리브레이션 전 (기본값)
    roi = models.JSONField(blank=True, null=True)              # [x1, y1, x2, y2] 0~1 비율
    base_height = models.FloatField(blank=True, null=True)     # h0: 앉은 자세 person 박스 높이 비율 (F3)
    lie_height = models.FloatField(blank=True, null=True)      # 엎드린 자세 person 박스 높이 비율 (F3, 초기 설정 4단계)
    lie_conf = models.FloatField(blank=True, null=True)        # 엎드린 자세 person conf 중앙값 (산출 근거)
    use_conf = models.FloatField(default=DEFAULT_USE_CONF)
    ar_max = models.FloatField(default=1.0)                    # h/w 가 이보다 작으면 가로 박스
    hist_pen = models.JSONField(blank=True, null=True)         # 등록한 펜의 색 분포 (144칸)
    hist_phone = models.JSONField(blank=True, null=True)       # 등록한 휴대폰의 색 분포 (144칸)
    c_pen = models.FloatField(blank=True, null=True)           # 산출 근거 (앱 표시용)
    c_use = models.FloatField(blank=True, null=True)
    n_pen = models.IntegerField(default=0)
    n_phone = models.IntegerField(default=0)
    away_sec = models.IntegerField(default=120)
    drowsy_sec = models.IntegerField(default=180)
    calibrated_at = models.DateTimeField(blank=True, null=True)

    @classmethod
    def for_user(cls, user):
        return cls.objects.get_or_create(author=user)[0]

    def __str__(self):
        return '{} v{} use_conf={:.3f}'.format(self.author.username, self.version, self.use_conf)
