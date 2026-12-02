"""Local printer equipment: what the user owns and what is mounted now.

The profile lives outside the repository (default ~/.config/fusionbridge/equipment.json, or
B360_EQUIPMENT). Mounted state is declared by the user or imported from the Bambu Studio GUI
selection; neither is live printer telemetry. Studio import reads only the selected machine,
filament list/colors and plate selection from BambuStudio.conf: never access codes, account
data or device identifiers.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

from .presets import PLATES, Presets

SCHEMA = 1
DEFAULT_PATH = Path('~/.config/fusionbridge/equipment.json')
STUDIO_CONF = Path('~/Library/Application Support/BambuStudio/BambuStudio.conf')
BUILD_VOLUMES = {'Bambu Lab A1': [256, 256, 256], 'Bambu Lab A1 mini': [180, 180, 180]}
SLICING_MODELS = {'Bambu Lab A1'}  # verified b360 target; others are inventory only
STALE_DAYS = 7
MACHINE = re.compile(r'^(?P<model>.+) (?P<nozzle>\d+(?:\.\d+)?) nozzle$')
COLOR = re.compile(r'^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$')
NOZZLE_VARIANT = re.compile(r' \d+(?:\.\d+)? nozzle$')


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def profile_path(path=None):
    return Path(path or os.environ.get('B360_EQUIPMENT') or DEFAULT_PATH).expanduser()


def nozzle_key(value):
    number = float(value)
    if not 0 < number <= 2:
        raise ValueError('Nozzle diameter must be in mm, for example 0.4')
    return format(number, 'g') if number != int(number) else '%.1f' % number


def plate_key(value):
    if value in PLATES:
        return value
    for key, name in PLATES.items():
        if value == name:
            return key
    raise ValueError('Unknown plate %r; choose one of %s' % (value, ', '.join(PLATES)))


def empty():
    return {'schema': SCHEMA, 'printers': {}, 'filaments': [], 'current': None}


def load(path=None, required=False):
    path = profile_path(path)
    if not path.exists():
        if required:
            raise ValueError('No equipment profile at %s; create one with b360 equipment set' % path)
        return None
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise ValueError('Equipment profile requires schema %d: %s' % (SCHEMA, path))
    structural(data)
    return data


def save(data, path=None):
    structural(data)
    path = profile_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.equipment-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        os.chmod(name, 0o600)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return path


def structural(data):
    """Shape checks that need no Studio installation."""
    printers = data.get('printers')
    if not isinstance(printers, dict) or not isinstance(data.get('filaments'), list):
        raise ValueError('Equipment profile needs printers (object) and filaments (list)')
    for name, printer in printers.items():
        if not isinstance(printer, dict) or not isinstance(printer.get('model'), str):
            raise ValueError('Printer %s needs a model' % name)
        volume = printer.get('build_volume_mm')
        if (not isinstance(volume, list) or len(volume) != 3 or
                any(type(v) not in (int, float) or v <= 0 for v in volume)):
            raise ValueError('Printer %s needs build_volume_mm [x, y, z]' % name)
        for nozzle in printer.get('nozzles', []):
            nozzle_key(nozzle['diameter'])
        for plate in printer.get('plates', []):
            plate_key(plate)
    for item in data['filaments']:
        if not isinstance(item, dict) or not isinstance(item.get('preset'), str) or not item['preset'].strip():
            raise ValueError('Each owned filament needs an exact preset name')
        if item.get('color') and not COLOR.match(item['color']):
            raise ValueError('Filament color must be #RRGGBB: %s' % item['color'])
    current = data.get('current')
    if current is not None:
        if current.get('printer') not in printers:
            raise ValueError('Current printer must be one of the profile printers')
        printer = printers[current['printer']]
        if current.get('nozzle') is not None:
            owned = {nozzle_key(n['diameter']) for n in printer.get('nozzles', [])}
            if nozzle_key(current['nozzle']) not in owned:
                raise ValueError('Mounted nozzle %s is not among the owned nozzles' % current['nozzle'])
        if current.get('plate') is not None and plate_key(current['plate']) not in printer.get('plates', []):
            raise ValueError('Mounted plate %s is not among the owned plates' % current['plate'])
        slots = [slot.get('slot') for slot in current.get('loaded', [])]
        if len(slots) != len(set(slots)) or any(type(s) is not int or s < 1 for s in slots):
            raise ValueError('Loaded filament slots must be unique positive integers')


def machine_preset(model, nozzle):
    return '%s %s nozzle' % (model, nozzle_key(nozzle))


def validate(data, catalog):
    """Check every name against installed Studio presets; report what b360 can slice."""
    issues, notes = [], []
    machines = catalog.index['machine']
    filaments = catalog.index['filament']
    for name, printer in data['printers'].items():
        for nozzle in printer.get('nozzles', []):
            preset = machine_preset(printer['model'], nozzle['diameter'])
            if preset not in machines:
                issues.append('%s: no installed machine preset %r' % (name, preset))
        if printer['model'] not in SLICING_MODELS:
            notes.append('%s: %s is recorded as inventory; b360 slicing targets Bambu Lab A1' % (name, printer['model']))
    owned_presets = {item['preset'] for item in data['filaments']}
    current = data.get('current') or {}
    for item in data['filaments'] + current.get('loaded', []):
        if item['preset'] not in filaments:
            issues.append('Filament preset not installed in Studio: %r' % item['preset'])
    for item in current.get('loaded', []):
        if item['preset'] not in owned_presets:
            issues.append('Loaded filament in slot %s is not in the owned list' % item['slot'])
    if current.get('printer') and current.get('nozzle') is not None:
        printer = data['printers'][current['printer']]
        machine = machine_preset(printer['model'], current['nozzle'])
        for item in current.get('loaded', []):
            if item['preset'] in filaments:
                config, _ = catalog.resolve('filament', item['preset'])
                compatible = config.get('compatible_printers', [])
                if compatible and machine not in compatible:
                    issues.append('Slot %s: %r is not compatible with %s' % (item['slot'], item['preset'], machine))
    issues = list(dict.fromkeys(issues))
    return {'ok': not issues, 'issues': issues, 'notes': notes}


def age_days(stamp):
    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - then).total_seconds() / 86400, 2)


def studio_conf_mtime(conf=None):
    path = Path(conf or STUDIO_CONF).expanduser()
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return None


def freshness(data, conf=None):
    current = (data or {}).get('current')
    if not current:
        return {'mounted_declared': False, 'warnings': ['No mounted setup declared']}
    warnings = []
    days = age_days(current.get('updated_at'))
    if days is None or days > STALE_DAYS:
        warnings.append('Mounted setup was confirmed %s; confirm nozzle, plate and filaments before printing'
                        % ('at an unknown time' if days is None else '%.0f days ago' % days))
    changed = studio_conf_mtime(conf)
    if changed and current.get('updated_at') and changed > current['updated_at']:
        warnings.append('Bambu Studio saved a newer GUI selection; run b360 equipment sync if it reflects the printer')
    return {'mounted_declared': True, 'updated_at': current.get('updated_at'), 'age_days': days,
            'source': current.get('source'), 'warnings': warnings}


def defaults(data):
    """Mounted values usable as b360 defaults; filament only when unambiguous."""
    current = (data or {}).get('current')
    if not current:
        return {}
    printer = data['printers'][current['printer']]
    result = {'printer': current['printer'], 'model': printer['model'],
              'build_volume_mm': printer['build_volume_mm']}
    if current.get('nozzle') is not None:
        result['nozzle'] = nozzle_key(current['nozzle'])
    if current.get('plate'):
        result['plate'] = plate_key(current['plate'])
    loaded = sorted({item['preset'] for item in current.get('loaded', [])})
    result['loaded_filaments'] = loaded
    if len(loaded) == 1:
        result['filament'] = loaded[0]
    return result


def nozzle_hardened(data, nozzle):
    """True when the profile's mounted printer owns this nozzle diameter as hardened steel."""
    current = (data or {}).get('current')
    if not current or nozzle is None:
        return False
    printer = data['printers'][current['printer']]
    return any(nozzle_key(n['diameter']) == nozzle_key(nozzle) and n.get('hardened')
               for n in printer.get('nozzles', []))


