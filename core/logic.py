import math
import shutil
import subprocess
import threading
from collections import Counter
from pathlib import Path

import ezdxf
from ezdxf import bbox as ezbbox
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


def scale_length(units):
    u = (units or '').strip().lower()
    if u in ('mm', 'миллиметры', 'мм'):
        return 0.001
    if u in ('cm', 'сантиметры', 'см'):
        return 0.01
    if u in ('m', 'метры', 'м'):
        return 1.0
    return 0.001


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


def entity_center_xy(entity):
    """Возвращает (x, y) центра bbox или первой точки для сообщения об ошибке."""
    try:
        ext = ezbbox.extents([entity], fast=True)
        if ext.has_data:
            return ((ext.extmin.x + ext.extmax.x) / 2.0,
                    (ext.extmin.y + ext.extmax.y) / 2.0)
    except Exception:
        pass
    try:
        if entity.dxftype() == 'LINE':
            return (entity.dxf.start.x, entity.dxf.start.y)
        if entity.dxftype() == 'CIRCLE':
            return (entity.dxf.center.x, entity.dxf.center.y)
        if entity.dxftype() == 'LWPOLYLINE':
            pts = list(entity.get_points('xy'))
            if pts:
                return pts[0][0], pts[0][1]
    except Exception:
        pass
    return None


def fmt_xy(xy, length_scale):
    if not xy:
        return ''
    x, y = xy[0] * length_scale, xy[1] * length_scale
    return f' (X: {x:.2f}, Y: {y:.2f})'


def entity_label(entity, length_scale, prefix=''):
    handle = getattr(entity.dxf, 'handle', '')
    xy = entity_center_xy(entity)
    h = f'{prefix}Handle #{handle}' if handle else f'{prefix}{entity.dxftype()}'
    return h + fmt_xy(xy, length_scale)


def convert_dwg_to_dxf(dwg_path):
    dwg = Path(dwg_path)
    if not dwg.exists():
        raise RuntimeError(f'Файл не найден: {dwg.name}')
    if dwg.stat().st_size == 0:
        raise RuntimeError(f'Файл пустой: {dwg.name}')

    dxf = dwg.with_suffix('.dxf')
    if dxf.exists():
        dxf.unlink()

    base_dir = Path(__file__).resolve().parent.parent
    candidates = [
        shutil.which('dwg2dxf'),
        shutil.which('dwg2dxf.exe'),
        shutil.which('dwgtodxf'),
        str(base_dir / 'dwg2dxf.exe'),
        str(base_dir / 'dwg2dxf'),
        str(base_dir / 'bin' / 'dwg2dxf'),
    ]
    exe = next((c for c in candidates if c and Path(c).exists()), None)

    if exe:
        for args in ([exe, '-o', str(dxf), str(dwg)], [exe, str(dwg), str(dxf)]):
            proc = subprocess.run(args, capture_output=True, text=True)
            if proc.returncode == 0 and dxf.exists():
                return str(dxf)

    last_err = 'внешний конвертер dwg2dxf не найден'
    try:
        import dwgtodxf
        if hasattr(dwgtodxf, 'to_dxf'):
            dwgtodxf.to_dxf(str(dwg), str(dxf))
        elif hasattr(dwgtodxf, 'convert'):
            dwgtodxf.convert(str(dwg), str(dxf))
        else:
            dwgtodxf.convert_dwg_to_dxf(str(dwg), str(dxf))
    except Exception as exc:
        last_err = str(exc)

    if dxf.exists() and dxf.stat().st_size > 0:
        return str(dxf)

    raise RuntimeError(
        f'Ошибка конвертации DWG→DXF файла {dwg.name}: {last_err}'
    )


