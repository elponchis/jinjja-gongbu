from django.contrib.auth.models import User
from django.utils import timezone
from blog.models import Post, StudySession, Segment, DetectorConfig, HIST_BINS
from rest_framework import serializers

class PostSerializer(serializers.ModelSerializer):
    author = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True)
    # 이름으로 보내면 해당 사용자가 없을 때 새로 만든다
    author_name = serializers.CharField(required=False, max_length=150)

    class Meta:
        model = Post
        fields = ('id', 'author', 'author_name', 'title', 'text', 'created_date', 'published_date', 'image')
        read_only_fields = ('id',)   # Edge가 근거 캡처로 쓸 게시물 번호를 받는다 (F2)

    def validate(self, attrs):
        name = attrs.pop('author_name', '').strip()
        if name:
            attrs['author'], _ = User.objects.get_or_create(username=name)
        elif attrs.get('author') is None and (self.instance is None or 'author' in attrs):
            raise serializers.ValidationError({'author_name': '작성자를 입력하세요.'})
        return attrs


# ---------------------------------------------------------------------------
# 2-4 이미지 목록, 획득 API (읽기 전용)

class ImageListSerializer(serializers.ModelSerializer):
    """목록용: 앱 목록 한 줄에 필요한 값만 보낸다."""
    author_name = serializers.CharField(source='author.username', read_only=True)

    class Meta:
        model = Post
        fields = ('id', 'title', 'author_name', 'published_date', 'image')
        read_only_fields = fields


class ImageDetailSerializer(ImageListSerializer):
    """획득용: 이미지 한 장의 본문과 파일 정보까지 보낸다."""
    width = serializers.SerializerMethodField()
    height = serializers.SerializerMethodField()
    file_size = serializers.SerializerMethodField()

    class Meta(ImageListSerializer.Meta):
        fields = ImageListSerializer.Meta.fields + (
            'text', 'created_date', 'width', 'height', 'file_size')
        read_only_fields = fields

    # 파일이 지워졌거나 기본 이미지가 없으면 null
    def _image_attr(self, obj, attr):
        try:
            return getattr(obj.image, attr)
        except (FileNotFoundError, ValueError, OSError):
            return None

    def get_width(self, obj):
        return self._image_attr(obj, 'width')

    def get_height(self, obj):
        return self._image_attr(obj, 'height')

    def get_file_size(self, obj):
        return self._image_attr(obj, 'size')


# ---------------------------------------------------------------------------
# F1 순공 세션

class SegmentSerializer(serializers.ModelSerializer):
    """구간. Edge가 구간이 끝날 때 한 번에 게시한다. 게시 뒤에는 dismissed(교정)만 바꿀 수 있다."""
    duration_sec = serializers.IntegerField(read_only=True)
    evidence_image = serializers.SerializerMethodField()   # 근거 캡처 이미지 주소 (앱 표시용)

    class Meta:
        model = Segment
        fields = ('id', 'session', 'kind', 'started_at', 'ended_at', 'duration_sec',
                  'metric', 'evidence', 'evidence_image', 'dismissed', 'corrected_at')
        read_only_fields = ('corrected_at',)

    def validate(self, attrs):
        if self.instance is not None:                     # PATCH: 교정만 허용
            extra = set(attrs) - {'dismissed'}
            if extra:
                raise serializers.ValidationError({f: '게시한 구간은 dismissed만 바꿀 수 있습니다.' for f in extra})
            return attrs

        user = self.context['request'].user
        session, s, e = attrs['session'], attrs['started_at'], attrs['ended_at']
        if session.author_id != user.id:
            raise serializers.ValidationError({'session': '본인의 세션에만 구간을 올릴 수 있습니다.'})
        if e < s:
            raise serializers.ValidationError({'ended_at': '끝 시각이 시작 시각보다 빠릅니다.'})
        if s < session.started_at:
            raise serializers.ValidationError({'started_at': '세션 시작 전의 구간입니다.'})
        if session.ended_at and e > session.ended_at:
            raise serializers.ValidationError({'ended_at': '세션이 끝난 뒤의 구간입니다.'})
        evidence = attrs.get('evidence')
        if evidence is not None and evidence.author_id != user.id:
            raise serializers.ValidationError({'evidence': '본인의 캡처만 근거로 쓸 수 있습니다.'})
        return attrs

    def get_evidence_image(self, obj):
        if obj.evidence is None or not obj.evidence.image:
            return None
        request = self.context.get('request')
        url = obj.evidence.image.url
        return request.build_absolute_uri(url) if request else url

    def update(self, instance, validated_data):
        if 'dismissed' in validated_data:
            instance.corrected_at = timezone.now()
        return super().update(instance, validated_data)


