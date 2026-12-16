import os
from pathlib import Path

from django.core.management import call_command
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'planmetric.settings')

application = get_wsgi_application()

# Автоматическая подготовка БД и статики при старте на хостинге
try:
    from django.conf import settings

    Path(settings.STATIC_ROOT).mkdir(parents=True, exist_ok=True)
    call_command('migrate', interactive=False, verbosity=0)
    call_command('collectstatic', interactive=False, verbosity=0)
except Exception as exc:
    print('WSGI startup init error:', exc, flush=True)