def read_dxf_safe(path):
    """Возвращает (doc, список_ошибок_структуры_DXF)."""
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        raise RuntimeError(f'DXF-файл пустой или не создан: {p.name}')

    errors = []
    try:
        doc = ezdxf.readfile(str(p))
        return doc, errors
    except Exception as exc:
        errors.append(f'Стандартное чтение DXF не удалось ({exc}), выполняется восстановление через ezdxf.recover')
        try:
            doc, auditor = ezdxf.recover.readfile(str(p))
            if getattr(auditor, 'has_errors', False):
                for e in getattr(auditor, 'errors', [])[:10]:
                    errors.append(f'Ошибка структуры DXF: {e}')
            return doc, errors
        except Exception as exc2:
            raise RuntimeError(f'Не удалось прочитать DXF-файл {p.name}: {exc2}')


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
    except Exception as exc:
        return None, f'Битые границы штриховки: {exc}'
    pts_list = []
    for p in paths:
        pts = [(v.x, v.y) for v in p.flattening(0.02)]
        if len(pts) >= 3:
            pts_list.append(pts)
    if not pts_list:
        return None, 'У штриховки нет замкнутых границ'
    pts_list.sort(key=lambda pts: abs(polygon_area(pts)), reverse=True)
    try:
        poly = Polygon(pts_list[0], pts_list[1:])
        if not poly.is_valid or poly.is_empty:
            return None, 'Некорректный/самопересекающийся контур штриховки'
        return poly, None
    except Exception as exc:
        return None, f'Ошибка построения полигона штриховки: {exc}'


def collect_wall_fill_geoms(all_entities):
    geoms = []
    if not HAS_SHAPELY:
        return geoms
    for e in all_entities:
        if e.dxftype() == 'HATCH' and is_wall_fill_layer(layer_lower(e)):
            poly, _err = hatch_polygon(e)
            if poly:
                geoms.append(poly)
    return geoms


def check_spline_entity(entity, scale, length_scale):
    """Пытается восстановить/посчитать сплайн. Возвращает (area, issue_or_None)."""
    label = entity_label(entity, length_scale)
    layer = getattr(entity.dxf, 'layer', '0') or '0'

    # 1. Попытка стандартного разворота
    try:
        pts = flatten_entity_points(entity, 0.05)
        if len(pts) >= 3 and (getattr(entity, 'closed', False) or is_geometrically_closed(pts, eps=1.0)):
            area = polygon_area(pts) * scale
            return area, {
                'name': label,
                'type': 'Сплайн (восстановлен)',
                'layer': layer,
                'reason': 'Сплайн был разомкнут/повреждён; площадь посчитана по уплощённому контуру'
            }
        return 0.0, {
            'name': label,
            'type': 'Сплайн',
            'layer': layer,
            'reason': 'Сплайн не замкнут: концы не совпадают'
        }
    except Exception as exc:
        pass

    # 2. Запасной ремонт по контрольным/аппроксимирующим точкам
    try:
        pts = []
        for attr in ('fit_points', 'control_points'):
            raw = getattr(entity, attr, None)
            if raw:
                pts = [(p[0], p[1]) for p in raw if len(p) >= 2]
                if len(pts) >= 3:
                    break
        if len(pts) >= 3:
            area = polygon_area(pts) * scale
            return area, {
                'name': label,
                'type': 'Сплайн (запасной расчёт)',
                'layer': layer,
                'reason': 'Битый сплайн: применён запасной расчёт площади по контрольным точкам'
            }
    except Exception:
        pass

    return 0.0, {
        'name': label,
        'type': 'Сплайн',
        'layer': layer,
        'reason': 'Битый сплайн: не удалось развернуть геометрию и восстановить контур'
    }


