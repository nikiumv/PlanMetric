from django.db import models


class Project(models.Model):
    STATUS_CHOICES = [
        ('queued', 'В очереди'),
        ('processing', 'Обработка'),
        ('completed', 'Завершено'),
        ('failed', 'Ошибка'),
    ]
    MODE_CHOICES = [
        ('rooms', 'Площади помещений'),
        ('wall_hatches', 'Площади штриховок стен'),
    ]

    session_key = models.CharField(max_length=64, db_index=True)
    name = models.CharField(max_length=255)
    file = models.FileField(upload_to='drawings/')
    units = models.CharField(max_length=10, default='mm')
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default='rooms')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='queued')
    progress = models.IntegerField(default=0)
    error = models.TextField(blank=True, default='')

    area = models.FloatField(default=0)
    rows = models.JSONField(default=list)
    issues = models.JSONField(default=list)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']


from django.db import models

# Create your models here.