class SessionSerializer(serializers.ModelSerializer):
    """목록용. 진행 중인 세션은 지금까지로 계산한 값을 보낸다."""
    is_open = serializers.SerializerMethodField()
    deducted = serializers.SerializerMethodField()
    timeline = serializers.SerializerMethodField()   # 앱 목록의 시간 막대용 (구간 종류와 시각만)

    class Meta:
        model = StudySession
        fields = ('id', 'started_at', 'ended_at', 'is_open', 'seated_sec', 'net_sec',
                  'deducted', 'config_ver', 'timeline')
        read_only_fields = ('seated_sec', 'net_sec')

    def to_representation(self, obj):
        if obj.ended_at is None:
            obj.recompute(save=False)
        return super().to_representation(obj)

    def get_is_open(self, obj):
        return obj.ended_at is None

    def get_deducted(self, obj):
        return obj.deducted_by_kind()

    def get_timeline(self, obj):
        at = serializers.DateTimeField().to_representation   # started_at과 같은 한국 시간 형식으로
        return [{'kind': seg.kind, 'started_at': at(seg.started_at), 'ended_at': at(seg.ended_at),
                 'dismissed': seg.dismissed} for seg in obj.segments.all()]

    def validate(self, attrs):
        start = attrs.get('started_at', getattr(self.instance, 'started_at', None))
        end = attrs.get('ended_at', getattr(self.instance, 'ended_at', None))
        if start is None:
            raise serializers.ValidationError({'started_at': '시작 시각이 필요합니다.'})
        if end is not None and end < start:
            raise serializers.ValidationError({'ended_at': '끝 시각이 시작 시각보다 빠릅니다.'})
        if self.instance is not None and 'started_at' in attrs:
            raise serializers.ValidationError({'started_at': '시작 시각은 바꿀 수 없습니다.'})
        return attrs


class SessionDetailSerializer(SessionSerializer):
    """획득용: 구간까지 포함한다."""
    segments = SegmentSerializer(many=True, read_only=True)

    class Meta(SessionSerializer.Meta):
        fields = SessionSerializer.Meta.fields + ('segments',)


# ---------------------------------------------------------------------------
# F2 판정 설정과 캘리브레이션

class DetectorConfigSerializer(serializers.ModelSerializer):
    calibrated = serializers.SerializerMethodField()

    class Meta:
        model = DetectorConfig
        fields = ('version', 'calibrated', 'calibrated_at', 'roi', 'base_height', 'lie_height', 'lie_conf',
                  'use_conf', 'ar_max',
                  'c_pen', 'c_use', 'n_pen', 'n_phone', 'away_sec', 'drowsy_sec', 'hist_pen', 'hist_phone')
        read_only_fields = fields

    def get_calibrated(self, obj):
        return obj.version > 0


class BoxSampleSerializer(serializers.Serializer):
    conf = serializers.FloatField(min_value=0, max_value=1)
    wide = serializers.BooleanField()


class CalibrateSerializer(serializers.Serializer):
    """Edge의 초기 설정(40초)에서 모은 샘플. 임계값은 서버가 산출한다."""
    pen = BoxSampleSerializer(many=True)
    phone = BoxSampleSerializer(many=True)
    hist_pen = serializers.ListField(child=serializers.FloatField(), required=False, allow_null=True)
    hist_phone = serializers.ListField(child=serializers.FloatField(), required=False, allow_null=True)
    roi = serializers.ListField(child=serializers.FloatField(min_value=0, max_value=1),
                                min_length=4, max_length=4, required=False, allow_null=True)
    base_height = serializers.FloatField(min_value=0, max_value=1, required=False, allow_null=True)
    lie_height = serializers.FloatField(min_value=0, max_value=1, required=False, allow_null=True)
    lie_conf = serializers.FloatField(min_value=0, max_value=1, required=False, allow_null=True)

    def validate_hist_pen(self, value):
        return self._hist(value)

    def validate_hist_phone(self, value):
        return self._hist(value)

    @staticmethod
    def _hist(value):
        if value is not None and len(value) != HIST_BINS:
            raise serializers.ValidationError(f'색 분포는 {HIST_BINS}칸이어야 합니다.')
        return value

    def validate_roi(self, value):
        if value is not None and not (value[0] < value[2] and value[1] < value[3]):
            raise serializers.ValidationError('x1 < x2, y1 < y2 이어야 합니다.')
        return value
