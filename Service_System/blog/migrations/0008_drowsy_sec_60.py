# F3 졸음 확정 시간 기본값 180초 -> 60초 (실제 카메라 확인을 60초로 했다)
from django.db import migrations, models


def to_60(apps, schema_editor):
    DetectorConfig = apps.get_model('blog', 'DetectorConfig')
    DetectorConfig.objects.filter(drowsy_sec=180).update(drowsy_sec=60)


def to_180(apps, schema_editor):
    DetectorConfig = apps.get_model('blog', 'DetectorConfig')
    DetectorConfig.objects.filter(drowsy_sec=60).update(drowsy_sec=180)


class Migration(migrations.Migration):

    dependencies = [
        ('blog', '0007_detector_config_lie'),
    ]

    operations = [
        migrations.AlterField(
            model_name='detectorconfig',
            name='drowsy_sec',
            field=models.IntegerField(default=60),
        ),
        migrations.RunPython(to_60, to_180),
    ]
