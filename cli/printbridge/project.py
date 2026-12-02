"""Read and compare effective settings in native Bambu Studio projects."""
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .presets import PROCESS_KEYS, normalize_plate


SETTINGS = 'Metadata/project_settings.config'
MODEL_SETTINGS = 'Metadata/model_settings.config'
MODEL = '3D/3dmodel.model'
CORE = '{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}'
PRODUCTION = '{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}'
IDENTITY = '1 0 0 0 1 0 0 0 1 0 0 0'
PROFILE_KEYS = {'printer_settings_id', 'printer_model', 'nozzle_diameter', 'print_settings_id',
                'filament_settings_id', 'filament_type', 'curr_bed_type'}
OBJECT_KEYS = PROCESS_KEYS | {'extruder'}


def metadata(node):
    return {e.get('key'): e.get('value') for e in node.findall('metadata')
            if e.get('key') is not None and e.get('value') is not None}


def project_config(archive):
    return json.loads(archive.read(SETTINGS)) if SETTINGS in archive.namelist() else {}


def normalized(value):
    if isinstance(value, list):
        return tuple(normalized(item) for item in value)
    if isinstance(value, bool):
        return str(int(value))
    if not isinstance(value, (str, int, float)):
        return value
    source = str(value)
    suffix = '%' if source.endswith('%') else ''
    try:
        number = Decimal(source.rstrip('%'))
        if number.is_finite():
            return format(number.normalize() if number else Decimal(0), 'f') + suffix
    except InvalidOperation:
        pass
    return value


def transform(item):
    values = [float(value) for value in item.get('transform', IDENTITY).split()]
    if len(values) != 12 or not all(math.isfinite(value) for value in values):
        raise ValueError('3MF build transform must have 12 finite values')
    return values


def model_object(model, identifier):
    return next((obj for obj in model.findall(f'{CORE}resources/{CORE}object')
                 if obj.get('id') == identifier), None)


def mesh_vertices(archive, models, member, identifier, matrices=(), ancestors=(), exclude=()):
    key = (member, identifier)
    if key in ancestors:
        raise ValueError('Cyclic geometry in 3MF components')
    if member not in models:
        models[member] = ET.fromstring(archive.read(member))
    obj = model_object(models[member], identifier)
    if obj is None:
        raise ValueError(f'Missing 3MF geometry for object {identifier}')
    for point in obj.findall(f'{CORE}mesh/{CORE}vertices/{CORE}vertex'):
        xyz = [float(point.get(axis)) for axis in 'xyz']
        for matrix in matrices:
            xyz = [sum(matrix[3 * row + column] * xyz[row] for row in range(3)) + matrix[9 + column]
                   for column in range(3)]
        if not all(math.isfinite(value) for value in xyz):
            raise ValueError('Nonfinite 3MF vertex')
        yield xyz
    for component in obj.findall(f'{CORE}components/{CORE}component'):
        if component.get('objectid') in exclude:
            continue
        child = component.get(PRODUCTION + 'path', member).lstrip('/')
        yield from mesh_vertices(archive, models, child, component.get('objectid'),
                                 (transform(component), *matrices), (*ancestors, key))


def bounds_of(points):
    first = next(points, None)
    if first is None:
        raise ValueError('3MF geometry has no mesh vertices')
    lower, upper = first[:], first[:]
    for point in points:
        for axis, value in enumerate(point):
            lower[axis] = min(lower[axis], value)
            upper[axis] = max(upper[axis], value)
    return [[round(value, 4) for value in point] for point in (lower, upper)]


def same_bounds(first, second):
    return len(first) == len(second) and all(
        abs(a - b) <= 0.002 for before, after in zip(first, second)
        for point_a, point_b in zip(before, after) for a, b in zip(point_a, point_b))


def same_modifiers(first, second):
    return len(first) == len(second) and all(
        (a['type'], a['name']) == (b['type'], b['name']) and
        same_bounds(a.get('bounds_mm', []), b.get('bounds_mm', [])) for a, b in zip(first, second))


def read_model_settings(archive, config):
    if MODEL_SETTINGS not in archive.namelist():
        return [], []
    root = ET.fromstring(archive.read(MODEL_SETTINGS))
    model = ET.fromstring(archive.read(MODEL))
    build = model.find(f'{CORE}build')
    placements = {}
    for item in () if build is None else build.findall(f'{CORE}item'):
        if item.get('printable', '1') not in ('0', 'false'):
            placements.setdefault(item.get('objectid'), []).append([round(value, 5) for value in transform(item)])

    objects = []
    ids = {}
    models = {MODEL: model}
    for obj in root.findall('object'):
        values = metadata(obj)
        identifier = obj.get('id')
        name = values.get('name') or identifier
        ids[identifier] = name
        instances = sorted(placements.get(identifier, []))
        geometry = model_object(model, identifier)
        components = {} if geometry is None else {
            item.get('objectid'): item for item in geometry.findall(f'{CORE}components/{CORE}component')}
        modifiers = []
        modifier_ids = set()
        sources = set()
        for part in obj.findall('part'):
            if part.get('subtype') in (None, 'normal_part'):
                source = metadata(part).get('source_file')
                if source:
                    sources.add(Path(source).name)
                continue
            modifier_ids.add(part.get('id'))
            component = components.get(part.get('id'))
            details = {'type': part.get('subtype'), 'name': metadata(part).get('name')}
            if component is not None:
                member = component.get(PRODUCTION + 'path', MODEL).lstrip('/')
                details['bounds_mm'] = [bounds_of(mesh_vertices(archive, models, member, part.get('id'),
                                                                (transform(component), instance)))
                                        for instance in instances]
            modifiers.append(details)
        bounds = [bounds_of(mesh_vertices(archive, models, MODEL, identifier, (instance,),
                                          exclude=modifier_ids)) for instance in instances]
        objects.append({'id': identifier, 'name': name, 'placements': instances, 'bounds_mm': bounds,
                        'source_files': sorted(sources),
                        'settings': {key: values[key] for key in sorted(OBJECT_KEYS & values.keys())},
                        'modifiers': sorted(modifiers, key=lambda item: (item['type'], item['name'] or ''))})

    plates = []
    for plate in root.findall('plate'):
        values = metadata(plate)
        names = [ids.get(metadata(instance).get('object_id'), '<unknown>')
                 for instance in plate.findall('model_instance')]
        plates.append({'index': values.get('plater_id'),
                       'bed_type': values.get('bed_type') or config.get('curr_bed_type'),
                       'objects': sorted(names)})
    return objects, plates


