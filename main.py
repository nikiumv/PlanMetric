import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def run_manage(command):
    subprocess.run(
        [sys.executable, 'manage.py'] + command,
        cwd=str(BASE_DIR),
        check=False,
    )


if __name__ == '__main__':
    os.chdir(BASE_DIR)

    # На всякий случай применяем миграции и собираем статику при старте
    run_manage(['migrate', '--noinput'])
    run_manage(['collectstatic', '--noinput'])

    port = os.environ.get('PORT', '8000')

    # Запускаем gunicorn через текущий Python (надёжнее, чем искать в PATH)
    os.execv(
        sys.executable,
        [
            sys.executable, '-m', 'gunicorn',
            'planmetric.wsgi:application',
            '--bind', f'0.0.0.0:{port}',
            '--workers', '2',
            '--timeout', '120',
        ],
    )