def extract_explicit_rooms_and_issues(all_entities, scale, length_scale):
    rooms = []
    issues = []

    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        label = entity_label(e, length_scale)

        if is_wall_fill_layer(layer):
            # Штриховки стен не считаем помещениями, но проверим на битость
            if et == 'HATCH':
                _poly, err = hatch_polygon(e)
                if err:
                    issues.append({
                        'name': label,
                        'type': 'Штриховка (стена)',
                        'layer': layer,
                        'reason': err,
                    })
            continue

        if et == 'HATCH':
            poly, err = hatch_polygon(e)
            if err:
                issues.append({
                    'name': label,
                    'type': 'Штриховка',
                    'layer': layer,
                    'reason': err,
                })
            elif poly and is_room_layer(layer):
                rooms.append((poly, layer, 'Помещение (штриховка)'))
            continue

        if et in ('LWPOLYLINE', 'POLYLINE'):
            if et == 'LWPOLYLINE':
                raw = [(p[0], p[1]) for p in e.get_points('xy')]
                closed = e.closed or is_geometrically_closed(raw)
                if not closed and len(raw) >= 2:
                    gap = math.hypot(raw[-1][0] - raw[0][0], raw[-1][1] - raw[0][1]) * length_scale
                    if gap <= 0.05:
                        closed = True
                        raw.append(raw[0])
                    else:
                        issues.append({
                            'name': label,
                            'type': 'Полилиния',
                            'layer': layer,
                            'reason': f'Полилиния не замкнута: разрыв {gap:.2f} м между началом и концом',
                        })
                        continue
                if closed and len(raw) >= 3:
                    poly = Polygon(raw)
                    if not poly.is_valid:
                        issues.append({
                            'name': label,
                            'type': 'Полилиния',
                            'layer': layer,
                            'reason': 'Самопересекающийся или некорректный контур полилинии',
                        })
                    elif poly.area * scale > 0:
                        kind = 'Помещение (полилиния)' if is_room_layer(layer) else 'Контур (полилиния)'
                        rooms.append((poly, layer, kind))
            else:
                raw = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
                closed = e.is_closed or is_geometrically_closed(raw)
                if not closed:
                    issues.append({
                        'name': label,
                        'type': 'Полилиния (3D/2D)',
                        'layer': layer,
                        'reason': 'Полилиния не замкнута',
                    })
                elif len(raw) >= 3:
                    poly = Polygon(raw)
                    if poly.is_valid:
                        rooms.append((poly, layer, 'Контур (полилиния)'))

        elif et == 'MPOLYGON':
            try:
                pts = flatten_entity_points(e, 0.05)
                if len(pts) >= 3:
                    poly = Polygon(pts)
                    if poly.is_valid:
                        rooms.append((poly, layer, 'Помещение (полигон)'))
                    else:
                        issues.append({
                            'name': label,
                            'type': 'Полигон',
                            'layer': layer,
                            'reason': 'Некорректный полигон',
                        })
            except Exception as exc:
                issues.append({
                    'name': label,
                    'type': 'Полигон',
                    'layer': layer,
                    'reason': f'Ошибка чтения полигона: {exc}',
                })

        elif et == 'CIRCLE':
            try:
                r = e.dxf.radius
                cx, cy = e.dxf.center.x, e.dxf.center.y
                pts = [(cx + r * math.cos(a), cy + r * math.sin(a))
                       for a in [i * math.pi / 16 for i in range(32)]]
                poly = Polygon(pts)
                if r <= 0:
                    issues.append({
                        'name': label,
                        'type': 'Окружность',
                        'layer': layer,
                        'reason': 'Нулевой радиус окружности',
                    })
                else:
                    rooms.append((poly, layer, 'Окружность'))
            except Exception as exc:
                issues.append({
                    'name': label,
                    'type': 'Окружность',
                    'layer': layer,
                    'reason': f'Ошибка чтения окружности: {exc}',
                })

        elif et == 'ELLIPSE':
            try:
                pts = flatten_entity_points(e, 0.05)
                if len(pts) >= 3:
                    poly = Polygon(pts)
                    if poly.is_valid:
                        rooms.append((poly, layer, 'Эллипс'))
                    else:
                        issues.append({
                            'name': label,
                            'type': 'Эллипс',
                            'layer': layer,
                            'reason': 'Некорректный эллипс',
                        })
            except Exception as exc:
                issues.append({
                    'name': label,
                    'type': 'Эллипс',
                    'layer': layer,
                    'reason': f'Ошибка чтения эллипса: {exc}',
                })

        elif et == 'SPLINE':
            area, issue = check_spline_entity(e, scale, length_scale)
            if issue:
                issues.append(issue)
            if area > 0:
                try:
                    pts = flatten_entity_points(e, 0.05)
                    if len(pts) >= 3:
                        poly = Polygon(pts)
                        if poly.is_valid:
                            rooms.append((poly, layer, 'Сплайн'))
                except Exception:
                    pass

        elif et in ('REGION', '3DSOLID', 'SURFACE', 'BODY', 'WIPEOUT'):
            issues.append({
                'name': label,
                'type': et,
                'layer': layer,
                'reason': 'Неподдерживаемый тип объекта (площадь не рассчитана)',
            })

    return rooms, issues


