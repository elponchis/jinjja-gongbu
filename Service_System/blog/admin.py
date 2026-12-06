from django.contrib import admin
from .models import Post, StudySession, Segment, DetectorConfig

admin.site.register(Post)
admin.site.register(StudySession)
admin.site.register(Segment)
admin.site.register(DetectorConfig)
