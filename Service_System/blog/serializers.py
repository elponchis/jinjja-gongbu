from django.contrib.auth.models import User
from blog.models import Post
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