def apply_defaults(data, nozzle=None, plate=None, filament=None):
    """Explicit choice > mounted profile. Unfilled values stay None for built-in defaults."""
    mounted = defaults(data)
    notes = []
    if mounted and mounted['model'] not in SLICING_MODELS:
        notes.append('Mounted printer %s is not a b360 slicing target; profile defaults ignored' % mounted['model'])
        mounted = {}
    chosen = {'nozzle': nozzle, 'plate': plate, 'filament': filament}
    if nozzle is not None and 'nozzle' in mounted and nozzle_key(nozzle) != mounted['nozzle']:
        # Filament presets are nozzle-specific; the loaded preset describes the mounted nozzle.
        for key in ('filament', 'loaded_filaments'):
            mounted.pop(key, None)
        notes.append('filament not inherited: the loaded presets target the mounted %s nozzle' % defaults(data)['nozzle'])
    for key in ('nozzle', 'plate', 'filament'):
        if chosen[key] is None and key in mounted:
            chosen[key] = mounted[key]
            notes.append('%s from mounted setup: %s' % (key, mounted[key]))
    if filament is None and 'filament' not in mounted and len(mounted.get('loaded_filaments', [])) > 1:
        raise ValueError('Several filaments are loaded (%s); choose one with --filament'
                         % '; '.join(mounted['loaded_filaments']))
    return chosen, notes


