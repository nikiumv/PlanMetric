import math
import re
import shutil
import subprocess
import threading
from collections import Counter
from pathlib import Path

import ezdxf
from ezdxf import bbox as ezbbox
from ezdxf import path as ezpath

try:
    from shapely.geometry import LineString, MultiLineString, Point, Polygon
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


def is_geometrically_closed(points, eps=1e-2):
    if len(points) < 3:
        return False
    x0, y0 = points[0]
    x1, y1 = points[-1]
    return math.hypot(x1 - x0, y1 - y0) <= eps


def entity_center_xy(entity):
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

    raise RuntimeError(f'Ошибка конвертации DWG→DXF файла {dwg.name}: {last_err}')


def read_dxf_safe(path):
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        raise RuntimeError(f'DXF-файл пустой или не создан: {p.name}')

    errors = []
    try:
        doc = ezdxf.readfile(str(p))
        return doc, errors
    except Exception as exc:
        errors.append(f'Стандартное чтение DXF не удалось ({exc}), выполняется восстановление')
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


def iter_entities(msp, doc, depth=0, max_depth=5):
    """Обходит все сущности, включая вложенные INSERT и выключенные слои."""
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


def is_wall_fill_layer(layer):
    l = (layer or '').lower()
    return any(k in l for k in ('wall-patt', 'h-patt', 'patt', 'hatch', 'штрих', 'fill', 'залив'))


def is_text_or_id_layer(layer):
    l = (layer or '').lower()
    return any(k in l for k in ('iden', 'tag', 'text', 'mark', 'подпис', 'name', 'num'))


def is_revit_room_layer(layer):
    l = (layer or '').lower()
    if is_wall_fill_layer(layer) or is_text_or_id_layer(layer):
        return False
    return any(k in l for k in (
        'bndy', 'bound', 'room', 'space', 'area', 'flor', 'floor', 'explication', 'помещ'
    ))


def hatch_area_raw(entity):
    """Возвращает (raw_area, error_or_None): внешний контур минус вырезы, по шнуровке."""
    try:
        paths = list(ezpath.from_hatch(entity))
    except Exception as exc:
        return 0.0, f'Битые границы штриховки: {exc}'

    areas = []
    for p in paths:
        pts = [(v.x, v.y) for v in p.flattening(0.02)]
        if len(pts) >= 3:
            areas.append(polygon_area(pts))

    if not areas:
        return 0.0, 'У штриховки нет замкнутых границ'

    areas.sort(reverse=True)
    outer = areas[0]
    holes = sum(areas[1:])
    return max(outer - holes, 0.0), None


def collect_wall_fill_geoms(all_entities):
    geoms = []
    if not HAS_SHAPELY:
        return geoms
    for e in all_entities:
        if e.dxftype() == 'HATCH' and is_wall_fill_layer(getattr(e.dxf, 'layer', '0') or '0'):
            try:
                paths = list(ezpath.from_hatch(e))
                pts_list = []
                for p in paths:
                    pts = [(v.x, v.y) for v in p.flattening(0.02)]
                    if len(pts) >= 3:
                        pts_list.append(pts)
                if pts_list:
                    pts_list.sort(key=lambda pts: abs(polygon_area(pts)), reverse=True)
                    poly = Polygon(pts_list[0], pts_list[1:])
                    if poly.is_valid and not poly.is_empty:
                        geoms.append(poly)
            except Exception:
                continue
    return geoms

def decode_dxf_text(txt):
    """Декодирует \\U+XXXX, \\P и служебные коды MTEXT в обычный текст."""
    if not txt:
        return ''
    t = str(txt)
    # Основное: \U+041A -> К
    t = re.sub(r'\\U\+([0-9A-Fa-f]{4})', lambda m: chr(int(m.group(1), 16)), t)
    # Переносы строк и неразрывные пробелы
    t = t.replace('\\P', ' ').replace('\\~', ' ')
    # Простые управляющие последовательности вроде \fArial|b0; и { }
    t = re.sub(r'\\[A-Za-z][^;]*;', '', t)
    t = t.replace('{', '').replace('}', '')
    return re.sub(r'\s+', ' ', t).strip()
def collect_room_labels(all_entities):
    """Собирает тексты (TEXT/MTEXT/ATTRIB) с декодированием кириллицы."""
    labels = []
    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        try:
            if et == 'TEXT':
                txt = decode_dxf_text(e.dxf.text)
                if txt:
                    labels.append((txt, (e.dxf.insert.x, e.dxf.insert.y), layer))
            elif et == 'MTEXT':
                raw = e.plain_text() if hasattr(e, 'plain_text') else e.text
                txt = decode_dxf_text(raw or e.text)
                if txt:
                    labels.append((txt, (e.dxf.insert.x, e.dxf.insert.y), layer))
            elif et == 'INSERT':
                for att in getattr(e, 'attribs', []):
                    txt = decode_dxf_text(att.dxf.text)
                    if txt:
                        labels.append((txt, (att.dxf.insert.x, att.dxf.insert.y), layer))
        except Exception:
            continue
    return labels


