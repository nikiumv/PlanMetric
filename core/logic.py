import math
import shutil
import subprocess
import threading
from collections import Counter
from pathlib import Path

import ezdxf
from ezdxf import path as ezpath

try:
    from shapely.geometry import LineString, MultiLineString, Polygon
    from shapely.ops import polygonize, unary_union
    HAS_SHAPELY = True
except Exception:
    HAS_SHAPELY = False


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

    # 1. Пробуем системный конвертер (если появится на Linux/Windows)
    exe = (
        shutil.which('dwg2dxf')
        or shutil.which('dwg2dxf.exe')
        or shutil.which('dwgtodxf')
    )
    if exe:
        proc = subprocess.run([exe, '-o', str(dxf), str(dwg)], capture_output=True, text=True)
        if proc.returncode == 0 and dxf.exists():
            return str(dxf)
        proc = subprocess.run([exe, str(dwg), str(dxf)], capture_output=True, text=True)
        if proc.returncode == 0 and dxf.exists():
            return str(dxf)

    # 2. Пробуем Python-библиотеку dwgtodxf
    last_err = 'модуль dwgtodxf не создал файл DXF'
    try:
        import dwgtodxf
        if hasattr(dwgtodxf, 'to_dxf'):
            dwgtodxf.to_dxf(str(dwg), str(dxf))
        elif hasattr(dwgtodxf, 'convert'):
            dwgtodxf.convert(str(dwg), str(dxf))
        elif hasattr(dwgtodxf, 'dwg2dxf'):
            dwgtodxf.dwg2dxf(str(dwg), str(dxf))
        else:
            dwgtodxf.convert_dwg_to_dxf(str(dwg), str(dxf))
    except Exception as exc:
        last_err = str(exc)

    if dxf.exists():
        return str(dxf)

    raise RuntimeError(f'Не удалось конвертировать DWG в DXF: {last_err}. Используйте DXF.')


def read_dxf_safe(path):
    try:
        return ezdxf.readfile(path)
    except Exception:
        doc, _auditor = ezdxf.recover.readfile(path)
        return doc


def flatten_entity_points(entity, sagitta=0.02):
    p = ezpath.make_path(entity)
    return [(v.x, v.y) for v in p.flattening(sagitta)]


def is_geometrically_closed(points, eps=1e-2):
    if len(points) < 3:
        return False
    x0, y0 = points[0]
    x1, y1 = points[-1]
    return math.hypot(x1 - x0, y1 - y0) <= eps


def iter_entities(msp, doc, depth=0, max_depth=4):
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


def layer_lower(entity):
    return (getattr(entity.dxf, 'layer', '0') or '0').lower()


def is_wall_fill_layer(layer):
    l = (layer or '').lower()
    return any(k in l for k in ('wall-patt', 'h-patt', 'patt', 'hatch', 'штрих', 'fill', 'залив'))


def is_room_layer(layer):
    l = (layer or '').lower()
    if any(k in l for k in ('iden', 'tag', 'text', 'mark', 'подпис')):
        return False
    return any(k in l for k in ('area', 'room', 'space', 'flor', 'floor', 'помещ', 'экспликац', 'здан'))


def hatch_polygon(entity):
    try:
        paths = list(ezpath.from_hatch(entity))
    except Exception:
        return None
    pts_list = []
    for p in paths:
        pts = [(v.x, v.y) for v in p.flattening(0.02)]
        if len(pts) >= 3:
            pts_list.append(pts)
    if not pts_list:
        return None
    pts_list.sort(key=lambda pts: abs(polygon_area(pts)), reverse=True)
    try:
        poly = Polygon(pts_list[0], pts_list[1:])
        return poly if poly.is_valid and not poly.is_empty else None
    except Exception:
        return None


def collect_wall_fill_geoms(all_entities):
    if not HAS_SHAPELY:
        return []
    geoms = []
    for e in all_entities:
        if e.dxftype() == 'HATCH' and is_wall_fill_layer(layer_lower(e)):
            poly = hatch_polygon(e)
            if poly:
                geoms.append(poly)
    return geoms