def compare_projects(expected, actual):
    """Compare print intent. A GUI Save As may legitimately omit sliced G-code."""
    differences = []

    def compare(scope, before, after):
        for key in sorted(before.keys() | after.keys()):
            first, second = before.get(key), after.get(key)
            if key in {'bed_type', 'curr_bed_type'}:
                first, second = normalize_plate(first), normalize_plate(second)
            if key == 'bounds_mm':
                matches = same_bounds(first or [], second or [])
            elif key == 'modifiers':
                matches = same_modifiers(first or [], second or [])
            else:
                matches = normalized(first) == normalized(second)
            if not matches:
                differences.append({'scope': scope, 'setting': key,
                                    'expected': before.get(key), 'actual': after.get(key)})

    compare('project', expected['settings'], actual['settings'])
    first_plates = {p['index']: p for p in expected['plate_settings']}
    second_plates = {p['index']: p for p in actual['plate_settings']}
    for index in sorted(first_plates.keys() | second_plates.keys(), key=str):
        compare(f'plate {index}', first_plates.get(index, {}), second_plates.get(index, {}))
    if expected['sliced'] and actual['sliced']:
        first_gcode = {p['index']: p['gcode_bed'] for p in expected['plates']}
        second_gcode = {p['index']: p['gcode_bed'] for p in actual['plates']}
        for index in sorted(first_gcode.keys() | second_gcode.keys(), key=str):
            compare(f'plate {index} G-code', first_gcode.get(index, {}), second_gcode.get(index, {}))

    def group(report):
        objects = {}
        for obj in sorted(report['objects'], key=lambda item: item['placements']):
            effective = {key: report['settings'][key] for key in PROCESS_KEYS & report['settings'].keys()}
            effective.update(obj['settings'])
            # Studio can recenter meshes and compensate in the build translation.
            effective.update(orientation=[instance[:9] for instance in obj['placements']],
                             bounds_mm=obj['bounds_mm'], modifiers=obj['modifiers'])
            objects.setdefault(obj['name'], []).append(effective)
        return objects

    first_objects, second_objects = group(expected), group(actual)
    for name in sorted(first_objects.keys() | second_objects.keys()):
        before, after = first_objects.get(name, []), second_objects.get(name, [])
        if len(before) != len(after):
            differences.append({'scope': f'object {name}', 'setting': 'object_count',
                                'expected': len(before), 'actual': len(after)})
            continue
        for index, (first, second) in enumerate(zip(before, after), 1):
            compare(f'object {name} [{index}]', first, second)
    if not expected['settings'] or not actual['settings']:
        differences.append({'scope': 'project', 'setting': 'Bambu project settings',
                            'expected': 'present in both files', 'actual': 'missing'})
    return {'ok': not differences, 'differences': differences,
            'expected_sha256': expected['sha256'], 'actual_sha256': actual['sha256']}


def check_requested_settings(path, overrides):
    """Verify overrides and retain their explicit Studio customization metadata."""
    path = Path(path)
    with ZipFile(path) as source:
        config = project_config(source)
        differences = [key for key, value in overrides.items()
                       if normalized(config.get(key)) != normalized(value)]
        if differences:
            raise ValueError('Slicer changed requested process settings: ' + ', '.join(sorted(differences)))
        # The array is indexed by preset type. Only the process entry is ours to change.
        before = config.get('different_settings_to_system', ['', '', ''])
        if not isinstance(before, list) or not all(isinstance(value, str) for value in before):
            raise ValueError('Unrecognized Bambu customization metadata')
        after = before + [''] * max(0, 3 - len(before))
        explicit = set(filter(None, after[0].split(';')))
        if set(overrides) <= explicit:
            return
        after[0] = ';'.join(sorted(explicit | overrides.keys()))
        config['different_settings_to_system'] = after
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.3mf', delete=False) as temporary:
            staging = Path(temporary.name)
        try:
            with ZipFile(staging, 'w') as output:
                for member in source.infolist():
                    if member.filename == SETTINGS:
                        output.writestr(member, json.dumps(config, ensure_ascii=False, indent=2))
                    else:
                        with source.open(member) as original, output.open(member, 'w') as copy:
                            shutil.copyfileobj(original, copy)
            staging.replace(path)
        finally:
            if staging.exists():
                staging.unlink()


def gcode_bed_settings(archive, member):
    """Read the embedded config footer and startup bed target without loading toolpaths."""
    bed_type, temperatures = None, set()
    with archive.open(member) as stream:
        for line in stream:
            if line.startswith(b'; curr_bed_type = '):
                bed_type = line.partition(b'=')[2].strip().decode('utf-8', errors='replace')
            elif line.startswith((b'M140 ', b'M190 ')):
                match = re.search(rb'\bS(\d+(?:\.\d+)?)', line.partition(b';')[0])
                if match and float(match[1]) > 0:
                    temperatures.add(float(match[1]))
    return {'bed_type': bed_type, 'bed_targets_c': sorted(temperatures)}
