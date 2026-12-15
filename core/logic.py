import math
import shutil
import subprocess
import threading
from collections import Counter
from pathlib import Path

import ezdxf
from ezdxf import path as ezpath


def scale_to_m2(units):
    u = (units or '').strip().lower()
    if u in ('mm', 'миллиметры', 'мм'):
        return 1e-6
    if u in ('cm', 'сантиметры', 'см'):
        return 1e-4
    if u in ('m', 'метры', 'м'):
        return 1.0
    return 1e-6


def polygon_area(points):
    """Формула шнуровки по списку точек (x, y)."""
    if len(points) < 3:
        return 0.0
    s = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def convert_dwg_to_dxf(dwg_path):
    dwg = Path(dwg_path)
    dxf = dwg.with_suffix('.dxf')
    if dxf.exists():
        dxf.unlink()

    exe = shutil.which('dwg2dxf') or shutil.which('dwg2dxf.exe')
    if not exe:
        local = Path(__file__).resolve().parent.parent / 'dwg2dxf.exe'
        if local.exists():
            exe = str(local)
    if not exe:
        raise RuntimeError('Не найден конвертер dwg2dxf (LibreDWG). Используйте DXF.')

    proc = subprocess.run([exe, '-o', str(dxf), str(dwg)], capture_output=True, text=True)
    if proc.returncode != 0 or not dxf.exists():
        raise RuntimeError(f'Ошибка конвертации DWG→DXF: {proc.stderr.strip() or proc.stdout.strip()}')
    return str(dxf)


def read_dxf_safe(path):
    try:
        return ezdxf.readfile(path)
    except Exception:
        doc, _auditor = ezdxf.recover.readfile(path)
        return doc


def flatten_entity_points(entity, sagitta=0.02):
    """Аккуратно разворачивает полилинию/сплайн/дугу в список точек с учётом дуг (bulge)."""
    p = ezpath.make_path(entity)
    return [(v.x, v.y) for v in p.flattening(sagitta)]


def is_geometrically_closed(points, eps=1e-2):
    if len(points) < 3:
        return False
    x0, y0 = points[0]
    x1, y1 = points[-1]
    return math.hypot(x1 - x0, y1 - y0) <= eps


def hatch_area(entity):
    """Площадь штриховки: внешние контуры минус вырезы."""
    outer = 0.0
    holes = 0.0

    try:
        paths = list(ezpath.from_hatch(entity))
    except Exception:
        paths = []

    if paths:
        for idx, p in enumerate(paths):
            pts = [(v.x, v.y) for v in p.flattening(0.02)]
            if len(pts) < 3:
                continue
            a = polygon_area(pts)
            # В ezdxf from_hatch не возвращает флаги напрямую, пробуем сопоставить с entity.paths
            is_outer = True
            if idx < len(entity.paths):
                bp = entity.paths[idx]
                flags = getattr(bp, 'path_type_flags', 0)
                # 1 = external, 16 = outermost
                is_outer = bool(flags & 1 or flags & 16)
            if is_outer:
                outer += a
            else:
                holes += a
        if outer == 0:
            # Если флаги не сработали, считаем самый большой контур внешним
            areas = []
            for p in paths:
                pts = [(v.x, v.y) for v in p.flattening(0.02)]
                if len(pts) >= 3:
                    areas.append(polygon_area(pts))
            if areas:
                outer = max(areas)
                holes = sum(areas) - outer
        return max(outer - holes, 0.0)

    # Резервный вариант: собираем напрямую из boundary paths
    areas = []
    for bp in entity.paths:
        try:
            p = ezpath.make_path(bp)
            pts = [(v.x, v.y) for v in p.flattening(0.02)]
            if len(pts) >= 3:
                areas.append(polygon_area(pts))
        except Exception:
            continue
    if not areas:
        return 0.0
    return max(areas[0] - sum(areas[1:]), 0.0) if len(areas) > 1 else areas[0]