def collect_lines(all_entities):
    lines = []
    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        handle = getattr(e.dxf, 'handle', '')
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
                lines.append((LineString([a, b]), layer, handle))
    return lines


def bridge_gaps(line_entries, snap_tol, max_gap, length_scale):
    segs = [ls for ls, _, _ in line_entries]
    if not segs:
        return [], []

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
    gap_issues = []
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
                used.add(i)
                used.add(j)
                continue
            added.append(LineString([p, p2]))
            mid_x = (p[0] + p2[0]) / 2.0
            mid_y = (p[1] + p2[1]) / 2.0
            gap_issues.append({
                'name': f'Разрыв контура · (X: {mid_x * length_scale:.2f}, Y: {mid_y * length_scale:.2f})',
                'type': 'Контур стен',
                'layer': '-',
                'reason': f'Зазор {best_d * length_scale:.2f} м сшит автоматически',
            })
            used.add(i)
            used.add(j)

    # Оставшиеся незамкнутые концы
    for i, (p, q, _ls) in enumerate(endpoints):
        if i in used:
            continue
        gap_issues.append({
            'name': f'Свободный конец · (X: {p[0] * length_scale:.2f}, Y: {p[1] * length_scale:.2f})',
            'type': 'Контур стен',
            'layer': '-',
            'reason': 'Незамкнутый контур: свободный конец линии/дуги (возможно, проём)',
        })

    return parts + added, gap_issues


def extract_rooms_from_lines(all_entities, scale, length_scale, wall_fills):
    issues = []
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

    all_pts = [pt for ls, _, _ in line_entries for pt in ls.coords]
    minx = min(p[0] for p in all_pts)
    maxx = max(p[0] for p in all_pts)
    miny = min(p[1] for p in all_pts)
    maxy = max(p[1] for p in all_pts)
    diag = math.hypot(maxx - minx, maxy - miny) or 1.0

    snap_tol = diag * 0.0005
    max_gap = diag * 0.08

    parts, gap_issues = bridge_gaps(line_entries, snap_tol, max_gap, length_scale)
    issues.extend(gap_issues[:30])  # не заваливать сотнями однотипных

    merged = unary_union(parts)
    polys = list(polygonize(merged))

    if not polys:
        r = max_gap * 0.45
        try:
            closed = merged.buffer(r, join_style=2, cap_style=2).buffer(-r, join_style=2, cap_style=2)
            polys = list(polygonize(closed))
        except Exception:
            polys = []

    rooms = []
    rejected = []

    for poly in polys:
        if poly.is_empty or not poly.is_valid:
            continue
        area_m2 = poly.area * scale
        perim_m = poly.length * math.sqrt(scale)
        min_width_m = (2 * area_m2 / perim_m) if perim_m > 0 else 0

        rp = poly.representative_point()
        if wall_fills and any(g.contains(rp) for g in wall_fills):
            continue

        cx, cy = rp.x * length_scale, rp.y * length_scale

        if area_m2 < 0.8:
            rejected.append({
                'name': f'Контур · (X: {cx:.2f}, Y: {cy:.2f})',
                'type': 'Контур',
                'layer': '-',
                'reason': f'Отброшен: слишком малая площадь {area_m2:.2f} м² (возможно, пустота/проём)',
            })
            continue

        if min_width_m < 0.45:
            rejected.append({
                'name': f'Контур · (X: {cx:.2f}, Y: {cy:.2f})',
                'type': 'Контур',
                'layer': '-',
                'reason': f'Отброшен: слишком узкий контур (ширина ~{min_width_m:.2f} м, площадь {area_m2:.2f} м²)',
            })
            continue

        boundary = poly.exterior
        layers = []
        for ls, lay, _h in line_entries:
            if boundary.intersects(ls):
                layers.append(lay)
        layer_name = Counter(layers).most_common(1)[0][0] if layers else 'Помещения'
        rooms.append((poly, layer_name, 'Помещение (контур стен)'))

    # Вложенные дубли / внешний контур
    filtered = []
    for i, (p, lay, kind) in enumerate(rooms):
        contains_count = sum(1 for j, (p2, _, _) in enumerate(rooms) if i != j and p.contains(p2))
        if contains_count >= 2:
            continue
        filtered.append((p, lay, kind))

    final = []
    for p, lay, kind in sorted(filtered, key=lambda x: x[0].area, reverse=True):
        if any(p.intersection(f[0]).area / max(p.area, 1e-9) > 0.5 for f in final):
            continue
        final.append((p, lay, kind))

    issues.extend(rejected[:30])
    return final, issues


