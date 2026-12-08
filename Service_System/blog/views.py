from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Post, StudySession, Segment, DetectorConfig, compute_use_conf
from .forms import PostForm
from django.utils.dateparse import parse_date
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from .serializers import (PostSerializer, ImageListSerializer, ImageDetailSerializer,
                          SessionSerializer, SessionDetailSerializer, SegmentSerializer,
                          DetectorConfigSerializer, CalibrateSerializer)

POSTS_PER_PAGE = 10
MAX_PAGES = 10
SIDEBAR_ITEMS = 5

def sidebar_context():
    now = timezone.now()
    authors = (User.objects
               .annotate(post_count=Count('post', filter=Q(post__published_date__lte=now)))
               .filter(post_count__gt=0)
               .order_by('username'))
    all_posts = Post.objects.filter(published_date__lte=now).order_by('-published_date')
    return {
        'top_authors': authors.order_by('-post_count', 'username')[:SIDEBAR_ITEMS],
        'all_authors': authors,
        'recent_posts': all_posts[:SIDEBAR_ITEMS],
        'all_posts': all_posts,
        'sidebar_limit': SIDEBAR_ITEMS,
    }

def paginated(request, posts, limit_pages=True):
    # 검색이 아닐 때는 최근 MAX_PAGES 페이지까지만 넘겨 볼 수 있다
    total = posts.count()
    if limit_pages:
        posts = posts[:POSTS_PER_PAGE * MAX_PAGES]
    page_obj = Paginator(posts, POSTS_PER_PAGE).get_page(request.GET.get('page'))
    return {'page_obj': page_obj, 'posts': page_obj.object_list, 'total': total}

def post_list(request):
    query = request.GET.get('q', '').strip()
    posts = Post.objects.filter(
        published_date__lte=timezone.now()
    ).order_by('-published_date')
    if query:
        posts = posts.filter(title__icontains=query)
    return render(request, 'blog/post_list.html', {
        'query': query,
        'list_url': request.get_full_path(),
        **paginated(request, posts, limit_pages=not query),
        **sidebar_context(),
    })

def author_posts(request, username):
    author = get_object_or_404(User, username=username)
    posts = Post.objects.filter(
        author=author, published_date__lte=timezone.now()
    ).order_by('-published_date')
    return render(request, 'blog/post_list.html', {
        'current_author': author,
        'list_url': request.get_full_path(),
        **paginated(request, posts),
        **sidebar_context(),
    })

def post_detail(request, pk):
    post = get_object_or_404(Post, pk=pk)
    # 목록에서 넘어올 때 붙인 ?next= 로 보던 페이지·검색 결과로 돌아간다
    list_url = request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(list_url, allowed_hosts={request.get_host()}):
        list_url = reverse('post_list')
    return render(request, 'blog/post_detail.html', {
        'post': post,
        'list_url': list_url,
        'current_author': post.author,
        **sidebar_context(),
    })

def post_new(request):
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            post = form.save(commit=False)
            post.author = request.user
            post.published_date = timezone.now()
            post.save()
            return redirect('post_detail', pk=post.pk)
    else:
        form = PostForm()
    return render(request, 'blog/post_edit.html', {'form': form})

def post_edit(request, pk):
    post = get_object_or_404(Post, pk=pk)
    if request.method == "POST":
        form = PostForm(request.POST, instance=post)
        if form.is_valid():
            post = form.save(commit=False)
            post.author = request.user
            post.published_date = timezone.now()
            post.save()
            return redirect('post_detail', pk=post.pk)
    else:
        form = PostForm(instance=post)
    return render(request, 'blog/post_edit.html', {'form': form})

def js_test(request):
    return render(request, 'blog/js_test.html', {})

class IntruderImage(viewsets.ModelViewSet):
    queryset = Post.objects.all()
    serializer_class = PostSerializer


# ---------------------------------------------------------------------------
# 2-4 이미지 목록, 획득 API
#   GET /api_root/images/?date=YYYY-MM-DD&q=제목&author=이름&page=N&size=N  목록 (최신순, 페이지)
#   GET /api_root/images/<id>/                                             이미지 한 장 획득

def date_param(params):
    """?date=YYYY-MM-DD 를 date로 바꾼다. 없으면 None, 형식이 틀리거나 없는 날짜면 400."""
    date_text = params.get('date', '').strip()
    if not date_text:
        return None
    try:
        day = parse_date(date_text) if len(date_text) == 10 else None
    except ValueError:          # 형식은 맞지만 없는 날짜 (예: 2026-13-01)
        day = None
    if day is None:
        raise ValidationError({'date': 'YYYY-MM-DD 형식이어야 합니다.'})
    return day


class ImagePagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'size'
    max_page_size = 50


class ImageViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = ImagePagination

    def get_queryset(self):
        posts = (Post.objects.select_related('author')
                 .filter(published_date__lte=timezone.now())
                 .order_by('-published_date', '-pk'))
        params = self.request.query_params

        day = date_param(params)
        if day:
            posts = posts.filter(published_date__date=day)

        query = params.get('q', '').strip()
        if query:
            posts = posts.filter(title__icontains=query)

        author = params.get('author', '').strip()
        if author:
            posts = posts.filter(author__username=author)
        return posts

    def get_serializer_class(self):
        return ImageDetailSerializer if self.action == 'retrieve' else ImageListSerializer


# ---------------------------------------------------------------------------
# F1 순공 세션
#   POST  /api_root/sessions/                 세션 시작 (Edge)          {started_at}
#   PATCH /api_root/sessions/<id>/            세션 종료 (Edge)          {ended_at}
#   GET   /api_root/sessions/?date=&open=1    날짜별 목록 (App)
#   GET   /api_root/sessions/<id>/            획득, 구간 포함 (App)
#   GET   /api_root/sessions/summary/?date=   하루 합계: 오늘 순공 (App)
#   POST  /api_root/segments/                 구간 게시 (Edge)
#   PATCH /api_root/segments/<id>/            교정 {dismissed} (App, 선택)
# 모두 로그인한 본인의 데이터만 보인다.

class SessionViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = None                         # 하루 세션은 몇 개뿐이라 한 번에 준다
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        sessions = (StudySession.objects.filter(author=self.request.user)
                    .prefetch_related('segments'))
        day = date_param(self.request.query_params)
        if day:
            sessions = sessions.filter(started_at__date=day)
        if self.request.query_params.get('open') == '1':
            sessions = sessions.filter(ended_at__isnull=True)
        return sessions

    def get_serializer_class(self):
        return SessionDetailSerializer if self.action == 'retrieve' else SessionSerializer

    def perform_create(self, serializer):
        serializer.save(author=self.request.user).recompute()

    def perform_update(self, serializer):
        serializer.save().recompute()

    @action(detail=False)
    def summary(self, request):
        day = date_param(request.query_params) or timezone.localdate()
        sessions = StudySession.objects.filter(author=request.user, started_at__date=day)
        now = timezone.now()
        total = {'seated_sec': 0, 'net_sec': 0}
        deducted = {kind: 0 for kind, _ in Segment.KIND_CHOICES}
        for ses in sessions:
            ses.recompute(now=now, save=False)
            total['seated_sec'] += ses.seated_sec
            total['net_sec'] += ses.net_sec
            for kind, sec in ses.deducted_by_kind(now=now).items():
                deducted[kind] += sec
        return Response({'date': day.isoformat(), 'sessions': sessions.count(),
                         **total, 'deducted': deducted})


class SegmentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = SegmentSerializer
    pagination_class = None
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        return Segment.objects.filter(session__author=self.request.user)


# ---------------------------------------------------------------------------
# F2 판정 설정과 캘리브레이션
#   GET  /api_root/config/             내 설정 (Edge는 시작할 때 읽고, 앱은 캘리브레이션 화면에 표시)
#   POST /api_root/config/calibrate/   초기 설정 샘플로 임계값 산출. 성공하면 version + 1

class DetectorConfigViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def list(self, request):
        config = DetectorConfig.for_user(request.user)
        return Response(DetectorConfigSerializer(config).data)

    @action(detail=False, methods=['post'])
    def calibrate(self, request):
        data = CalibrateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        ok, use_conf, c_pen, c_use, reason = compute_use_conf(v['pen'], v['phone'])
        if not ok:
            # 실패하면 설정은 그대로 두고 이유를 돌려준다 (카메라 위치를 바꿔 다시 하도록)
            return Response({'ok': False, 'reason': reason, 'c_pen': c_pen, 'c_use': c_use},
                            status=400)
        config = DetectorConfig.for_user(request.user)
        config.version += 1
        config.use_conf, config.c_pen, config.c_use = use_conf, c_pen, c_use
        config.n_pen, config.n_phone = len(v['pen']), len(v['phone'])
        for field in ('hist_pen', 'hist_phone', 'roi', 'base_height', 'lie_height', 'lie_conf'):
            if v.get(field) is not None:
                setattr(config, field, v[field])
        config.calibrated_at = timezone.now()
        config.save()
        return Response({'ok': True, **DetectorConfigSerializer(config).data})
