import io

from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import ensure_csrf_cookie
from openpyxl import Workbook

from .logic import start_processing
from .models import Project


def _session_key(request):
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def _page(request, template):
    return render(request, template)


@ensure_csrf_cookie
def index(request):
    return _page(request, 'index.html')


@ensure_csrf_cookie
def upload_page(request):
    return _page(request, 'upload.html')


@ensure_csrf_cookie
def processing_page(request):
    return _page(request, 'processing.html')


@ensure_csrf_cookie
def results_page(request):
    return _page(request, 'results.html')


@ensure_csrf_cookie
def check_page(request):
    return _page(request, 'check.html')


@ensure_csrf_cookie
def library_page(request):
    return _page(request, 'library.html')


@ensure_csrf_cookie
def projects_page(request):
    return _page(request, 'projects.html')


def health(request):
    return HttpResponse("ok")


def _project_to_dict(p, full=False):
    data = {
        'id': p.id,
        'name': p.name,
        'mode': getattr(p, 'mode', 'rooms'),
        'status': p.status,
        'progress': p.progress,
        'error': p.error,
        'area': p.area,
        'created_at': p.created_at.isoformat(),
        'rows_count': len(p.rows or []),
        'issues_count': len(p.issues or []),
    }
    if full:
        data.update({
            'units': p.units,
            'rows': p.rows or [],
            'issues': p.issues or [],
        })
    return data


def api_projects(request):
    session_key = _session_key(request)

    if request.method == 'GET':
        qs = Project.objects.filter(session_key=session_key)
        return JsonResponse(
            {'projects': [_project_to_dict(p) for p in qs]},
            json_dumps_params={'ensure_ascii': False}
        )

    if request.method == 'POST':
        uploaded = request.FILES.get('file')
        units = request.POST.get('units', 'mm')
        mode = request.POST.get('mode', 'rooms')
        if mode not in ('rooms', 'wall_hatches'):
            mode = 'rooms'

        if not uploaded:
            return JsonResponse({'error': 'Файл не передан'}, status=400)

        if uploaded.size > 50 * 1024 * 1024:
            return JsonResponse({'error': 'Файл слишком большой (макс. 50 МБ)'}, status=400)

        name_lower = uploaded.name.lower()
        if not (name_lower.endswith('.dwg') or name_lower.endswith('.dxf')):
            return JsonResponse({'error': 'Допустимы только файлы DWG и DXF'}, status=400)

        head = uploaded.read(2048)
        uploaded.seek(0)
        if name_lower.endswith('.dwg'):
            if not (head.startswith(b'AC10') or head.startswith(b'AC1.')):
                return JsonResponse({'error': 'Файл не похож на настоящий DWG'}, status=400)
        else:
            if b'SECTION' not in head and b'AutoCAD Binary DXF' not in head and not head.lstrip().startswith(b'0'):
                return JsonResponse({'error': 'Файл не похож на настоящий DXF'}, status=400)

        units_map = {
            'mm': 'mm', 'Миллиметры': 'mm',
            'cm': 'cm', 'Сантиметры': 'cm',
            'm': 'm', 'Метры': 'm',
        }
        units = units_map.get(units, 'mm')

        project = Project.objects.create(
            session_key=session_key,
            name=uploaded.name,
            file=uploaded,
            units=units,
            mode=mode,
            status='queued',
            progress=0,
        )
        start_processing(project.id)

        return JsonResponse({
            'id': project.id,
            'status': project.status,
            'progress': project.progress,
            'name': project.name,
            'mode': project.mode,
        }, status=201)

    return JsonResponse({'error': 'Метод не поддерживается'}, status=405)


def api_project_detail(request, pk):
    session_key = _session_key(request)
    project = get_object_or_404(Project, pk=pk, session_key=session_key)

    if request.method == 'GET':
        return JsonResponse(_project_to_dict(project, full=True), json_dumps_params={'ensure_ascii': False})

    if request.method == 'DELETE':
        try:
            project.file.delete(save=False)
        except Exception:
            pass
        project.delete()
        return JsonResponse({'ok': True})

    return JsonResponse({'error': 'Метод не поддерживается'}, status=405)


def api_project_export(request, pk):
    session_key = _session_key(request)
    project = get_object_or_404(Project, pk=pk, session_key=session_key)

    wb = Workbook()
    ws = wb.active
    ws.title = 'Экспликация'
    ws.append(['Номер', 'Наименование', 'Тип объекта', 'Слой', 'Площадь, м²'])

    rows = project.rows or []
    for i, row in enumerate(rows, start=1):
        ws.append([
            row.get('number') or i,
            row.get('name', ''),
            row.get('type', ''),
            row.get('layer', ''),
            row.get('area', 0),
        ])

    ws.append(['', 'Итого', '', '', project.area])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="explication_{project.pk}.xlsx"'
    return response