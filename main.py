import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)

port = os.environ.get('PORT', '8000')

os.execv(
    sys.executable,
    [
        sys.executable, '-m', 'gunicorn',
        'planmetric.wsgi:application',
        '--bind', f'0.0.0.0:{port}',
    ],
)