def physical_changes(data, selection):
    """Compare a job selection (job.json 'selection') with the mounted setup."""
    mounted = defaults(data)
    if not mounted or not selection:
        return []
    changes = []
    if selection.get('printer') and mounted['model'] not in selection['printer']:
        changes.append('job targets %s, mounted printer is %s' % (selection['printer'], mounted['model']))
    if 'nozzle' in mounted and selection.get('nozzle_mm') is not None and \
            nozzle_key(selection['nozzle_mm']) != mounted['nozzle']:
        changes.append('nozzle %s in the job, %s mounted: change the nozzle before printing'
                       % (nozzle_key(selection['nozzle_mm']), mounted['nozzle']))
    if 'plate' in mounted and selection.get('plate') and selection['plate'] != PLATES[mounted['plate']]:
        changes.append('plate %s in the job, %s mounted: change the plate before printing'
                       % (selection['plate'], PLATES[mounted['plate']]))
    # Studio names nozzle variants of one filament "<preset> 0.2 nozzle": same spool.
    loaded = {NOZZLE_VARIANT.sub('', name) for name in mounted.get('loaded_filaments', [])}
    if loaded and selection.get('filament') and NOZZLE_VARIANT.sub('', selection['filament']) not in loaded:
        changes.append('filament %r is not loaded: load it before printing' % selection['filament'])
    return changes


def report(data, selection=None, notes=(), conf=None, path=None):
    if data is None:
        return {'profile': None, 'source': 'built_in_defaults',
                'note': 'No equipment profile: built-in defaults used; b360 equipment set records your setup'}
    return {'profile': str(profile_path(path)), 'source': 'equipment_profile', 'defaults_used': list(notes),
            'physical_changes': physical_changes(data, selection), 'freshness': freshness(data, conf)}


def _printer(data, name, model=None, volume=None):
    if name not in data['printers']:
        if model is None:
            raise ValueError('New printer %s needs --model, for example "Bambu Lab A1"' % name)
        size = volume or BUILD_VOLUMES.get(model)
        if size is None:
            raise ValueError('Unknown build volume for %s; pass --build-volume XxYxZ' % model)
        data['printers'][name] = {'model': model, 'build_volume_mm': list(size), 'nozzles': [], 'plates': []}
    elif model is not None and data['printers'][name]['model'] != model:
        raise ValueError('Printer %s is a %s; use another name for a different model'
                         % (name, data['printers'][name]['model']))
    if volume is not None:
        data['printers'][name]['build_volume_mm'] = list(volume)
    return data['printers'][name]


def own_nozzle(printer, diameter, hardened=None):
    key = nozzle_key(diameter)
    for nozzle in printer['nozzles']:
        if nozzle_key(nozzle['diameter']) == key:
            if hardened is not None:
                nozzle['hardened'] = hardened
            return
    printer['nozzles'].append({'diameter': float(key), 'hardened': bool(hardened)})
    printer['nozzles'].sort(key=lambda n: n['diameter'])


def own_plate(printer, plate):
    key = plate_key(plate)
    if key not in printer['plates']:
        printer['plates'].append(key)


def own_filament(data, preset, color=None):
    for item in data['filaments']:
        if item['preset'] == preset and (color is None or item.get('color') in (None, color)):
            if color:
                item['color'] = color
            return
    data['filaments'].append({'preset': preset, **({'color': color} if color else {})})


