"""Check deposited Bambu G-code centerlines against named plate regions."""
from collections import Counter
import fnmatch
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .project import MODEL_SETTINGS, metadata


WORD = re.compile(r'([A-Z])([+-]?(?:\d+(?:\.\d*)?|\.\d+))')
OBJECT_BEGIN = '; start printing object, unique label id:'


def intersections(start, stop, lower, upper):
    """Return the parameter interval of a segment inside an axis-aligned box."""
    enter, leave = 0.0, 1.0
    for first, last, low, high in zip(start, stop, lower, upper):
        delta = last - first
        if delta == 0:
            if not low <= first <= high:
                return None
            continue
        a, b = sorted(((low - first) / delta, (high - first) / delta))
        enter = max(enter, a)
        leave = min(leave, b)
        if enter > leave:
            return None
    return enter, leave


def polygon_hit(start, stop, polygon):
    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        delta = [cross(start, stop, point) for point in (a, b)]
        sides = [cross(a, b, point) for point in (start, stop)]
        if delta[0] * delta[1] <= 0 and sides[0] * sides[1] <= 0 and all(
                max(min(start[i], stop[i]), min(a[i], b[i])) <= min(max(start[i], stop[i]), max(a[i], b[i]))
                for i in range(2)):
            return True
        if (a[1] > start[1]) != (b[1] > start[1]):
            border_x = a[0] + (start[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if start[0] < border_x:
                inside = not inside
    return inside


def hits_region(start, stop, check):
    interval = intersections(start, stop, *check['bounds_mm'])
    if interval is None:
        return False
    if 'polygon_xy_mm' not in check:
        return True
    first, last = ([a + (b - a) * fraction for a, b in zip(start[:2], stop[:2])]
                   for fraction in interval)
    return polygon_hit(first, last, check['polygon_xy_mm'])


def arc_points(start, stop, words, clockwise):
    if not {'I', 'J'} & words.keys() or 'R' in words:
        raise ValueError('Unsupported deposited arc: expected Bambu XY I/J coordinates')
    cx, cy = start[0] + words.get('I', 0), start[1] + words.get('J', 0)
    radius = math.hypot(start[0] - cx, start[1] - cy)
    if radius == 0 or abs(math.hypot(stop[0] - cx, stop[1] - cy) - radius) > 0.02:
        raise ValueError('Invalid radius in deposited G-code arc')
    first = math.atan2(start[1] - cy, start[0] - cx)
    last = math.atan2(stop[1] - cy, stop[0] - cx)
    sweep = (last - first) % math.tau
    if clockwise:
        sweep -= math.tau
    elif sweep == 0:
        sweep = math.tau
    # Bound the chord error to 0.001 mm, with at least four points per full circle.
    step = min(math.pi / 2, 2 * math.acos(max(-1, 1 - 0.001 / radius)))
    count = max(1, math.ceil(abs(sweep) / step))
    if count > 100_000:
        raise ValueError('Excessive subdivision needed for deposited G-code arc')
    for index in range(1, count):
        fraction = index / count
        angle = first + sweep * fraction
        yield (cx + radius * math.cos(angle), cy + radius * math.sin(angle),
               start[2] + (stop[2] - start[2]) * fraction)
    yield stop


def moves(stream):
    position = (0.0, 0.0, 0.0)
    extrusion_position = debt = 0.0
    relative_xyz = relative_e = False
    explicit_e_mode = False
    feature = label = None
    xy_plane = True
    for raw in stream:
        line = raw.decode('utf-8', errors='replace').strip()
        if line.startswith('; FEATURE:'):
            feature = line.partition(':')[2].strip()
        elif line.startswith(OBJECT_BEGIN):
            label = line[len(OBJECT_BEGIN):].strip()
            feature = None
        elif line.startswith('; stop printing object'):
            label = feature = None
        command, _, arguments = line.partition(';')[0].strip().partition(' ')
        if command in ('G90', 'G91'):
            relative_xyz = command == 'G91'
            if not explicit_e_mode:
                relative_e = relative_xyz
        elif command in ('G17', 'G18', 'G19'):
            xy_plane = command == 'G17'
        elif command in ('M82', 'M83'):
            explicit_e_mode = True
            relative_e = command == 'M83'
        elif command == 'G92':
            words = {key: float(value) for key, value in WORD.findall(arguments)}
            position = tuple(words.get(key, value) for key, value in zip('XYZ', position))
            extrusion_position = words.get('E', extrusion_position)
        elif command in ('G0', 'G1', 'G2', 'G3'):
            words = {key: float(value) for key, value in WORD.findall(arguments)}
            stop = tuple(value + words.get(key, 0) if relative_xyz else words.get(key, value)
                         for key, value in zip('XYZ', position))
            extruded = 0.0
            if 'E' in words:
                extruded = words['E'] if relative_e else words['E'] - extrusion_position
                extrusion_position += extruded
                # Exclude filament recovery, including unretraction while moving.
                recovered = debt
                debt = max(0, debt - extruded)
                extruded -= recovered
            is_arc = command in ('G2', 'G3')
            if feature and feature != 'Custom' and extruded > 0 and (is_arc or stop != position):
                if is_arc and not xy_plane:
                    raise ValueError('Unsupported deposited G-code arc plane')
                points = arc_points(position, stop, words, command == 'G2') if is_arc else (stop,)
                yield label, feature, position, points
            position = stop


def read_regions(path):
    regions = json.loads(Path(path).read_text())
    if not isinstance(regions, list) or not regions:
        raise ValueError('Expected a nonempty JSON list of toolpath regions')
    names = set()
    for region in regions:
        if not isinstance(region, dict) or not isinstance(region.get('name'), str) or not region['name']:
            raise ValueError('Toolpath region requires a name')
        name = region['name']
        if name in names:
            raise ValueError(f'Duplicate toolpath region: {name}')
        names.add(name)
        if 'object' in region and (not isinstance(region['object'], str) or not region['object']):
            raise ValueError(f'Invalid object name for {name}')
        features = region.get('features')
        if not isinstance(features, list) or not features or any(not isinstance(f, str) or not f for f in features):
            raise ValueError(f'Expected feature patterns for {name}')
        bounds = region.get('bounds_mm')
        if (not isinstance(bounds, list) or len(bounds) != 2 or
                any(not isinstance(point, list) or len(point) != 3 or
                    any(type(value) not in (float, int) or not math.isfinite(value) for value in point)
                    for point in bounds) or any(a > b for a, b in zip(*bounds))):
            raise ValueError(f'Invalid XYZ bounds for {name}')
        if 'polygon_xy_mm' in region:
            polygon = region['polygon_xy_mm']
            if (not isinstance(polygon, list) or len(polygon) < 3 or any(
                    not isinstance(point, list) or len(point) != 2 or
                    any(type(v) not in (float, int) or not bounds[0][i] <= v <= bounds[1][i]
                        for i, v in enumerate(point)) for point in polygon)):
                raise ValueError(f'Expected a polygon of at least three XY points inside the bounds for {name}')
            area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(polygon, polygon[1:] + polygon[:1]))
            if abs(area) < 1e-9:
                raise ValueError(f'Polygon must enclose an area for {name}')
        if type(region.get('plate', 1)) is not int or region.get('plate', 1) < 1:
            raise ValueError(f'Invalid plate for {name}')
        for key in ('min_segments', 'max_segments', 'min_layers'):
            if key in region and (type(region[key]) is not int or region[key] < 0):
                raise ValueError(f'Invalid {key} for {name}')
        if region.get('min_segments', 0) > region.get('max_segments', math.inf):
            raise ValueError(f'Contradictory segment limits for {name}')
    return regions


def object_labels(archive, index):
    if MODEL_SETTINGS not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read(MODEL_SETTINGS))
    names = {obj.get('id'): metadata(obj).get('name') for obj in root.findall('object')}
    labels = {}
    for plate in root.findall('plate'):
        if metadata(plate).get('plater_id') != str(index):
            continue
        for instance in plate.findall('model_instance'):
            values = metadata(instance)
            if values.get('identify_id') and values.get('object_id') in names:
                labels[values['identify_id']] = names[values['object_id']]
    return labels


