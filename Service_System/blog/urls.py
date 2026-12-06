from django.urls import path, include
from rest_framework import routers
from . import views

router = routers.DefaultRouter()
router.register('Post', views.IntruderImage)
router.register('images', views.ImageViewSet, basename='image')  # 2-4 이미지 목록, 획득
router.register('sessions', views.SessionViewSet, basename='session')  # F1 순공 세션
router.register('segments', views.SegmentViewSet, basename='segment')  # F1 차감 구간
router.register('config', views.DetectorConfigViewSet, basename='config')  # F2 판정 설정, 캘리브레이션

urlpatterns = [
    path('', views.post_list, name='post_list'),
    path('author/<path:username>/', views.author_posts, name='author_posts'),
    path('post/<int:pk>/', views.post_detail, name='post_detail'),
    path('post/new/', views.post_new, name='post_new'),
    path('post/<int:pk>/edit/', views.post_edit, name='post_edit'),
    path('js_test/', views.js_test, name='js_test'),
    path('api_root/', include(router.urls)),
]