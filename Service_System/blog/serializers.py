from django.contrib.auth.models import User
from django.utils import timezone
from blog.models import Post, StudySession, Segment
from rest_framework import serializers

class PostSerializer(serializers.ModelSerializer):
    author = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True)
    # 이름으로 보내면 해당 사용자가 없을 때 새로 만든다
    author_name = serializers.CharField(required=False, max_length=150)

    class Meta:
        model = Post
        fields = ('author', 'author_name', 'title', 'text', 'created_date', 'published_date', 'image')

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

    class Meta:
        model = Segment
        fields = ('id', 'session', 'kind', 'started_at', 'ended_at', 'duration_sec',
                  'metric', 'evidence', 'dismissed', 'corrected_at')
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

    def update(self, instance, validated_data):
        if 'dismissed' in validated_data:
            instance.corrected_at = timezone.now()
        return super().update(instance, validated_data)


class SessionSerializer(serializers.ModelSerializer):
    """목록용. 진행 중인 세션은 지금까지로 계산한 값을 보낸다."""
    is_open = serializers.SerializerMethodField()
    deducted = serializers.SerializerMethodField()

    class Meta:
        model = StudySession
        fields = ('id', 'started_at', 'ended_at', 'is_open', 'seated_sec', 'net_sec',
                  'deducted', 'config_ver')
        read_only_fields = ('seated_sec', 'net_sec')

    def to_representation(self, obj):
        if obj.ended_at is None:
            obj.recompute(save=False)
        return super().to_representation(obj)

    def get_is_open(self, obj):
        return obj.ended_at is None

    def get_deducted(self, obj):
        return obj.deducted_by_kind()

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