def is_area_value_text(txt):
    t = (txt or '').lower().replace(',', '.')
    return bool(re.search(r'(м2|м²|m2|sq\.?m|s\s*=|\d+\s*[.,]\s*\d+\s*$)', t))


def parse_room_label(text):
    t = re.sub(r'\s+', ' ', str(text).strip())
    if not t:
        return '', ''
    m = re.match(r'^([0-9A-Za-zА-Яа-я][0-9A-Za-zА-Яа-я\-/\.]{0,10})\s+(.+)$', t)
    if m and not is_area_value_text(t):
        return m.group(1), m.group(2).strip()
    return '', t


def get_room_label(poly, labels, idx):
    if not HAS_SHAPELY:
        return str(idx), f'Помещение #{idx}'

    rp = poly.representative_point()
    inside = []
    for txt, (x, y), layer in labels:
        txt = decode_dxf_text(txt)
        if not txt or is_area_value_text(txt):
            continue
        if poly.contains(Point(x, y)):
            priority = 0 if is_text_or_id_layer(layer) else 1
            dist = (x - rp.x) ** 2 + (y - rp.y) ** 2
            inside.append((priority, dist, txt))

    inside.sort()
    chosen = []
    for _p, _d, txt in inside:
        if txt not in chosen:
            chosen.append(txt)
        if len(chosen) >= 2:
            break

    if not chosen:
        return str(idx), f'Помещение #{idx}'

    # Если пришла одна строка вида "7 Коридор" или "Коридор 7"
    if len(chosen) == 1:
        num, name = parse_room_label(chosen[0])
        if num:
            return num, name or f'Помещение #{num}'
        return str(idx), chosen[0]

    num = ''
    name = ''
    for txt in chosen:
        if not num and re.match(r'^[0-9A-Za-zА-Яа-я\-/\.]{1,10}$', txt) and any(ch.isdigit() for ch in txt):
            num = txt
        elif not name:
            name = txt

    if not num and name:
        num, parsed = parse_room_label(name)
        name = parsed or name
    elif not name and num:
        name = f'Помещение #{num}'

    return num or str(idx), name or f'Помещение #{idx}'


def extract_room_polylines(all_entities, scale, length_scale, wall_fills):
    """Поиск замкнутых LWPOLYLINE и POLYLINE на всех слоях + автоопределение слоя Revit."""
    issues = []
    candidates = []

    for e in all_entities:
        et = e.dxftype()
        if et not in ('LWPOLYLINE', 'POLYLINE'):
            continue

        layer = getattr(e.dxf, 'layer', '0') or '0'
        label = entity_label(e, length_scale)

        if is_wall_fill_layer(layer):
            continue

        pts = None
        raw_pts = None

        if et == 'LWPOLYLINE':
            raw_pts = [(p[0], p[1]) for p in e.get_points('xy')]
            if len(raw_pts) < 3:
                continue
            closed = e.closed or is_geometrically_closed(raw_pts)
            if not closed:
                gap = math.hypot(raw_pts[-1][0] - raw_pts[0][0],
                                 raw_pts[-1][1] - raw_pts[0][1]) * length_scale
                if gap <= 0.05:
                    closed = True
                else:
                    issues.append({
                        'name': label,
                        'type': 'LWPOLYLINE',
                        'layer': layer,
                        'reason': f'Полилиния не замкнута: разрыв {gap:.2f} м',
                    })
                    continue
            has_bulge = any(abs(p[4]) > 1e-9 for p in e.get_points('xyseb'))
            pts = flatten_entity_points(e) if has_bulge else raw_pts

        elif et == 'POLYLINE':
            raw_pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
            if len(raw_pts) < 3:
                continue
            closed = e.is_closed or is_geometrically_closed(raw_pts)
            if not closed:
                gap = math.hypot(raw_pts[-1][0] - raw_pts[0][0],
                                 raw_pts[-1][1] - raw_pts[0][1]) * length_scale
                if gap <= 0.05:
                    closed = True
                else:
                    issues.append({
                        'name': label,
                        'type': 'POLYLINE',
                        'layer': layer,
                        'reason': f'Полилиния не замкнута: разрыв {gap:.2f} м',
                    })
                    continue
            pts = flatten_entity_points(e)

        if not pts or len(pts) < 3:
            continue

        raw_area = polygon_area(pts)
        poly = Polygon(pts) if HAS_SHAPELY else None
        if poly is not None and (not poly.is_valid or poly.is_empty):
            issues.append({
                'name': label,
                'type': et,
                'layer': layer,
                'reason': 'Самопересекающийся или некорректный контур полилинии',
            })
            continue

        candidates.append({
            'poly': poly,
            'pts': pts,
            'layer': layer,
            'type': et,
            'handle': getattr(e.dxf, 'handle', ''),
            'raw_area': raw_area,
        })

    # 1) Сначала берём явный слой помещений Revit
    room_candidates = [c for c in candidates if is_revit_room_layer(c['layer'])]

    # 2) Если явного слоя нет — выбираем слой с наибольшей суммой площадей замкнутых полилиний
    if not room_candidates and candidates:
        by_layer = Counter()
        for c in candidates:
            by_layer[c['layer']] += c['raw_area']
        best_layer = by_layer.most_common(1)[0][0]
        room_candidates = [c for c in candidates if c['layer'] == best_layer]

    rooms = []
    for c in room_candidates:
        area_m2 = c['raw_area'] * scale
        if area_m2 < 0.8:
            continue
        if c['poly'] is not None and wall_fills:
            rp = c['poly'].representative_point()
            if any(g.contains(rp) for g in wall_fills):
                continue
        rooms.append(c)

    return rooms, issues


