"""Dimension sheets and bounding-envelope checks for explicitly measured CAD interfaces."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile


SCALE = {'mm': 1, 'cm': 10}
STATUSES = {'confirmed', 'provisional'}


def vector(value, scale):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError('Expected a three-axis XYZ vector')
    return tuple(length(item, scale) for item in value)


def length(value, scale):
    if type(value) not in (int, float) or not math.isfinite(value) or not math.isfinite(value * scale):
        raise ValueError('Expected a finite dimension')
    return value * scale


def named(items, key):
    if not isinstance(items, list):
        raise ValueError(f'Expected a list of {key}')
    result = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('name'), str) or not item['name'].strip():
            raise ValueError(f'Each entry in {key} requires a name')
        if item['name'] in result:
            raise ValueError(f"Duplicate {key} name: {item['name']}")
        result[item['name']] = item
    return result


def read_sheet(path):
    path = Path(path).expanduser().resolve()
    sheet = json.loads(path.read_text())
    if (not isinstance(sheet, dict) or sheet.get('schema') != 1 or sheet.get('unit') not in SCALE or
            not isinstance(sheet.get('reference'), str) or not sheet['reference'].strip()):
        raise ValueError('Fit sheet requires schema 1, unit mm or cm, and an XYZ reference')
    scale = SCALE[sheet['unit']]
    envelopes = named(sheet.get('envelopes', []), 'envelopes')
    quotes = named(sheet.get('dimensions', []), 'dimensions')
    for item in [*envelopes.values(), *quotes.values()]:
        if (item.get('status') not in STATUSES or not isinstance(item.get('reference'), str)
                or not item['reference'].strip()):
            raise ValueError(f"{item['name']} requires a measurement reference and status")
    for item in envelopes.values():
        bounds = item.get('bounds')
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise ValueError(f"{item['name']} requires lower and upper XYZ bounds")
        item['bounds_mm'] = [vector(point, scale) for point in bounds]
        if any(a >= b for a, b in zip(*item['bounds_mm'])):
            raise ValueError(f"{item['name']} requires strictly ordered XYZ bounds")
        if not isinstance(item.get('revision'), str) or not item['revision'].strip():
            raise ValueError(f"{item['name']} requires a revision")
        if type(item.get('frozen', False)) is not bool:
            raise ValueError(f"{item['name']}: frozen must be a boolean")
        if 'body' in item and (not isinstance(item['body'], str) or not item['body'].strip()):
            raise ValueError(f"{item['name']}: body must name a native SolidCraft body")
    for item in quotes.values():
        if item.get('axis') not in ('X', 'Y', 'Z') or not isinstance(item.get('component'), str):
            raise ValueError(f"{item['name']} requires an axis and a component")
        item['value_mm'] = length(item.get('value'), scale)
    return sheet, scale, envelopes, quotes


def overlaps_during_motion(moving, obstacle, start, stop, margin):
    """Slab intersection on translated AABBs; the returned interval is local to the segment."""
    enter, leave = 0.0, 1.0
    for low, high, other_low, other_high, first, last in zip(*moving, *obstacle, start, stop):
        interval = (other_low - high - margin, other_high - low + margin)
        velocity = last - first
        if velocity == 0:
            if not interval[0] <= first <= interval[1]:
                return None
            continue
        a, b = sorted((end - first) / velocity for end in interval)
        enter, leave = max(enter, a), min(leave, b)
        if enter > leave:
            return None
    return [enter, leave]


def check_fit(spec, scale, envelopes):
    name = spec['name']
    kind = spec.get('kind')
    if kind not in ('containment', 'sweep'):
        raise ValueError(f'{name}: expected containment or sweep')
    first, second = spec.get('moving'), spec.get('against')
    if first == second or first not in envelopes or second not in envelopes:
        raise ValueError(f'{name}: select two different registered envelopes')
    item, target = envelopes[first], envelopes[second]
    margin = length(spec.get('margin', 0), scale)
    if margin < 0:
        raise ValueError(f'{name}: margin must be nonnegative')
    result = {'name': name, 'kind': kind, 'moving': first, 'against': second, 'margin_mm': margin}
    moving, fixed = item['bounds_mm'], target['bounds_mm']
    if kind == 'containment':
        gaps = [min(a - c, d - b) for a, b, c, d in zip(*moving, *fixed)]
        result['clearance_by_axis_mm'] = dict(zip('XYZ', gaps))
        passed = min(gaps) >= margin - 1e-9
    else:
        waypoints = spec.get('waypoints', [[0, 0, 0], [0, 0, 0]])
        if not isinstance(waypoints, list) or len(waypoints) < 2:
            raise ValueError(f'{name}: provide at least two XYZ waypoints')
        points = [vector(point, scale) for point in waypoints]
        hits = []
        for index, (start, stop) in enumerate(zip(points, points[1:]), 1):
            interval = overlaps_during_motion(moving, fixed, start, stop, margin)
            if interval is not None:
                hits.append({'segment': index, 'interval': interval})
        result['intersections'] = hits
        passed = not hits
    result['status'] = ('unverified' if any(value['status'] == 'provisional' for value in (item, target))
                        else 'passed' if passed else 'failed')
    return result


def evaluate_body_bounds(executable, path):
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() != '.sc' or not path.is_file():
        raise ValueError('Fit design must be an existing SolidCraft .sc file')
    with tempfile.TemporaryDirectory(prefix='cad360-fit-') as work:
        copied = Path(work) / path.name
        shutil.copyfile(path, copied)
        digest = hashlib.sha256(copied.read_bytes()).hexdigest()
        output = Path(work) / 'evaluation.json'
        completion = subprocess.run([str(executable), 'eval', str(copied), '--json-out', str(output)],
                                    capture_output=True, text=True, timeout=120)
        if completion.returncode or not output.is_file():
            raise ValueError(f'SolidCraft evaluation failed (exit {completion.returncode})')
        data = json.loads(output.read_text())
    return {'path': str(path), 'sha256': digest, 'bodies': data['bodies']}


def report_fit(path, baseline=None, design=None):
    sheet, scale, envelopes, quotes = read_sheet(path)
    if design is not None:
        for entry in envelopes.values():
            if 'body' not in entry:
                continue
            matches = [body for body in design['bodies'] if body['name'] == entry['body']]
            if len(matches) != 1:
                raise ValueError(f"Expected one SolidCraft body named {entry['body']}; found {len(matches)}")
            bbox = matches[0]['bbox']
            entry['bounds_mm'] = [vector(bbox[key], 1) for key in ('min', 'max')]
            entry['evidence'] = 'solidcraft_eval'
    checks = [check_fit(item, scale, envelopes) for item in named(sheet.get('checks', []), 'checks').values()]
    interfaces = []
    if baseline is not None:
        previous, _, original, _ = read_sheet(baseline)
        for name, item in original.items():
            if not item.get('frozen'):
                continue
            current = envelopes.get(name)
            differences = []
            if current is None:
                differences.append('missing interface')
            else:
                if item['revision'] != current['revision']:
                    differences.append('revision changed')
                if item['reference'] != current['reference'] or previous['reference'] != sheet['reference']:
                    differences.append('reference changed')
                if any(abs(a - b) > 1e-6 for old, new in zip(item['bounds_mm'], current['bounds_mm'])
                       for a, b in zip(old, new)):
                    differences.append('envelope changed')
            status = ('failed' if differences else
                      'unverified' if 'provisional' in (item['status'], current['status']) else 'passed')
            interfaces.append({'name': name, 'status': status, 'differences': differences})
    return {'ok': all(item['status'] == 'passed' for item in checks + interfaces), 'unit': 'mm',
            'reference': sheet['reference'], 'dimensions': list(quotes.values()),
            'envelopes': list(envelopes.values()), 'checks': checks, 'frozen_interfaces': interfaces,
            'design': {key: design[key] for key in ('path', 'sha256')} if design is not None else None,
            'measurement': 'axis-aligned envelopes and linear translations between waypoints'}


def main(argv, executable):
    parser = argparse.ArgumentParser(prog='cad360 fit', description=__doc__)
    parser.add_argument('sheet', help='JSON dimension sheet for the intended assembly')
    parser.add_argument('--baseline', help='earlier sheet containing frozen interface envelopes')
    parser.add_argument('--design', help='evaluate declared body names from an explicit SolidCraft .sc file')
    args = parser.parse_args(argv)
    design = evaluate_body_bounds(executable(), args.design) if args.design else None
    result = report_fit(args.sheet, args.baseline, design)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['ok'] else 1