def print_evidence(path, plates):
    """Count annotated moves by object and retain any unattributed support moves."""
    objects = {}
    unassigned_support = 0
    total_moves = 0
    brim_moves = 0
    with ZipFile(path) as archive:
        for plate in plates:
            labels = object_labels(archive, plate['index'])
            with archive.open(plate['gcode']) as stream:
                for label, feature, _, _ in moves(stream):
                    total_moves += 1
                    name = labels.get(label)
                    support = feature.casefold().startswith('support')
                    brim_moves += int(feature.casefold() == 'brim')
                    if name is not None:
                        counts = objects.setdefault(name, Counter())
                        if support:
                            counts['support_moves'] += 1
                        elif feature.casefold() not in ('brim', 'skirt', 'wipe tower', 'prime tower'):
                            counts['model_moves'] += 1
                    elif support:
                        unassigned_support += 1
    return {'objects': {name: dict(model_moves=counts['model_moves'], support_moves=counts['support_moves'])
                        for name, counts in objects.items()},
            'unassigned_support_moves': unassigned_support, 'total_moves': total_moves,
            'brim_moves': brim_moves}


def inspect_toolpaths(path, region_file):
    regions = read_regions(region_file)
    results = []
    with ZipFile(path) as archive:
        for index in sorted({item.get('plate', 1) for item in regions}):
            member = f'Metadata/plate_{index}.gcode'
            if member not in archive.namelist():
                raise ValueError(f'No sliced G-code for plate {index}')
            labels = object_labels(archive, index)
            checks = [item for item in regions if item.get('plate', 1) == index]
            counts = [0 for _ in checks]
            layers = [set() for _ in checks]
            seen = set()
            deposited = 0
            with archive.open(member) as stream:
                for label, feature, start, points in moves(stream):
                    deposited += 1
                    seen.add(labels.get(label))
                    candidates = [i for i, check in enumerate(checks)
                                  if ('object' not in check or labels.get(label) == check['object']) and
                                  any(fnmatch.fnmatchcase(feature.casefold(), pattern.casefold())
                                      for pattern in check['features'])]
                    if not candidates:
                        continue
                    for stop in points:
                        for i in candidates[:]:
                            if hits_region(start, stop, checks[i]):
                                counts[i] += 1
                                layers[i].add(round(stop[2], 4))
                                candidates.remove(i)
                        if not candidates:
                            break
                        start = stop
            if not deposited:
                raise ValueError(f'No annotated deposition found on plate {index}')
            for check, count, heights in zip(checks, counts, layers):
                name = check.get('object')
                observed = name is None or name in seen
                minimum = check.get('min_segments', int('max_segments' not in check))
                passed = (observed and minimum <= count <= check.get('max_segments', math.inf)
                          and len(heights) >= check.get('min_layers', 0))
                results.append({'name': check['name'], 'plate': index, 'object': name,
                                'object_observed': observed, 'segments': count,
                                'layers_mm': sorted(heights), 'ok': passed})
    return {'ok': all(result['ok'] for result in results), 'regions': results,
            'measurement': 'annotated deposited centerlines, arcs approximated within 0.001 mm'}
