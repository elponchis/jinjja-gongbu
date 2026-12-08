import io
import json
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Post, DetectorConfig, compute_use_conf, percentile

API_URL = '/api_root/Post/'
TEST_MEDIA_ROOT = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def make_image_file(name='test.jpg', size=(100, 80), color=(200, 60, 60)):
    """테스트용 이미지 파일을 메모리에 생성한다."""
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='JPEG')
    buffer.seek(0)
    buffer.name = name
    return buffer


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class PostApiTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username='tester', email='tester@example.com', password='test1234'
        )
        self.token = Token.objects.create(user=self.user)

        self.client = APIClient()
        self.auth_client = APIClient()
        self.auth_client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)

    def create_post(self, title='테스트 게시물'):
        return Post.objects.create(
            author=self.user,
            title=title,
            text='본문',
            created_date=timezone.now(),
            published_date=timezone.now(),
        )

    def test_get_returns_200(self):
        response = self.auth_client.get(API_URL)
        self.assertEqual(response.status_code, 200)

    def test_get_returns_json_array(self):
        self.create_post()
        response = self.auth_client.get(API_URL)
        data = json.loads(response.content)
        self.assertIsInstance(data, list)
        self.assertEqual(len(data), 1)

    def test_get_item_has_required_fields(self):
        self.create_post()
        response = self.auth_client.get(API_URL)
        item = json.loads(response.content)[0]

        for field in ('author', 'title', 'text',
                      'created_date', 'published_date', 'image'):
            self.assertIn(field, item)

    def test_allowed_methods(self):
        response = self.auth_client.options(API_URL)
        allow = response.headers.get('Allow', '')
        for method in ('GET', 'POST', 'HEAD', 'OPTIONS'):
            self.assertIn(method, allow)

    def test_post_creates_item(self):
        now = timezone.now().isoformat()
        payload = {
            'author': self.user.id,
            'title': 'curl 테스트',
            'text': 'API 자동 테스트로 작성된 게시물',
            'created_date': now,
            'published_date': now,
            'image': make_image_file(),
        }

        response = self.auth_client.post(API_URL, payload, format='multipart')

        self.assertIn(response.status_code, (200, 201))
        self.assertEqual(Post.objects.count(), 1)
        self.assertEqual(Post.objects.first().title, 'curl 테스트')

    def test_post_saves_image(self):
        now = timezone.now().isoformat()
        payload = {
            'author': self.user.id,
            'title': '이미지 포함',
            'text': '이미지 업로드 확인',
            'created_date': now,
            'published_date': now,
            'image': make_image_file('photo.jpg'),
        }

        self.auth_client.post(API_URL, payload, format='multipart')
        post = Post.objects.first()

        self.assertTrue(post.image)
        self.assertIn('photo', post.image.name)

    def test_image_url_in_response(self):
        now = timezone.now().isoformat()
        self.auth_client.post(API_URL, {
            'author': self.user.id,
            'title': 'URL 확인',
            'text': '본문',
            'created_date': now,
            'published_date': now,
            'image': make_image_file(),
        }, format='multipart')

        response = self.auth_client.get(API_URL)
        item = json.loads(response.content)[0]

        self.assertTrue(item['image'].startswith('http'))

    def test_post_with_new_author_name_creates_user(self):
        now = timezone.now().isoformat()
        response = self.auth_client.post(API_URL, {
            'author_name': '새작성자',
            'title': '이름으로 게시',
            'text': '본문',
            'created_date': now,
            'published_date': now,
            'image': make_image_file(),
        }, format='multipart')

        self.assertEqual(response.status_code, 201)
        self.assertTrue(User.objects.filter(username='새작성자').exists())
        self.assertEqual(Post.objects.first().author.username, '새작성자')
        self.assertEqual(json.loads(response.content)['author_name'], '새작성자')

    def test_post_with_existing_author_name_reuses_user(self):
        now = timezone.now().isoformat()
        self.auth_client.post(API_URL, {
            'author_name': 'tester',
            'title': '기존 작성자',
            'text': '본문',
            'created_date': now,
            'published_date': now,
            'image': make_image_file(),
        }, format='multipart')

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Post.objects.first().author, self.user)

    def test_post_without_author_fails(self):
        now = timezone.now().isoformat()
        response = self.auth_client.post(API_URL, {
            'author': '',
            'author_name': '',
            'title': '작성자 없음',
            'text': '본문',
            'created_date': now,
            'published_date': now,
            'image': make_image_file(),
        }, format='multipart')

        self.assertEqual(response.status_code, 400)
        self.assertIn('author_name', json.loads(response.content))
        self.assertEqual(Post.objects.count(), 0)

    def test_post_without_title_fails(self):
        now = timezone.now().isoformat()
        response = self.auth_client.post(API_URL, {
            'author': self.user.id,
            'text': '제목 없음',
            'created_date': now,
            'published_date': now,
        }, format='multipart')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Post.objects.count(), 0)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class PostListViewTest(TestCase):
    """웹 페이지(브라우저 화면) 동작 확인"""

    def setUp(self):
        self.user = User.objects.create_user(username='viewer', password='test1234')

    def test_post_list_page_opens(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)

    def test_published_post_shown(self):
        Post.objects.create(
            author=self.user,
            title='게시된 글',
            text='본문',
            created_date=timezone.now(),
            published_date=timezone.now(),
        )

        response = self.client.get('/')
        self.assertContains(response, '게시된 글')

    def test_author_page_shows_only_that_author(self):
        other = User.objects.create_user(username='other', password='test1234')
        Post.objects.create(author=self.user, title='내 글', text='본문',
                            published_date=timezone.now())
        Post.objects.create(author=other, title='남의 글', text='본문',
                            published_date=timezone.now())

        response = self.client.get(reverse('author_posts', kwargs={'username': 'other'}))

        self.assertEqual(response.status_code, 200)
        titles = [post.title for post in response.context['posts']]
        self.assertEqual(titles, ['남의 글'])

    def test_unknown_author_page_404(self):
        response = self.client.get(reverse('author_posts', kwargs={'username': 'nobody'}))
        self.assertEqual(response.status_code, 404)

    def test_search_by_title(self):
        for title in ('Django 배포 기록', '안드로이드 업로드', 'django 테스트'):
            Post.objects.create(author=self.user, title=title, text='본문',
                                published_date=timezone.now())

        response = self.client.get('/', {'q': 'django'})

        titles = sorted(post.title for post in response.context['posts'])
        self.assertEqual(titles, ['Django 배포 기록', 'django 테스트'])

    def make_posts(self, count):
        now = timezone.now()
        Post.objects.bulk_create([
            Post(author=self.user, title=f'글 {i:03d}', text='본문',
                 published_date=now - timedelta(minutes=i))
            for i in range(count)
        ])

    def test_list_shows_ten_posts_per_page(self):
        self.make_posts(25)

        first = self.client.get('/')
        third = self.client.get('/', {'page': 3})

        self.assertEqual(len(first.context['posts']), 10)
        self.assertEqual(first.context['posts'][0].title, '글 000')
        self.assertEqual(len(third.context['posts']), 5)

    def test_list_stops_at_ten_pages_but_search_finds_older(self):
        self.make_posts(105)

        response = self.client.get('/', {'page': 11})
        self.assertEqual(response.context['page_obj'].paginator.num_pages, 10)
        self.assertEqual(response.context['posts'][9].title, '글 099')

        found = self.client.get('/', {'q': '글 104'})
        self.assertEqual([p.title for p in found.context['posts']], ['글 104'])

    def test_sidebar_limits_items_to_five(self):
        for i in range(7):
            user = User.objects.create_user(username=f'writer{i}', password='test1234')
            Post.objects.create(author=user, title=f'작성자 {i}', text='본문',
                                published_date=timezone.now())

        response = self.client.get('/')

        self.assertEqual(len(response.context['top_authors']), 5)
        self.assertEqual(len(response.context['recent_posts']), 5)
        self.assertEqual(len(response.context['all_authors']), 7)

    def test_detail_back_link_returns_to_previous_list(self):
        self.make_posts(15)
        post = Post.objects.get(title='글 012')

        listing = self.client.get('/', {'page': 2})
        self.assertContains(listing, f'/post/{post.pk}/?next=/%3Fpage%3D2')

        detail = self.client.get(f'/post/{post.pk}/', {'next': '/?page=2'})
        self.assertEqual(detail.context['list_url'], '/?page=2')

    def test_detail_back_link_ignores_external_url(self):
        self.make_posts(1)
        post = Post.objects.first()

        detail = self.client.get(f'/post/{post.pk}/', {'next': 'https://example.com/'})

        self.assertEqual(detail.context['list_url'], '/')

    def test_unpublished_post_hidden(self):
        Post.objects.create(
            author=self.user,
            title='임시 저장 글',
            text='본문',
            created_date=timezone.now(),
        )

        response = self.client.get('/')
        self.assertNotContains(response, '임시 저장 글')


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class PostEditViewTest(TestCase):
    """웹 작성·수정 폼과 모델 메소드 동작 확인"""

    def setUp(self):
        self.user = User.objects.create_user(username='editor', password='test1234')
        self.client.force_login(self.user)

    def test_post_new_get_shows_form(self):
        response = self.client.get(reverse('post_new'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'blog/post_edit.html')
        self.assertIn('form', response.context)

    def test_post_new_post_saves_and_redirects(self):
        response = self.client.post(reverse('post_new'),
                                    {'title': '웹에서 쓴 글', 'text': '본문'})

        post = Post.objects.get()
        self.assertRedirects(response, reverse('post_detail', kwargs={'pk': post.pk}))
        self.assertEqual(post.title, '웹에서 쓴 글')
        self.assertEqual(post.author, self.user)
        self.assertIsNotNone(post.published_date)

    def test_post_edit_get_shows_form_with_post(self):
        post = Post.objects.create(author=self.user, title='원래 제목', text='본문')

        response = self.client.get(reverse('post_edit', kwargs={'pk': post.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form'].instance, post)
        self.assertContains(response, '원래 제목')

    def test_post_edit_post_updates_and_redirects(self):
        post = Post.objects.create(author=self.user, title='원래 제목', text='본문')

        response = self.client.post(reverse('post_edit', kwargs={'pk': post.pk}),
                                    {'title': '수정한 제목', 'text': '수정한 본문'})

        post.refresh_from_db()
        self.assertRedirects(response, reverse('post_detail', kwargs={'pk': post.pk}))
        self.assertEqual(post.title, '수정한 제목')
        self.assertEqual(post.text, '수정한 본문')
        self.assertIsNotNone(post.published_date)

    def test_js_test_page_opens(self):
        response = self.client.get(reverse('js_test'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'blog/js_test.html')

    def test_publish_sets_published_date(self):
        post = Post.objects.create(author=self.user, title='임시 글', text='본문')
        self.assertIsNone(post.published_date)

        post.publish()

        post.refresh_from_db()
        self.assertIsNotNone(post.published_date)
        self.assertLessEqual(post.published_date, timezone.now())

    def test_str_returns_title(self):
        post = Post.objects.create(author=self.user, title='문자열 확인', text='본문')
        self.assertEqual(str(post), '문자열 확인')


class ApiSecurityTest(TestCase):
    """2-1 사용자 보안: 토큰 없이는 API를 읽거나 쓸 수 없다."""

    def setUp(self):
        self.user = User.objects.create_user(username='5667_sec', password='test1234')
        self.token = Token.objects.create(user=self.user)

    def test_list_without_token_is_401(self):
        self.assertEqual(APIClient().get(API_URL).status_code, 401)

    def test_post_without_token_is_401(self):
        response = APIClient().post(API_URL, {'title': '5667 무단 게시'}, format='multipart')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(Post.objects.count(), 0)

    def test_wrong_token_is_401(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token wrong')
        self.assertEqual(client.get(API_URL).status_code, 401)

    def test_valid_token_is_200(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)
        self.assertEqual(client.get(API_URL).status_code, 200)


IMAGES_URL = '/api_root/images/'


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class ImageApiTest(TestCase):
    """2-4 이미지 목록, 획득 API."""

    def setUp(self):
        self.user = User.objects.create_user(username='edge5667', password='test1234')
        self.other = User.objects.create_user(username='other', password='test1234')
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Token ' + Token.objects.create(user=self.user).key)

    def make(self, title, when=None, author=None, image=True):
        when = when or timezone.now()
        post = Post(author=author or self.user, title=title, text='본문 ' + title,
                    created_date=when, published_date=when)
        if image:
            from django.core.files.uploadedfile import SimpleUploadedFile
            post.image = SimpleUploadedFile('cap.jpg', make_image_file(size=(320, 240)).read(),
                                            content_type='image/jpeg')
        post.save()
        return post

    def test_list_requires_token(self):
        self.assertEqual(APIClient().get(IMAGES_URL).status_code, 401)

    def test_list_is_paginated_newest_first(self):
        base = timezone.now() - timedelta(hours=1)
        for i in range(12):
            self.make(f'5667 캡처 {i}', base + timedelta(minutes=i), image=False)
        data = self.client.get(IMAGES_URL).json()
        self.assertEqual(data['count'], 12)
        self.assertEqual(len(data['results']), 10)
        self.assertEqual(data['results'][0]['title'], '5667 캡처 11')
        self.assertIsNotNone(data['next'])
        page2 = self.client.get(IMAGES_URL, {'page': 2}).json()
        self.assertEqual(len(page2['results']), 2)

    def test_page_size_param_and_limit(self):
        for i in range(3):
            self.make(f'5667 {i}', image=False)
        self.assertEqual(len(self.client.get(IMAGES_URL, {'size': 2}).json()['results']), 2)
        self.assertEqual(self.client.get(IMAGES_URL, {'size': 999}).json()['count'], 3)

    def test_list_item_fields(self):
        self.make('5667 필드')
        item = self.client.get(IMAGES_URL).json()['results'][0]
        self.assertEqual(set(item), {'id', 'title', 'author_name', 'published_date', 'image'})
        self.assertEqual(item['author_name'], 'edge5667')
        self.assertTrue(item['image'].startswith('http'))

    def test_filter_by_date(self):
        # 정오로 고정하면 자정 직후에는 미래 글(미공개)이 되어 실패했다. 지금보다 조금 전으로 둔다
        today = timezone.localtime() - timedelta(seconds=1)
        self.make('5667 오늘', today)
        self.make('5667 어제', today - timedelta(days=1))
        data = self.client.get(IMAGES_URL, {'date': today.date().isoformat()}).json()
        self.assertEqual([r['title'] for r in data['results']], ['5667 오늘'])

    def test_invalid_date_is_400(self):
        for bad in ('2026-13-01', '20261204', 'today'):
            self.assertEqual(self.client.get(IMAGES_URL, {'date': bad}).status_code, 400)

    def test_filter_by_title_and_author(self):
        self.make('5667 cell phone')
        self.make('5667 person')
        self.make('5667 cell phone', author=self.other)
        q = self.client.get(IMAGES_URL, {'q': 'phone'}).json()
        self.assertEqual(q['count'], 2)
        both = self.client.get(IMAGES_URL, {'q': 'phone', 'author': 'other'}).json()
        self.assertEqual(both['count'], 1)

    def test_unpublished_hidden(self):
        self.make('5667 예약', timezone.now() + timedelta(days=1))
        self.assertEqual(self.client.get(IMAGES_URL).json()['count'], 0)

    def test_retrieve_returns_detail(self):
        post = self.make('5667 상세')
        data = self.client.get(f'{IMAGES_URL}{post.pk}/').json()
        self.assertEqual(data['id'], post.pk)
        self.assertEqual(data['text'], '본문 5667 상세')
        self.assertEqual((data['width'], data['height']), (320, 240))
        self.assertGreater(data['file_size'], 0)

    def test_retrieve_missing_is_404(self):
        self.assertEqual(self.client.get(f'{IMAGES_URL}999/').status_code, 404)

    def test_read_only(self):
        post = self.make('5667 읽기 전용')
        self.assertEqual(self.client.post(IMAGES_URL, {'title': 'x'}).status_code, 405)
        self.assertEqual(self.client.delete(f'{IMAGES_URL}{post.pk}/').status_code, 405)
        self.assertTrue(Post.objects.filter(pk=post.pk).exists())

# ---------------------------------------------------------------------------
# F1 순공 세션

from datetime import datetime  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from .models import StudySession, Segment, merged_seconds  # noqa: E402

KST = ZoneInfo('Asia/Seoul')


def kst(h, m=0, s=0, day=5):
    return datetime(2026, 12, day, h, m, s, tzinfo=KST)


class MergedSecondsTest(TestCase):
    def test_overlap_counted_once(self):
        # 10:00~10:05 와 10:03~10:08 이 겹치면 8분
        self.assertEqual(merged_seconds([(kst(10, 0), kst(10, 5)), (kst(10, 3), kst(10, 8))]), 480)

    def test_separate_and_nested(self):
        iv = [(kst(10, 0), kst(10, 1)), (kst(10, 10), kst(10, 20)), (kst(10, 12), kst(10, 13))]
        self.assertEqual(merged_seconds(iv), 60 + 600)

    def test_empty(self):
        self.assertEqual(merged_seconds([]), 0)


class SessionApiBase(TestCase):
    """세션 API 시험 도우미 (시험 메서드 없음)"""
    def setUp(self):
        self.user = User.objects.create_user('tester5667', password='pw')
        self.other = User.objects.create_user('other5667', password='pw')
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + Token.objects.create(user=self.user).key)

    def start(self, at, **extra):
        res = self.client.post('/api_root/sessions/', {'started_at': at.isoformat(), **extra}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()['id']

    def seg(self, sid, kind, s, e, **extra):
        return self.client.post('/api_root/segments/', {
            'session': sid, 'kind': kind, 'started_at': s.isoformat(), 'ended_at': e.isoformat(), **extra,
        }, format='json')

    def end(self, sid, at):
        return self.client.patch(f'/api_root/sessions/{sid}/', {'ended_at': at.isoformat()}, format='json')



class SessionApiTest(SessionApiBase):
    def test_requires_token(self):
        self.assertEqual(APIClient().get('/api_root/sessions/').status_code, 401)

    def test_t1_seated_without_segments(self):
        # T1: 10분 착석, 차감 없음 -> 순공 10:00
        sid = self.start(kst(10, 0))
        res = self.end(sid, kst(10, 10))
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.json()['seated_sec'], res.json()['net_sec']), (600, 600))

    def test_segments_deducted_and_overlap_once(self):
        # T4와 같은 형태: 5분 중 휴대폰 1분, 졸음이 휴대폰과 30초 겹침
        sid = self.start(kst(10, 0))
        self.assertEqual(self.seg(sid, 'phone', kst(10, 1), kst(10, 2)).status_code, 201)
        self.assertEqual(self.seg(sid, 'drowsy', kst(10, 1, 30), kst(10, 2, 30)).status_code, 201)
        data = self.end(sid, kst(10, 5)).json()
        self.assertEqual(data['seated_sec'], 300)
        self.assertEqual(data['net_sec'], 300 - 90)
        self.assertEqual(data['deducted'], {'phone': 60, 'drowsy': 60, 'away': 0})

    def test_detail_includes_segments(self):
        sid = self.start(kst(10, 0))
        self.seg(sid, 'away', kst(10, 3), kst(10, 3, 40))
        self.end(sid, kst(10, 10))
        data = self.client.get(f'/api_root/sessions/{sid}/').json()
        self.assertEqual(len(data['segments']), 1)
        self.assertEqual(data['segments'][0]['duration_sec'], 40)
        self.assertEqual(data['net_sec'], 560)

    def test_list_includes_timeline(self):
        # 앱 목록의 시간 막대: 구간 종류, 시각, 교정 여부만 보낸다
        sid = self.start(kst(10, 0))
        self.seg(sid, 'phone', kst(10, 1), kst(10, 2))
        self.end(sid, kst(10, 5))
        row = self.client.get('/api_root/sessions/?date=2026-12-05').json()[0]
        self.assertEqual(len(row['timeline']), 1)
        self.assertEqual(set(row['timeline'][0]), {'kind', 'started_at', 'ended_at', 'dismissed'})
        self.assertEqual(row['timeline'][0]['kind'], 'phone')
        self.assertEqual(row['timeline'][0]['started_at'][:19], '2026-12-05T10:01:00')   # 한국 시간

    def test_open_session_counts_until_now(self):
        sid = self.start(timezone.now() - timedelta(minutes=3))
        data = self.client.get(f'/api_root/sessions/{sid}/').json()
        self.assertTrue(data['is_open'])
        self.assertAlmostEqual(data['seated_sec'], 180, delta=5)
        self.assertEqual(len(self.client.get('/api_root/sessions/?open=1').json()), 1)

    def test_dismiss_restores_net_and_sets_corrected_at(self):
        sid = self.start(kst(10, 0))
        seg_id = self.seg(sid, 'phone', kst(10, 1), kst(10, 2)).json()['id']
        self.end(sid, kst(10, 5))
        res = self.client.patch(f'/api_root/segments/{seg_id}/', {'dismissed': True}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.json()['corrected_at'])
        self.assertEqual(self.client.get(f'/api_root/sessions/{sid}/').json()['net_sec'], 300)

    def test_segment_patch_only_dismissed(self):
        sid = self.start(kst(10, 0))
        seg_id = self.seg(sid, 'phone', kst(10, 1), kst(10, 2)).json()['id']
        res = self.client.patch(f'/api_root/segments/{seg_id}/', {'kind': 'drowsy'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_segment_validation(self):
        sid = self.start(kst(10, 0))
        self.assertEqual(self.seg(sid, 'phone', kst(10, 2), kst(10, 1)).status_code, 400)   # 끝 < 시작
        self.assertEqual(self.seg(sid, 'phone', kst(9, 59), kst(10, 1)).status_code, 400)  # 세션 시작 전
        self.end(sid, kst(10, 5))
        self.assertEqual(self.seg(sid, 'phone', kst(10, 4), kst(10, 6)).status_code, 400)  # 세션 끝 뒤
        self.assertEqual(self.seg(sid, 'nap', kst(10, 1), kst(10, 2)).status_code, 400)    # 없는 종류

    def test_session_validation(self):
        sid = self.start(kst(10, 0))
        self.assertEqual(self.end(sid, kst(9, 0)).status_code, 400)
        res = self.client.patch(f'/api_root/sessions/{sid}/', {'started_at': kst(9).isoformat()}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.delete(f'/api_root/sessions/{sid}/').status_code, 405)

    def test_only_own_sessions(self):
        mine = self.start(kst(10, 0))
        theirs = StudySession.objects.create(author=self.other, started_at=kst(11, 0))
        ids = [s['id'] for s in self.client.get('/api_root/sessions/').json()]
        self.assertEqual(ids, [mine])
        self.assertEqual(self.client.get(f'/api_root/sessions/{theirs.id}/').status_code, 404)
        self.assertEqual(self.seg(theirs.id, 'phone', kst(11, 1), kst(11, 2)).status_code, 400)

    def test_date_filter_and_summary(self):
        a = self.start(kst(10, 0, day=5))
        self.end(a, kst(10, 10, day=5))
        self.seg(a, 'phone', kst(10, 1, day=5), kst(10, 2, day=5))
        b = self.start(kst(14, 0, day=5))
        self.end(b, kst(14, 20, day=5))
        c = self.start(kst(9, 0, day=6))
        self.end(c, kst(9, 30, day=6))

        self.assertEqual(len(self.client.get('/api_root/sessions/?date=2026-12-05').json()), 2)
        self.assertEqual(self.client.get('/api_root/sessions/?date=2026-13-01').status_code, 400)
        data = self.client.get('/api_root/sessions/summary/?date=2026-12-05').json()
        self.assertEqual(data['sessions'], 2)
        self.assertEqual(data['seated_sec'], 1800)
        self.assertEqual(data['net_sec'], 1740)
        self.assertEqual(data['deducted']['phone'], 60)

    def test_evidence_must_be_own_post(self):
        sid = self.start(kst(10, 0))
        post = Post.objects.create(author=self.other, title='5667 x', text='t')
        self.assertEqual(self.seg(sid, 'phone', kst(10, 1), kst(10, 2), evidence=post.id).status_code, 400)


# ---------------------------------------------------------------------------
# F2 판정 설정과 캘리브레이션

def boxes(confs, wide=True):
    return [{'conf': c, 'wide': wide} for c in confs]


class ComputeUseConfTest(TestCase):
    def test_percentile_matches_numpy_linear(self):
        # numpy.percentile([1, 2, 3, 4], 10) = 1.3, 95 -> 3.85
        self.assertAlmostEqual(percentile([4, 1, 3, 2], 10), 1.3)
        self.assertAlmostEqual(percentile([4, 1, 3, 2], 95), 3.85)
        self.assertEqual(percentile([0.7], 95), 0.7)

    def test_midpoint_of_pen_top_and_phone_bottom(self):
        # 펜 가로 박스 conf 95퍼센타일과 휴대폰 10퍼센타일의 중간
        ok, use_conf, c_pen, c_use, _ = compute_use_conf(
            boxes([0.30, 0.40, 0.60]) + boxes([0.95], wide=False),   # 세로 박스는 세지 않는다
            boxes([0.80, 0.85, 0.90]))
        self.assertTrue(ok)
        self.assertAlmostEqual(c_pen, 0.58)
        self.assertAlmostEqual(c_use, 0.81)
        self.assertAlmostEqual(use_conf, (0.58 + 0.81) / 2)

    def test_no_pen_wide_box_and_clamp(self):
        # 펜이 가로로 잡히지 않으면 c_pen = 0, 결과는 0.5 아래로 내려가지 않는다
        ok, use_conf, c_pen, _, _ = compute_use_conf([], boxes([0.6, 0.7]))
        self.assertTrue(ok)
        self.assertEqual((c_pen, use_conf), (0.0, 0.5))

    def test_fail_when_no_phone_wide_box(self):
        ok, use_conf, _, _, reason = compute_use_conf(boxes([0.3]), boxes([0.9], wide=False))
        self.assertFalse(ok)
        self.assertIsNone(use_conf)
        self.assertIn('가로 박스', reason)

    def test_fail_when_pen_not_separable(self):
        ok, _, _, _, reason = compute_use_conf(boxes([0.85, 0.9]), boxes([0.7, 0.8]))
        self.assertFalse(ok)
        self.assertIn('구분', reason)


class DetectorConfigApiTest(TestCase):
    URL = '/api_root/config/'

    def setUp(self):
        self.user = User.objects.create_user('tester5667', password='pw')
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + Token.objects.create(user=self.user).key)

    def calibrate(self, **extra):
        body = {'pen': boxes([0.3, 0.5, 0.6]), 'phone': boxes([0.8, 0.85, 0.9]),
                'hist_pen': [0.1] * 144, 'hist_phone': [0.2] * 144,
                'roi': [0.1, 0.0, 0.9, 1.0], 'base_height': 0.7, **extra}
        return self.client.post(self.URL + 'calibrate/', body, format='json')

    def test_requires_token(self):
        self.assertEqual(APIClient().get(self.URL).status_code, 401)

    def test_default_before_calibration(self):
        data = self.client.get(self.URL).json()
        self.assertEqual((data['version'], data['calibrated']), (0, False))
        self.assertAlmostEqual(data['use_conf'], 0.735)
        self.assertIsNone(data['hist_phone'])
        self.assertEqual(data['drowsy_sec'], 60)  # F3 졸음 확정 기본 60초

    def test_calibrate_saves_and_bumps_version(self):
        res = self.calibrate()
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertTrue(data['ok'])
        self.assertEqual((data['version'], data['n_pen'], data['n_phone']), (1, 3, 3))
        self.assertEqual(data['roi'], [0.1, 0.0, 0.9, 1.0])
        self.assertEqual(len(data['hist_phone']), 144)
        self.assertIsNotNone(data['calibrated_at'])
        self.assertEqual(self.calibrate().json()['version'], 2)
        self.assertEqual(self.client.get(self.URL).json()['version'], 2)

    def test_failed_calibration_keeps_config(self):
        self.calibrate()
        res = self.calibrate(pen=boxes([0.95]), phone=boxes([0.8]))
        self.assertEqual(res.status_code, 400)
        self.assertFalse(res.json()['ok'])
        self.assertEqual(self.client.get(self.URL).json()['version'], 1)

    def test_validation(self):
        self.assertEqual(self.calibrate(hist_pen=[0.1] * 10).status_code, 400)
        self.assertEqual(self.calibrate(roi=[0.9, 0, 0.1, 1]).status_code, 400)
        self.assertEqual(self.calibrate(phone=[{'conf': 1.5, 'wide': True}]).status_code, 400)

    def test_calibrate_saves_lie_posture(self):
        """F3 초기 설정의 엎드리기 단계: 엎드린 자세의 박스 높이와 conf를 저장해 Edge에 내려준다."""
        data = self.calibrate(lie_height=0.87, lie_conf=0.36).json()
        self.assertEqual((data['lie_height'], data['lie_conf']), (0.87, 0.36))
        self.assertEqual(self.client.get(self.URL).json()['lie_height'], 0.87)

    def test_config_is_per_user(self):
        self.calibrate()
        other = APIClient()
        other.credentials(HTTP_AUTHORIZATION='Token ' + Token.objects.create(
            user=User.objects.create_user('other5667', password='pw')).key)
        self.assertEqual(other.get(self.URL).json()['version'], 0)
        self.assertEqual(DetectorConfig.objects.count(), 2)


class PhoneSegmentEvidenceTest(SessionApiBase):
    """F2: Edge는 근거 캡처를 게시해 번호를 받고, 휴대폰 구간에 근거로 붙인다."""

    def test_post_api_returns_id_and_segment_shows_image(self):
        sid = self.start(kst(10, 0), config_ver=3)
        post = Post.objects.create(author=self.user, title='5667 phone use', text='conf 0.82')
        res = self.seg(sid, 'phone', kst(10, 1), kst(10, 2), metric=0.82, evidence=post.id)
        self.assertEqual(res.status_code, 201, res.content)
        detail = self.client.get(f'/api_root/sessions/{sid}/').json()
        self.assertEqual(detail['config_ver'], 3)
        seg = detail['segments'][0]
        self.assertEqual((seg['kind'], seg['metric'], seg['evidence']), ('phone', 0.82, post.id))
        self.assertTrue(seg['evidence_image'].startswith('http://testserver/media/'))

    def test_segment_without_evidence(self):
        sid = self.start(kst(10, 0))
        self.seg(sid, 'phone', kst(10, 1), kst(10, 2))
        self.assertIsNone(self.client.get(f'/api_root/sessions/{sid}/').json()['segments'][0]['evidence_image'])