def entity_area(entity, scale):
    etype = entity.dxftype()

    if etype == 'LWPOLYLINE':
        pts_raw = [(p[0], p[1]) for p in entity.get_points('xy')]
        closed = entity.closed or is_geometrically_closed(pts_raw)
        if not closed:
            raise ValueError('Полилиния не замкнута')
        # Если есть дуги (bulge), разворачиваем через ezpath
        has_bulge = any(abs(p[4]) > 1e-9 for p in entity.get_points('xyseb'))
        pts = flatten_entity_points(entity) if has_bulge else pts_raw
        return polygon_area(pts) * scale, 'Полилиния'

    if etype == 'POLYLINE':
        pts_raw = [(v.dxf.location.x, v.dxf.location.y) for v in entity.vertices]
        closed = entity.is_closed or is_geometrically_closed(pts_raw)
        if not closed:
            raise ValueError('Полилиния не замкнута')
        pts = flatten_entity_points(entity)
        return polygon_area(pts) * scale, 'Полилиния'

    if etype == 'CIRCLE':
        r = entity.dxf.radius
        return math.pi * r * r * scale, 'Окружность'

    if etype == 'ELLIPSE':
        a = entity.dxf.major_axis.magnitude
        b = a * entity.dxf.ratio
        return math.pi * a * b * scale, 'Эллипс'

    if etype == 'HATCH':
        return hatch_area(entity) * scale, 'Штриховка'

    if etype == 'SPLINE':
        pts = flatten_entity_points(entity, 0.05)
        if not (getattr(entity, 'closed', False) or is_geometrically_closed(pts, eps=1.0)):
            raise ValueError('Сплайн не замкнут')
        return polygon_area(pts) * scale, 'Сплайн'

    if etype == 'MPOLYGON':
        pts = flatten_entity_points(entity, 0.05)
        if not pts:
            raise ValueError('Пустой контур')
        return polygon_area(pts) * scale, 'Полигон'

    raise ValueError('Неподдерживаемый тип объекта')


def iter_entities(msp, doc, depth=0, max_depth=4):
    """Обходит сущности модели и виртуальные сущности внутри блоков INSERT."""
    for e in msp:
        if e.dxftype() == 'INSERT' and depth < max_depth:
            try:
                for ve in e.virtual_entities():
                    if ve.dxftype() == 'INSERT' and depth + 1 < max_depth:
                        yield from iter_entities([ve], doc, depth + 1, max_depth)
                    else:
                        yield ve
            except Exception:
                continue
        else:
            yield e


def process_drawing(file_path, units, progress_cb=None):
    p = Path(file_path)
    ext = p.suffix.lower()

    def progress(v):
        if progress_cb:
            progress_cb(v)

    progress(5)
    if ext == '.dwg':
        progress(10)
        dxf_path = convert_dwg_to_dxf(file_path)
    elif ext == '.dxf':
        dxf_path = file_path
    else:
        raise RuntimeError('Поддерживаются только DWG и DXF')

    progress(25)
    doc = read_dxf_safe(dxf_path)
    msp = doc.modelspace()
    all_entities = list(iter_entities(msp, doc))
    print('DXF types:', Counter(e.dxftype() for e in all_entities), flush=True)
    print('Layers:', Counter(getattr(e.dxf, 'layer', '0') for e in all_entities), flush=True)

    total = max(len(all_entities), 1)
    scale = scale_to_m2(units)

    rows = []
    issues = []
    total_area = 0.0
    last_progress = 25

    for i, e in enumerate(all_entities):
        etype = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0')
        handle = getattr(e.dxf, 'handle', str(i))

        if etype in ('LWPOLYLINE', 'POLYLINE', 'CIRCLE', 'ELLIPSE', 'HATCH', 'SPLINE', 'MPOLYGON'):
            try:
                area, type_ru = entity_area(e, scale)
                if area > 0:
                    rows.append({
                        'name': f'{type_ru} #{handle}',
                        'type': type_ru,
                        'layer': layer,
                        'area': round(area, 2),
                    })
                    total_area += area
                else:
                    issues.append({
                        'name': f'{etype} #{handle}',
                        'type': etype,
                        'layer': layer,
                        'reason': 'Нулевая площадь',
                    })
            except Exception as exc:
                issues.append({
                    'name': f'{etype} #{handle}',
                    'type': etype,
                    'layer': layer,
                    'reason': str(exc),
                })

        cur = 25 + int(70 * (i + 1) / total)
        if cur != last_progress:
            progress(cur)
            last_progress = cur

    print(f'Результат: rows={len(rows)}, issues={len(issues)}, area={total_area:.2f}', flush=True)
    progress(100)
    return rows, issues, round(total_area, 2)


def start_processing(project_id):
    t = threading.Thread(target=_run_processing, args=(project_id,), daemon=True)
    t.start()


def _run_processing(project_id):
    from django.db import close_old_connections
    from .models import Project

    close_old_connections()
    try:
        project = Project.objects.get(pk=project_id)
        project.status = 'processing'
        project.progress = 1
        project.error = ''
        project.save(update_fields=['status', 'progress', 'error'])

        def cb(v):
            Project.objects.filter(pk=project_id).update(progress=max(0, min(99, int(v))))

        rows, issues, total_area = process_drawing(project.file.path, project.units, cb)

        Project.objects.filter(pk=project_id).update(
            status='completed',
            progress=100,
            area=total_area,
            rows=rows,
            issues=issues,
            error='',
        )
    except Exception as exc:
        Project.objects.filter(pk=project_id).update(
            status='failed',
            progress=100,
            error=str(exc),
        )
    finally:
        close_old_connections()