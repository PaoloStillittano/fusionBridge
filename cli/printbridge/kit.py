"""Build a private single-plate kit from an explicit Bambu Studio project."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .presets import PROCESS_KEYS, normalize_plate
from .project import (CORE, MODEL, MODEL_SETTINGS, PRODUCTION, SETTINGS, metadata, model_object,
                      normalized, project_config, read_model_settings, same_bounds, same_modifiers)


def load_kit(path):
    path = Path(path).expanduser().resolve()
    kit = json.loads(path.read_text())
    if not isinstance(kit, dict) or kit.get('schema') != 1 or not isinstance(kit.get('source'), str):
        raise ValueError('Kit requires schema 1 and a source Bambu Studio 3MF')
    parts = kit.get('parts')
    if not isinstance(parts, list) or not parts:
        raise ValueError('Kit requires a nonempty parts list')
    names = set()
    for part in parts:
        if not isinstance(part, dict) or any(not isinstance(part.get(k), str) or not part[k].strip()
                                            for k in ('name', 'revision')):
            raise ValueError('Each kit part requires a name and revision')
        name = part['name']
        if name in names:
            raise ValueError(f'Duplicate kit part: {name}')
        names.add(name)
        if type(part.get('quantity')) is not int or part['quantity'] < 1:
            raise ValueError(f'Invalid quantity for {name}')
        settings = part.get('settings', {})
        if not isinstance(settings, dict) or settings.keys() - PROCESS_KEYS or any(
                type(value) not in (str, int, float, bool) for value in settings.values()):
            raise ValueError(f'Invalid process settings for {name}')
        required = part.get('requires', [])
        if not isinstance(required, list) or not all(isinstance(value, str) for value in required):
            raise ValueError(f'Invalid dependencies for {name}')
        modifiers = part.get('modifiers', [])
        if not isinstance(modifiers, list) or not all(isinstance(value, str) for value in modifiers):
            raise ValueError(f'Invalid modifiers for {name}')
    for part in parts:
        missing = set(part.get('requires', [])) - (names - {part['name']})
        if missing:
            raise ValueError(f"Invalid dependencies for {part['name']}: {', '.join(sorted(missing))}")
    source = (path.parent / kit['source']).resolve()
    if source.suffix.lower() != '.3mf' or not source.is_file():
        raise ValueError('Kit source must be an existing Bambu Studio 3MF')
    return path, source, kit


def set_metadata(node, key, value):
    entry = node.find(f"metadata[@key='{key}']")
    if entry is None:
        entry = ET.SubElement(node, 'metadata', key=key)
    entry.set('value', str(normalized(value)))


def geometry_hash(archive, meshes, member, identifier, ancestors=()):
    key = (member, identifier)
    if key in ancestors:
        raise ValueError('Cyclic object reference in kit source')
    if member not in meshes:
        meshes[member] = ET.fromstring(archive.read(member))
    obj = model_object(meshes[member], identifier)
    if obj is None:
        raise ValueError(f'Missing geometry for kit object {identifier}')
    digest = hashlib.sha256()
    mesh = obj.find(f'{CORE}mesh')
    if mesh is not None:
        digest.update(ET.tostring(mesh, encoding='utf-8'))
    components = obj.findall(f'{CORE}components/{CORE}component')
    if mesh is None and not components:
        raise ValueError(f'Kit object {identifier} has no printable geometry')
    for component in components:
        child = component.get(PRODUCTION + 'path', member).lstrip('/')
        digest.update(component.get('transform', '').encode())
        digest.update(geometry_hash(archive, meshes, child, component.get('objectid'), ancestors + (key,)).encode())
    return digest.hexdigest()


def build_kit(source, target, kit, plate_name, nozzle):
    with ZipFile(source) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())):
            raise ValueError('Kit source contains duplicate archive members')
        config = project_config(archive)
        if not config or MODEL_SETTINGS not in archive.namelist():
            raise ValueError('Kit source must be a native project saved by Bambu Studio')
        model = ET.fromstring(archive.read(MODEL))
        root = ET.fromstring(archive.read(MODEL_SETTINGS))
        build = model.find(f'{CORE}build')
        plates = root.findall('plate')
        if build is None or len(plates) != 1:
            raise ValueError('A kit currently requires exactly one plate in its source project')
        plate = plates[0]
        set_metadata(plate, 'bed_type', plate_name)
        config['curr_bed_type'] = plate_name
        for key in ('gcode_file', 'gcode_md5'):
            entry = plate.find(f"metadata[@key='{key}']")
            if entry is not None:
                plate.remove(entry)
        by_name, identifiers, meshes = {}, {}, {MODEL: model}
        for obj in root.findall('object'):
            by_name.setdefault(metadata(obj).get('name'), []).append(obj)
        for part in kit['parts']:
            name = part['name']
            match = by_name.get(name, [])
            if len(match) != 1:
                raise ValueError(f'Expected one source object named {name}; found {len(match)}')
            obj = match[0]
            identifier = obj.get('id')
            digest = geometry_hash(archive, meshes, MODEL, identifier)
            if part.get('sha256', digest) != digest:
                raise ValueError(f'Geometry checksum mismatch for {name}')
            if 'layer_height' in part.get('settings', {}):
                value = float(part['settings']['layer_height'])
                if not 0 < value <= float(nozzle) * 0.8:
                    raise ValueError(f'Invalid layer height for {name}')
            for key, value in part.get('settings', {}).items():
                set_metadata(obj, key, value)
            identifiers[identifier] = dict(part, sha256=digest)

        for obj in root.findall('object'):
            if obj.get('id') not in identifiers:
                root.remove(obj)
        original_counts, kept_counts, kept_instances = Counter(), Counter(), {}
        for item in build.findall(f'{CORE}item'):
            identifier = item.get('objectid')
            index = original_counts[identifier]
            original_counts[identifier] += 1
            if identifier not in identifiers or item.get('printable', '1') in ('0', 'false'):
                build.remove(item)
            else:
                kept_instances[identifier, str(index)] = str(kept_counts[identifier])
                kept_counts[identifier] += 1
        for instance in plate.findall('model_instance'):
            values = metadata(instance)
            key = (values.get('object_id'), values.get('instance_id', '0'))
            if key not in kept_instances:
                plate.remove(instance)
            else:
                set_metadata(instance, 'instance_id', kept_instances[key])
        assemble = root.find('assemble')
        if assemble is not None:
            for item in list(assemble):
                key = (item.get('object_id'), item.get('instance_id', '0'))
                if key not in kept_instances:
                    assemble.remove(item)
                else:
                    item.set('instance_id', kept_instances[key])

        ET.register_namespace('', CORE[1:-1])
        ET.register_namespace('p', PRODUCTION[1:-1])
        replacements = {MODEL: ET.tostring(model, encoding='utf-8', xml_declaration=True),
                        MODEL_SETTINGS: ET.tostring(root, encoding='utf-8', xml_declaration=True),
                        SETTINGS: json.dumps(config, ensure_ascii=False).encode()}
        with ZipFile(target, 'x') as output:
            for member in archive.infolist():
                name = member.filename
                if re.fullmatch(r'Metadata/plate_\d+\.gcode(\.md5)?', name) or name in {
                    'Metadata/slice_info.config', 'Metadata/_rels/model_settings.config.rels',
                }:
                    continue
                if name in replacements:
                    output.writestr(member, replacements[name])
                else:
                    with archive.open(member) as original, output.open(member, 'w') as copy:
                        shutil.copyfileobj(original, copy)
    with ZipFile(target) as archive:
        objects, plates = read_model_settings(archive, config)
    inventory = []
    for obj in objects:
        part = identifiers[obj['id']]
        inventory.append(dict(part, placements=obj['placements'], modifiers=obj['modifiers'], bounds_mm=obj['bounds_mm'],
                              settings=obj['settings'], required_modifiers=part.get('modifiers', [])))
    check_kit(inventory, objects, plates, plate_name)
    return inventory


def check_kit(inventory, objects, plates, plate_name):
    names = {item['name']: item for item in objects}
    if len(names) != len(objects) or set(names) != {item['name'] for item in inventory}:
        raise ValueError('Sliced kit object inventory differs from the manifest')
    expected_on_plate = sorted(part['name'] for part in inventory for _ in range(part['quantity']))
    if len(plates) != 1 or plates[0]['objects'] != expected_on_plate:
        raise ValueError('Kit must contain the specified instances on a single plate')
    if normalize_plate(plates[0]['bed_type']) != normalize_plate(plate_name):
        raise ValueError('Kit plate override differs from the requested plate')
    for part in inventory:
        actual = names[part['name']]
        if len(actual['placements']) != part['quantity']:
            raise ValueError(f"Quantity mismatch for {part['name']}")
        # Compare orientation and plate-frame bounds even when Studio recenters a local mesh.
        if ([value[:9] for value in actual['placements']] != [value[:9] for value in part['placements']] or
                not same_bounds(actual['bounds_mm'], part['bounds_mm'])):
            raise ValueError(f"Placement changed for {part['name']}")
        if (not same_modifiers(actual['modifiers'], part['modifiers']) or
                set(part['required_modifiers']) - {item['type'] for item in actual['modifiers']}):
            raise ValueError(f"Support or process modifiers differ for {part['name']}")
        for key, value in part['settings'].items():
            if normalized(actual['settings'].get(key)) != normalized(value):
                raise ValueError(f"{part['name']}: slicer changed {key}")