def extract_explicit_room_polys(all_entities, scale):
    """Замкнутые полилинии/штриховки, явно относящиеся к помещениям."""
    if not HAS_SHAPELY:
        return []
    polys = []
    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        if is_wall_fill_layer(layer):
            continue

        pts = None
        kind = None

        if et == 'HATCH' and is_room_layer(layer):
            poly = hatch_polygon(e)
            if poly:
                polys.append((poly, layer, 'Помещение (штриховка)'))
            continue

        if et in ('LWPOLYLINE', 'POLYLINE'):
            if et == 'LWPOLYLINE':
                raw = [(p[0], p[1]) for p in e.get_points('xy')]
                closed = e.closed or is_geometrically_closed(raw)
            else:
                raw = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
                closed = e.is_closed or is_geometrically_closed(raw)
            if closed and len(raw) >= 3:
                pts = raw
                kind = 'Помещение (полилиния)'
        elif et == 'MPOLYGON':
            pts = flatten_entity_points(e, 0.05)
            kind = 'Помещение (полигон)'
        elif et == 'CIRCLE':
            r = e.dxf.radius
            pts = [(e.dxf.center.x + r * math.cos(a), e.dxf.center.y + r * math.sin(a))
                   for a in [i * math.pi / 16 for i in range(32)]]
            kind = 'Помещение (окружность)'
        elif et == 'ELLIPSE':
            pts = flatten_entity_points(e, 0.05)
            kind = 'Помещение (эллипс)'

        if pts and len(pts) >= 3:
            poly = Polygon(pts)
            if poly.is_valid and poly.area > 0:
                polys.append((poly, layer, kind))
    return polys


def collect_lines(all_entities):
    """Собирает все линейные сегменты из LINE/ARC/открытых полилиний."""
    lines = []
    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        pts = None
        if et == 'LINE':
            s, en = e.dxf.start, e.dxf.end
            pts = [(s.x, s.y), (en.x, en.y)]
        elif et == 'ARC':
            try:
                pts = [(v.x, v.y) for v in ezpath.make_path(e).flattening(0.05)]
            except Exception:
                continue
        elif et in ('LWPOLYLINE', 'POLYLINE'):
            try:
                pts = flatten_entity_points(e, 0.05)
            except Exception:
                continue
        if not pts or len(pts) < 2:
            continue
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-9:
                lines.append((LineString([a, b]), layer))
    return lines


def bridge_gaps(line_entries, snap_tol, max_gap):
    """Сшивает близкие концы и замыкает коллинеарные разрывы (двери/окна)."""
    segs = [ls for ls, _ in line_entries]
    if not segs:
        return []

    merged = unary_union(segs)
    if isinstance(merged, LineString):
        parts = [merged]
    elif isinstance(merged, MultiLineString):
        parts = list(merged.geoms)
    else:
        parts = list(getattr(merged, 'geoms', []))

    endpoints = []
    for ls in parts:
        coords = list(ls.coords)
        if len(coords) < 2:
            continue
        p0, p1 = coords[0], coords[-1]
        endpoints.append((p0, p1, ls))
        endpoints.append((p1, p0, ls))

    added = []
    used = set()

    for i, (p, q, ls_i) in enumerate(endpoints):
        if i in used:
            continue
        best = None
        best_d = max_gap
        for j, (p2, q2, ls_j) in enumerate(endpoints):
            if i == j or j in used:
                continue
            d = math.hypot(p2[0] - p[0], p2[1] - p[1])
            if d < 1e-9 or d > best_d:
                continue

            # направление текущего конца (от q к p) и другой линии (от q2 к p2)
            dx1, dy1 = p[0] - q[0], p[1] - q[1]
            dx2, dy2 = p2[0] - q2[0], p2[1] - q2[1]
            l1 = math.hypot(dx1, dy1)
            l2 = math.hypot(dx2, dy2)
            if l1 < 1e-9 or l2 < 1e-9:
                continue

            vx, vy = p2[0] - p[0], p2[1] - p[1]
            lv = math.hypot(vx, vy)

            cos1 = abs((dx1 * vx + dy1 * vy) / (l1 * lv))
            cos2 = abs((dx2 * vx + dy2 * vy) / (l2 * lv))
            if cos1 > 0.96 and cos2 > 0.96:
                best = (j, p2)
                best_d = d

        if best:
            j, p2 = best
            if best_d <= snap_tol:
                continue
            added.append(LineString([p, p2]))
            used.add(i)
            used.add(j)

    return parts + added


