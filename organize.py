import shutil
from pathlib import Path

root = Path(__file__).parent
(root / 'templates').mkdir(exist_ok=True)
(root / 'static' / 'css').mkdir(parents=True, exist_ok=True)
(root / 'static' / 'js').mkdir(parents=True, exist_ok=True)

if (root / 'assets').exists() and not (root / 'static' / 'assets').exists():
    shutil.copytree(root / 'assets', root / 'static' / 'assets')

if (root / 'style.css').exists():
    css = (root / 'style.css').read_text(encoding='utf-8').replace('assets/', '/static/assets/')
    (root / 'static' / 'css' / 'style.css').write_text(css, encoding='utf-8')

if (root / 'main.js').exists():
    js = (root / 'main.js').read_text(encoding='utf-8').replace('assets/', '/static/assets/')
    (root / 'static' / 'js' / 'main.js').write_text(js, encoding='utf-8')

pages = ['index', 'upload', 'processing', 'results', 'check', 'library', 'projects']
for name in pages:
    f = root / f'{name}.html'
    if not f.exists():
        continue
    html = f.read_text(encoding='utf-8')
    if '{% load static %}' not in html:
        html = '{% load static %}\n' + html
    html = html.replace('href="style.css', 'href="{% static \'css/style.css\' %}')
    html = html.replace('src="main.js', 'src="{% static \'js/main.js\' %}')
    html = html.replace('assets/', '/static/assets/')
    if 'csrf-token' not in html and '</head>' in html:
        html = html.replace('</head>', '<meta name="csrf-token" content="{{ csrf_token }}">\n</head>')
    (root / 'templates' / f'{name}.html').write_text(html, encoding='utf-8')

print('Готово: templates и static подготовлены')