def update(data, *, printer=None, model=None, volume=None, nozzle=None, plate=None, slots=None,
           clear_slots=False, add_nozzles=(), hardened=(), add_plates=(), add_filaments=(),
           remove_nozzles=(), remove_plates=(), remove_filaments=(), source='manual'):
    data = data or empty()
    current = data.get('current') or {}
    name = printer or current.get('printer') or (next(iter(data['printers'])) if len(data['printers']) == 1 else None)
    if name is None:
        raise ValueError('Name the printer with --printer (and --model for a new one)')
    target = _printer(data, name, model, volume)
    for diameter in add_nozzles:
        own_nozzle(target, diameter, False)
    for diameter in hardened:
        own_nozzle(target, diameter, True)
    for item in add_plates:
        own_plate(target, item)
    for preset, color in add_filaments:
        own_filament(data, preset, color)
    if data.get('current') is None:
        data['current'] = current = {'printer': name, 'loaded': []}
    if nozzle is not None or plate is not None or slots or clear_slots:
        if current.get('printer') not in (None, name):
            current = {}
        current['printer'] = name
        if nozzle is not None:
            own_nozzle(target, nozzle)
            current['nozzle'] = float(nozzle_key(nozzle))
        if plate is not None:
            own_plate(target, plate)
            current['plate'] = plate_key(plate)
        loaded = {} if clear_slots else {item['slot']: item for item in current.get('loaded', [])}
        for slot, preset, color in slots or ():
            own_filament(data, preset, color)
            loaded[slot] = {'slot': slot, 'preset': preset, **({'color': color} if color else {})}
        current['loaded'] = [loaded[k] for k in sorted(loaded)]
        current.update(updated_at=now(), source=source)
        data['current'] = current
    mounted = data.get('current') or {}
    for diameter in remove_nozzles:
        if mounted.get('printer') == name and mounted.get('nozzle') is not None and \
                nozzle_key(mounted['nozzle']) == nozzle_key(diameter):
            raise ValueError('Cannot remove the mounted nozzle; mount another first')
        target['nozzles'] = [n for n in target['nozzles'] if nozzle_key(n['diameter']) != nozzle_key(diameter)]
    for item in remove_plates:
        if mounted.get('printer') == name and mounted.get('plate') == plate_key(item):
            raise ValueError('Cannot remove the mounted plate; mount another first')
        target['plates'] = [p for p in target['plates'] if p != plate_key(item)]
    for preset in remove_filaments:
        if any(item['preset'] == preset for item in mounted.get('loaded', [])):
            raise ValueError('Cannot remove a loaded filament; unload its slot first')
        data['filaments'] = [item for item in data['filaments'] if item['preset'] != preset]
    structural(data)
    return data


def read_studio_selection(conf=None):
    """Whitelisted read of the Studio GUI selection. Values outside the whitelist are never returned."""
    path = Path(conf or STUDIO_CONF).expanduser()
    if not path.is_file():
        raise ValueError('Bambu Studio configuration not found: %s' % path)
    text = path.read_text(errors='replace')
    end = text.rfind('}')
    if end < 0:
        raise ValueError('Bambu Studio configuration is not JSON')
    try:
        config = json.loads(text[:end + 1])
    except json.JSONDecodeError:
        raise ValueError('Bambu Studio configuration could not be parsed')
    presets = config.get('presets') if isinstance(config.get('presets'), dict) else {}
    machine = presets.get('machine')
    match = MACHINE.match(machine) if isinstance(machine, str) else None
    if not match:
        raise ValueError('Bambu Studio has no recognizable selected printer preset')
    names = presets.get('filaments') or []
    names = [names] if isinstance(names, str) else names
    colors = presets.get('filament_colors') or []
    colors = colors.split(';') if isinstance(colors, str) else colors
    loaded = []
    for slot, preset in enumerate(names, 1):
        if not isinstance(preset, str) or not preset.strip():
            continue
        color = colors[slot - 1] if slot - 1 < len(colors) and isinstance(colors[slot - 1], str) else None
        loaded.append((slot, preset, color[:7] if color and COLOR.match(color) else None))
    plates = config.get('user_bed_type_list') if isinstance(config.get('user_bed_type_list'), dict) else {}
    plate = plates.get(machine)
    try:
        plate = plate_key(plate) if isinstance(plate, str) else None
    except ValueError:
        plate = None
    return {'machine': machine, 'model': match.group('model'), 'nozzle': match.group('nozzle'),
            'loaded': loaded, 'plate_selected_in_gui': plate, 'saved_at': studio_conf_mtime(path),
            'scope': 'Studio GUI selection as last saved; after Sync it mirrors the printer, otherwise it is a manual choice'}


def sync_from_studio(data, printer=None, conf=None):
    seen = read_studio_selection(conf)
    data = data or empty()
    name = printer or next((key for key, value in data['printers'].items() if value['model'] == seen['model']), None)
    name = name or seen['model'].replace('Bambu Lab ', '')
    data = update(data, printer=name, model=seen['model'], nozzle=seen['nozzle'],
                  slots=seen['loaded'], clear_slots=True, source='bambu_studio_gui')
    data['current']['studio_saved_at'] = seen['saved_at']
    return data, seen


def catalog_for(app=None):
    from .studio import locate
    return Presets(locate(app)['profiles'])