def extract_rooms_from_lines(all_entities, scale, wall_fills):
    if not HAS_SHAPELY:
        return [], [{
            'name': 'Помещения',
            'type': 'Контур',
            'layer': '-',
            'reason': 'Для расчёта помещений из линий установите shapely'
        }]

    line_entries = collect_lines(all_entities)
    if not line_entries:
        return [], []

    all_pts = [pt for ls, _ in line_entries for pt in ls.coords]
    minx = min(p[0] for p in all_pts)
    maxx = max(p[0] for p in all_pts)
    miny = min(p[1] for p in all_pts)
    maxy = max(p[1] for p in all_pts)
    diag = math.hypot(maxx - minx, maxy - miny) or 1.0

    snap_tol = diag * 0.0005
    max_gap = diag * 0.08  # ~ширина дверного проёма относительно размера плана

    parts = bridge_gaps(line_entries, snap_tol, max_gap)
    merged = unary_union(parts)

    # Прямой polygonize
    polys = list(polygonize(merged))

    # Если не вышло — пробуем морфологическое замыкание мелких разрывов
    if not polys:
        r = max_gap * 0.45
        try:
            closed = merged.buffer(r, join_style=2, cap_style=2).buffer(-r, join_style=2, cap_style=2)
            polys = list(polygonize(closed))
        except Exception:
            polys = []

    # Сопоставление слоёв для каждого полигона
    rooms = []
    for poly in polys:
        if poly.is_empty or not poly.is_valid:
            continue
        area_m2 = poly.area * scale
        if area_m2 < 0.8:  # отбрасываем мелкие пустоты/стены
            continue

        # Толщина/узость: отбрасываем вытянутые полосы стен
        perim_m = poly.length * math.sqrt(scale)
        min_width_m = (2 * area_m2 / perim_m) if perim_m > 0 else 0
        if min_width_m < 0.45:
            continue

        rp = poly.representative_point()
        if wall_fills and any(g.contains(rp) for g in wall_fills):
            continue

        # Слой по границе
        boundary = poly.exterior
        layers = []
        for ls, lay in line_entries:
            if boundary.intersects(ls):
                layers.append(lay)
        layer_name = Counter(layers).most_common(1)[0][0] if layers else 'Помещения'

        rooms.append((poly, layer_name, 'Помещение (контур стен)'))

    # Убираем вложенные дубли и внешний контур здания, если внутри есть комнаты
    filtered = []
    for i, (p, lay, kind) in enumerate(rooms):
        contains_count = 0
        for j, (p2, _, _) in enumerate(rooms):
            if i != j and p.contains(p2):
                contains_count += 1
        if contains_count >= 2:
            # это общий внешний контур, а не помещение
            continue
        filtered.append((p, lay, kind))

    # Удаляем сильные перекрытия
    final = []
    for p, lay, kind in sorted(filtered, key=lambda x: x[0].area, reverse=True):
        if any(p.intersection(f[0]).area / max(p.area, 1e-9) > 0.5 for f in final):
            continue
        final.append((p, lay, kind))

    return final, []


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

    scale = scale_to_m2(units)
    progress(45)

    wall_fills = collect_wall_fill_geoms(all_entities)

    # 1) Явные помещения (полилинии/штриховки комнатных слоёв)
    explicit = extract_explicit_room_polys(all_entities, scale)
    progress(65)

    # 2) Помещения из линий стен
    line_rooms, issues = extract_rooms_from_lines(all_entities, scale, wall_fills)
    progress(85)

    candidates = explicit + line_rooms

    # Фильтрация и дедупликация
    rooms = []
    for poly, lay, kind in sorted(candidates, key=lambda x: x[0].area, reverse=True):
        if poly.area * scale < 0.8:
            continue
        rp = poly.representative_point()
        if wall_fills and any(g.contains(rp) for g in wall_fills):
            continue
        if any(poly.intersection(r[0]).area / max(poly.area, 1e-9) > 0.5 for r in rooms):
            continue
        rooms.append((poly, lay, kind))

    rows = []
    total_area = 0.0
    for idx, (poly, lay, kind) in enumerate(sorted(rooms, key=lambda x: x[0].area, reverse=True), start=1):
        area_m2 = round(poly.area * scale, 2)
        if area_m2 <= 0:
            continue
        rows.append({
            'name': f'Помещение #{idx}',
            'type': kind,
            'layer': lay,
            'area': area_m2,
        })
        total_area += area_m2

    if not rows:
        issues.append({
            'name': 'Помещения',
            'type': 'Контур',
            'layer': '-',
            'reason': 'Замкнутые контуры помещений не найдены. Проверьте слой помещений или замкнутость стен.'
        })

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