def process_drawing(file_path, units, progress_cb=None):
    p = Path(file_path)
    ext = p.suffix.lower()

    def progress(v):
        if progress_cb:
            progress_cb(v)

    if not p.exists() or p.stat().st_size == 0:
        raise RuntimeError(f'Файл {p.name} пустой или не найден')

    progress(5)
    if ext == '.dwg':
        progress(10)
        dxf_path = convert_dwg_to_dxf(file_path)
    elif ext == '.dxf':
        dxf_path = file_path
    else:
        raise RuntimeError(f'Файл {p.name}: поддерживаются только DWG и DXF')

    progress(25)
    doc, dxf_errors = read_dxf_safe(dxf_path)
    msp = doc.modelspace()
    all_entities = list(iter_entities(msp, doc))

    print('DXF types:', Counter(e.dxftype() for e in all_entities), flush=True)
    print('Layers:', Counter(getattr(e.dxf, 'layer', '0') for e in all_entities), flush=True)

    length_scale = scale_length(units)
    scale = scale_to_m2(units)

    issues = [{
        'name': 'Структура DXF',
        'type': 'DXF',
        'layer': '-',
        'reason': err,
    } for err in dxf_errors]

    progress(45)
    wall_fills = collect_wall_fill_geoms(all_entities)

    explicit_rooms, explicit_issues = extract_explicit_rooms_and_issues(all_entities, scale, length_scale)
    issues.extend(explicit_issues)
    progress(65)

    line_rooms, line_issues = extract_rooms_from_lines(all_entities, scale, length_scale, wall_fills)
    issues.extend(line_issues)
    progress(85)

    candidates = explicit_rooms + line_rooms
    rooms = []
    for poly, lay, kind in sorted(candidates, key=lambda x: x[0].area, reverse=True):
        area_m2 = poly.area * scale
        if area_m2 < 0.8:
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
        rp = poly.representative_point()
        rows.append({
            'name': f'Помещение #{idx} (X: {rp.x * length_scale:.1f}, Y: {rp.y * length_scale:.1f})',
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
            'reason': 'Замкнутые контуры помещений не найдены. Проверьте слой помещений и замкнутость стен.'
        })

    # Уникализация проблем
    seen = set()
    unique_issues = []
    for it in issues:
        key = (it.get('name'), it.get('type'), it.get('layer'), it.get('reason'))
        if key not in seen:
            seen.add(key)
            unique_issues.append(it)

    print(f'Результат: rows={len(rows)}, issues={len(unique_issues)}, area={total_area:.2f}', flush=True)
    progress(100)
    return rows, unique_issues, round(total_area, 2)


def start_processing(project_id):
    t = threading.Thread(target=_run_processing, args=(project_id,), daemon=True)
    t.start()


def _run_processing(project_id):
    from django.db import close_old_connections
    from .models import Project

    close_old_connections()
    project = None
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
        msg = str(exc)
        if project is not None and project.name and project.name not in msg:
            msg = f'Файл {project.name}: {msg}'
        Project.objects.filter(pk=project_id).update(
            status='failed',
            progress=100,
            error=msg,
        )
    finally:
        close_old_connections()