def extract_rooms_from_lines(all_entities, scale, length_scale, wall_fills):
    """Запасной сбор помещений из LINE/ARC (если замкнутых полилиний в DXF нет)."""
    if not HAS_SHAPELY:
        return []
    line_entries = []
    for e in all_entities:
        et = e.dxftype()
        layer = getattr(e.dxf, 'layer', '0') or '0'
        pts = None
        if et == 'LINE':
            pts = [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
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
            if math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) > 1e-9:
                line_entries.append((LineString([pts[i], pts[i + 1]]), layer))

    if not line_entries:
        return []

    all_pts = [pt for ls, _ in line_entries for pt in ls.coords]
    minx, maxx = min(p[0] for p in all_pts), max(p[0] for p in all_pts)
    miny, maxy = min(p[1] for p in all_pts), max(p[1] for p in all_pts)
    diag = math.hypot(maxx - minx, maxy - miny) or 1.0

    merged = unary_union([ls for ls, _ in line_entries])
    if isinstance(merged, LineString):
        parts = [merged]
    elif isinstance(merged, MultiLineString):
        parts = list(merged.geoms)
    else:
        parts = list(getattr(merged, 'geoms', []))

    max_gap = diag * 0.08
    snap_tol = diag * 0.0005
    endpoints = []
    for ls in parts:
        coords = list(ls.coords)
        if len(coords) >= 2:
            endpoints.append((coords[0], coords[-1]))
            endpoints.append((coords[-1], coords[0]))

    added = []
    used = set()
    for i, (p, q) in enumerate(endpoints):
        if i in used:
            continue
        best = None
        best_d = max_gap
        for j, (p2, q2) in enumerate(endpoints):
            if i == j or j in used:
                continue
            d = math.hypot(p2[0] - p[0], p2[1] - p[1])
            if d < 1e-9 or d > best_d:
                continue
            dx1, dy1 = p[0] - q[0], p[1] - q[1]
            dx2, dy2 = p2[0] - q2[0], p2[1] - q2[1]
            l1 = math.hypot(dx1, dy1) or 1e-9
            l2 = math.hypot(dx2, dy2) or 1e-9
            vx, vy = p2[0] - p[0], p2[1] - p[1]
            lv = math.hypot(vx, vy) or 1e-9
            cos1 = abs((dx1 * vx + dy1 * vy) / (l1 * lv))
            cos2 = abs((dx2 * vx + dy2 * vy) / (l2 * lv))
            if cos1 > 0.96 and cos2 > 0.96:
                best = (j, p2)
                best_d = d
        if best:
            j, p2 = best
            if best_d > snap_tol:
                added.append(LineString([p, p2]))
            used.add(i)
            used.add(j)

    merged2 = unary_union(parts + added)
    polys = list(polygonize(merged2))
    if not polys:
        r = max_gap * 0.45
        try:
            closed = merged2.buffer(r, join_style=2, cap_style=2).buffer(-r, join_style=2, cap_style=2)
            polys = list(polygonize(closed))
        except Exception:
            polys = []

    rooms = []
    for poly in polys:
        if poly.is_empty or not poly.is_valid:
            continue
        raw_area = poly.area
        area_m2 = raw_area * scale
        perim_m = poly.length * math.sqrt(scale)
        min_width_m = (2 * area_m2 / perim_m) if perim_m > 0 else 0
        rp = poly.representative_point()
        if wall_fills and any(g.contains(rp) for g in wall_fills):
            continue
        if area_m2 < 0.8 or min_width_m < 0.45:
            continue
        boundary = poly.exterior
        layers = [lay for ls, lay in line_entries if boundary.intersects(ls)]
        layer_name = Counter(layers).most_common(1)[0][0] if layers else 'Помещения'
        rooms.append({
            'poly': poly,
            'pts': list(poly.exterior.coords),
            'layer': layer_name,
            'type': 'Контур стен',
            'handle': '',
            'raw_area': raw_area,
        })

    final = []
    for c in sorted(rooms, key=lambda x: x['raw_area'], reverse=True):
        if any(c['poly'].intersection(f['poly']).area / max(c['poly'].area, 1e-9) > 0.5 for f in final):
            continue
        final.append(c)
    return final


def process_drawing(file_path, units, mode='rooms', progress_cb=None):
    p = Path(file_path)
    ext = p.suffix.lower()
    mode = mode or 'rooms'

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

    layers_info = []
    for layer in doc.layers:
        flags = []
        try:
            if layer.is_off():
                flags.append('off')
            if layer.is_frozen():
                flags.append('frozen')
        except Exception:
            pass
        layers_info.append(layer.dxf.name + ('[' + ','.join(flags) + ']' if flags else ''))

    print('DXF types:', Counter(e.dxftype() for e in all_entities), flush=True)
    print('Layers defined:', layers_info, flush=True)
    print('Entity layers:', Counter(getattr(e.dxf, 'layer', '0') for e in all_entities), flush=True)

    length_scale = scale_length(units)
    scale = scale_to_m2(units)

    issues = [{
        'name': 'Структура DXF',
        'type': 'DXF',
        'layer': '-',
        'reason': err,
    } for err in dxf_errors]

    progress(40)
    rows = []
    total_raw = 0.0

    if mode == 'wall_hatches':
        idx = 0
        for e in all_entities:
            if e.dxftype() != 'HATCH':
                continue
            layer = getattr(e.dxf, 'layer', '0') or '0'
            if not is_wall_fill_layer(layer):
                continue
            raw, err = hatch_area_raw(e)
            if err:
                issues.append({
                    'name': entity_label(e, length_scale),
                    'type': 'Штриховка стены',
                    'layer': layer,
                    'reason': err,
                })
                continue
            if raw <= 0:
                continue
            idx += 1
            raw_m2 = raw * scale
            total_raw += raw_m2
            rows.append({
                'number': str(idx),
                'name': f'Штриховка стены #{idx}',
                'type': 'Штриховка стены',
                'layer': layer,
                'area': round(raw_m2, 2),
            })
    else:
        wall_fills = collect_wall_fill_geoms(all_entities)
        progress(55)

        room_candidates, poly_issues = extract_room_polylines(
            all_entities, scale, length_scale, wall_fills
        )
        issues.extend(poly_issues)

        if not room_candidates:
            room_candidates = extract_rooms_from_lines(
                all_entities, scale, length_scale, wall_fills
            )

        progress(75)
        labels = collect_room_labels(all_entities)

        filtered = []
        for c in sorted(room_candidates, key=lambda x: x['raw_area'], reverse=True):
            poly = c['poly']
            if poly is not None and any(
                poly.intersection(f['poly']).area / max(poly.area, 1e-9) > 0.5
                for f in filtered if f['poly'] is not None
            ):
                continue
            filtered.append(c)

        progress(90)
        for idx, c in enumerate(filtered, start=1):
            raw_m2 = c['raw_area'] * scale
            if raw_m2 <= 0:
                continue
            total_raw += raw_m2
            if c['poly'] is not None:
                number, name = get_room_label(c['poly'], labels, idx)
            else:
                number, name = str(idx), f'Помещение #{idx}'
            rows.append({
                'number': str(number),
                'name': name,
                'type': f"Помещение ({c['type']})",
                'layer': c['layer'],
                'area': round(raw_m2, 2),
            })

        if not rows:
            issues.append({
                'name': 'Помещения',
                'type': 'Контур',
                'layer': '-',
                'reason': 'Замкнутые контуры помещений (LWPOLYLINE/POLYLINE) не найдены. '
                          'Проверьте слой границ помещений Revit и замкнутость контуров.',
            })

    seen = set()
    unique_issues = []
    for it in issues:
        key = (it.get('name'), it.get('type'), it.get('layer'), it.get('reason'))
        if key not in seen:
            seen.add(key)
            unique_issues.append(it)

    total_area = round(total_raw, 2)
    print(f'Режим: {mode}; rows={len(rows)}, issues={len(unique_issues)}, area={total_area:.2f}', flush=True)
    progress(100)
    return rows, unique_issues, total_area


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

        rows, issues, total_area = process_drawing(
            project.file.path,
            project.units,
            getattr(project, 'mode', 'rooms'),
            cb
        )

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