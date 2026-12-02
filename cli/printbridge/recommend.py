"""Rule-based ranking of owned printer/nozzle/plate/filament combinations for a part.

Inputs are the part geometry (shared mesh precheck), the user's stated needs and the equipment
profile. Facts come from installed Studio presets: material type, nozzle variants, supported
plates, required nozzle hardness and softening temperature. The ranking is explainable, not an
optimum: slice the chosen combinations and review Preview before printing.
"""
import math
import re

from . import equipment as eq
from .presets import PLATES, PURPOSES

NEEDS = {
    'outdoor': 'UV and weather exposure',
    'heat': 'service temperature above about 60 C (or --service-temp)',
    'water': 'wet or humid use',
    'impact': 'knocks and drops',
    'snap-fit': 'clips or parts that flex during assembly',
    'flexible': 'the part itself must be rubbery',
    'rigid': 'stiff, dimensionally precise part',
    'strength': 'loaded part; strength process preset',
    'fine-detail': 'features below 0.8 mm or text below 5 mm',
    'aesthetic': 'visible finish; detail process preset',
    'fast': 'shortest print; draft process preset',
    'visible-bottom': 'the bed face is the visible face',
    'textured-bottom': 'a textured bed face is wanted',
    'no-supports': 'supports must be avoided',
}
PLATE_TEMPERATURE = {'textured': 'textured_plate_temp', 'smooth': 'hot_plate_temp',
                     'cool': 'cool_plate_temp', 'supertack': 'supertack_plate_temp'}
NOZZLE_HRC = {False: 20, True: 55}  # stainless versus hardened steel, Rockwell C
SLICEABLE_TYPES = {'PLA', 'PETG'}
WARPING = {'ASA', 'ABS', 'PC', 'PA', 'PET', 'PPS'}
TARGETS = {'flexible': ['TPU'], 'outdoor': ['PETG', 'ASA'], 'heat': ['PETG', 'ASA', 'PC'],
           'impact': ['PETG'], 'snap-fit': ['PETG'], 'water': ['PETG'], 'rigid': ['PLA']}
CHANGE_COST = {'printer': 1.0, 'nozzle': 2.0, 'plate': 1.0, 'filament': 0.5}


def parse_needs(text):
    needs = [item.strip().lower() for item in (text or '').split(',') if item.strip()]
    unknown = [item for item in needs if item not in NEEDS]
    if unknown:
        raise ValueError('Unknown need(s): %s; choose from %s' % (', '.join(unknown), ', '.join(NEEDS)))
    return list(dict.fromkeys(needs))


def first(value, default=None):
    if isinstance(value, list):
        return value[0] if value else default
    return default if value is None else value


def number(value, default=None):
    try:
        return float(first(value))
    except (TypeError, ValueError):
        return default


def family(material):
    base = re.split(r'[-\s]', material or '')[0].upper()
    return base or 'UNKNOWN'


def abrasive(material):
    return bool(re.search(r'(CF|GF)\b', material or '', re.I))


def geometry(check_45, check_40):
    """Summarize the part as the rules need it, from cad_check results at 45 and 40 degrees."""
    bodies = check_45['bodies']
    lows = [b['bbox_mm']['min'] for b in bodies]
    highs = [b['bbox_mm']['max'] for b in bodies]
    largest = max((max(b['bbox_mm']['size'][:2]) for b in bodies), default=0)
    height = max((b['bbox_mm']['size'][2] for b in bodies), default=0)

    def regions(check, kind=None):
        return [r for b in check['bodies'] for r in b.get('overhang_regions', [])
                if kind is None or r['kind'] == kind]
    return {
        'bodies': len(bodies),
        'largest_xy_mm': round(largest, 2), 'height_mm': round(height, 2),
        'sizes_mm': [b['bbox_mm']['size'] for b in bodies],
        'bed_contact_mm2': round(min(b.get('bed_contact_mm2', 0) for b in bodies), 1) if bodies else 0,
        'overhang_mm2_45': round(sum(b.get('overhang_area_mm2', 0) for b in bodies), 1),
        'overhang_mm2_40': round(sum(b.get('overhang_area_mm2', 0) for b in check_40['bodies']), 1),
        'longest_bridge_mm': round(max((r['min_span_mm'] for r in regions(check_45, 'bridge')), default=0), 2),
        'tall_narrow': any('Tall part on a small footprint' in w for b in bodies for w in b['warnings']),
        'integrity_warnings': [w for b in bodies for w in b['warnings']
                               if 'not closed' in w or 'oriented' in w or 'mid-air' in w or 'inward' in w],
        'bounds': [lows, highs],
    }


def fits(size_list, volume):
    x, y, z = volume
    return all(s[2] <= z and ((s[0] <= x and s[1] <= y) or (s[0] <= y and s[1] <= x)) for s in size_list)


def inventory(profile, catalog):
    """Owned equipment, or a minimal built-in A1 setup when no profile exists."""
    if profile and profile.get('printers'):
        filaments = [item['preset'] for item in profile['filaments']]
        current = profile.get('current') or {}
        filaments += [item['preset'] for item in current.get('loaded', [])]
        return profile, list(dict.fromkeys(filaments)), None
    machine, _ = catalog.resolve('machine', 'Bambu Lab A1 0.4 nozzle')
    built_in = {'schema': eq.SCHEMA, 'printers': {'A1': {
        'model': 'Bambu Lab A1', 'build_volume_mm': eq.BUILD_VOLUMES['Bambu Lab A1'],
        'nozzles': [{'diameter': 0.4, 'hardened': False}], 'plates': ['textured']}},
        'filaments': [], 'current': None}
    return built_in, [machine['default_filament_profile'][0]], (
        'No equipment profile: ranked the built-in A1 0.4 / textured / default filament only')


def variant(catalog, preset, machine):
    """The owned filament's preset for this machine and nozzle (same filament_id), if installed."""
    config, _ = catalog.resolve('filament', preset)
    compatible = config.get('compatible_printers', [])
    if not compatible or machine in compatible:
        return preset, config
    identifier = config.get('filament_id')
    if not identifier:
        return None, config
    for name, (data, _) in sorted(catalog.index['filament'].items()):
        if str(data.get('instantiation', 'false')).lower() != 'true':
            continue
        if data.get('filament_id', None) not in (None, identifier):
            continue
        resolved, _ = catalog.resolve('filament', name)
        if resolved.get('filament_id') == identifier and machine in resolved.get('compatible_printers', []):
            return name, resolved
    return None, config


def evaluate(combo, config, needs, shape, service_temp, mounted):
    """Score one combination. Returns (score, reasons, cautions, blockers, purpose, supports)."""
    material = first(config.get('filament_type'), 'UNKNOWN')
    fam = family(material)
    nozzle = combo['nozzle']
    plate = combo['plate']
    open_frame = 'A1' in combo['model']
    score, reasons, cautions, blockers = 0.0, [], [], []

    def add(points, text, caution=False):
        nonlocal score
        score += points
        (cautions if caution else reasons).append(text)

    if first(config.get('filament_is_support')) == '1':
        blockers.append('support material, not a part material')
    plate_temperature = number(config.get(PLATE_TEMPERATURE[plate]), None)
    if plate_temperature == 0:
        blockers.append('%s does not support the %s plate' % (combo['filament'], PLATES[plate]))
    required = number(config.get('required_nozzle_HRC'), 0)
    if required > NOZZLE_HRC[combo['hardened']]:
        blockers.append('abrasive %s needs a hardened nozzle' % material)
    if 'flexible' in needs and fam != 'TPU':
        blockers.append('flexible part needs TPU')
    if 'fine-detail' in needs and nozzle >= 0.6:
        blockers.append('%.1f mm nozzle cannot resolve fine detail' % nozzle)
    softening = number(config.get('temperature_vitrification'))
    if service_temp is not None and softening is not None:
        if softening < service_temp:
            blockers.append('%s softens near %g C, below the %g C service temperature' % (material, softening, service_temp))
        elif softening < service_temp + 10:
            add(-1, 'softening point %g C leaves under 10 C margin' % softening, True)
        else:
            add(1, 'softening point %g C above the service temperature' % softening)

    if fam == 'PLA' and not needs & {'outdoor', 'heat', 'impact', 'snap-fit', 'flexible'}:
        add(1, 'PLA: easiest to print, rigid and precise')
    if 'outdoor' in needs:
        add({'ASA': 4, 'PETG': 2, 'TPU': 0}.get(fam, -3), {
            'ASA': 'ASA resists UV best', 'PETG': 'PETG tolerates outdoor use',
            'TPU': 'TPU is acceptable outdoors'}.get(fam, '%s degrades or creeps outdoors' % material),
            fam not in ('ASA', 'PETG', 'TPU'))
    if 'water' in needs and fam in ('PETG', 'PLA'):
        add(2 if fam == 'PETG' else -1, 'PETG handles moisture well' if fam == 'PETG'
            else 'PLA absorbs moisture and creeps in wet use', fam == 'PLA')
    if needs & {'impact', 'snap-fit'}:
        if fam == 'PETG':
            add(3, 'PETG forgives impact and repeated flexing')
        elif fam == 'PLA':
            add(-2, 'PLA is brittle for impact or snap fits: thicker beams, small deflection', True)
        elif fam == 'TPU' and 'impact' in needs:
            add(1, 'TPU absorbs impact')
        if abrasive(material) and 'snap-fit' in needs:
            add(-1, 'fibre-filled filament is brittle in snap fits', True)
    if 'rigid' in needs:
        if fam == 'PLA':
            add(2 + (1 if abrasive(material) else 0), 'PLA%s is stiff and dimensionally accurate'
                % (' with fibre' if abrasive(material) else ''))
        elif fam == 'PETG':
            add(-1, 'PETG prints slightly oversize and strings: loosen fits by 0.05 mm', True)
        elif fam == 'TPU':
            add(-4, 'TPU is not rigid', True)
    if fam == 'TPU' and 'flexible' not in needs and 'impact' not in needs:
        add(-3, 'TPU only when flexibility is required', True)
    if fam in WARPING and open_frame:
        add(-2, '%s warps and emits fumes on an open-frame printer' % material, True)

    if 'fine-detail' in needs:
        if nozzle <= 0.2:
            add(4, '0.2 mm nozzle resolves small features')
            if shape['largest_xy_mm'] > 50:
                add(0, '0.2 mm nozzle takes about 3-4x longer on a %.0f mm part' % shape['largest_xy_mm'], True)
        elif nozzle < 0.6:
            add(-3, '0.4 mm nozzle limits features to about 0.8 mm', True)
    elif nozzle <= 0.2 and shape['largest_xy_mm'] > 50:
        add(-3, '0.2 mm nozzle takes about 3-4x longer on a %.0f mm part' % shape['largest_xy_mm'], True)
    if 'fast' in needs and nozzle >= 0.6:
        add(2, '%.1f mm nozzle prints faster' % nozzle)
    elif 'fast' in needs and nozzle <= 0.2:
        add(-3, '0.2 mm nozzle is the slowest choice', True)

    if 'visible-bottom' in needs:
        add(3 if plate == 'smooth' else -1, 'smooth PEI gives a glossy visible bottom' if plate == 'smooth'
            else '%s leaves a %s bottom' % (PLATES[plate], 'textured' if plate == 'textured' else 'matte'),
            plate != 'smooth')
        if plate == 'smooth' and fam == 'PETG':
            add(0, 'use glue stick as release agent for PETG on smooth PEI', True)
    if 'textured-bottom' in needs:
        add(3 if plate == 'textured' else -1, 'textured PEI bottom' if plate == 'textured'
            else 'not the textured plate', plate != 'textured')
    if shape['tall_narrow']:
        add(2 if plate == 'supertack' else 0, 'SuperTack holds a tall, narrow footprint' if plate == 'supertack'
            else 'tall narrow part: keep the automatic brim', plate != 'supertack')
    if shape['bed_contact_mm2'] > 10000 and fam in WARPING | {'PETG'}:
        add(0, 'large flat footprint in %s: round bed corners, consider a brim' % material, True)

    threshold_area = shape['overhang_mm2_40'] if fam in ('PETG', 'TPU') else shape['overhang_mm2_45']
    if 'no-supports' in needs:
        supports = 'none'
        if threshold_area > 0:
            add(-2, '%.0f mm2 of overhang without supports: reorient or redesign' % threshold_area, True)
    else:
        supports = 'tree' if threshold_area > 0 else 'none'
    if threshold_area > 0 and fam == 'PETG':
        add(-1, 'PETG supports bond hard to the part; overhangs above 40 deg', True)
    if shape['longest_bridge_mm'] > (8 if fam == 'PETG' else 10):
        add(-1, 'bridge of %.0f mm exceeds what %s spans cleanly' % (shape['longest_bridge_mm'], material), True)

    changes = []
    if mounted:
        if combo['printer'] != mounted.get('printer'):
            changes.append('use printer %s' % combo['printer'])
        if 'nozzle' in mounted and eq.nozzle_key(nozzle) != mounted['nozzle']:
            changes.append('change nozzle to %s mm' % eq.nozzle_key(nozzle))
        if 'plate' in mounted and plate != mounted['plate']:
            changes.append('change plate to %s' % PLATES[plate])
        # Nozzle variants of one filament share the spool: compare the owned preset.
        if combo['owned_as'] not in mounted.get('loaded_filaments', []):
            changes.append('load %s' % combo['owned_as'])
        for text in changes:
            score -= CHANGE_COST[text.split()[1] if text.startswith('change') else
                                 'printer' if text.startswith('use') else 'filament']
        if not changes:
            reasons.append('matches the mounted setup')

    purpose = ('strength' if 'strength' in needs else 'detail' if needs & {'fine-detail', 'aesthetic'}
               else 'draft' if 'fast' in needs else 'balanced')
    return round(score, 2), reasons, cautions, blockers, purpose, supports, changes, material


def recommend(paths, needs, profile, catalog, check, service_temp=None, top=3):
    needs = set(needs)
    if 'heat' in needs and service_temp is None:
        service_temp = 60.0
    shape = geometry(check(paths, 45.0), check(paths, 40.0))
    data, owned, note = inventory(profile, catalog)
    mounted = eq.defaults(profile) if profile else {}
    ranked, excluded = [], []
    for printer_name, printer in sorted(data['printers'].items()):
        if not fits(shape['sizes_mm'], printer['build_volume_mm']):
            excluded.append({'printer': printer_name, 'reason': 'part does not fit the %s build volume'
                             % 'x'.join('%g' % v for v in printer['build_volume_mm'])})
            continue
        for nozzle in printer.get('nozzles', []):
            diameter = float(nozzle['diameter'])
            machine = eq.machine_preset(printer['model'], diameter)
            if machine not in catalog.index['machine']:
                excluded.append({'printer': printer_name, 'nozzle': diameter, 'reason': 'no installed %s preset' % machine})
                continue
            for plate in printer.get('plates', []) or ['textured']:
                for preset in owned:
                    if preset not in catalog.index['filament']:
                        continue
                    name, config = variant(catalog, preset, machine)
                    combo = {'printer': printer_name, 'model': printer['model'], 'nozzle': diameter,
                             'hardened': bool(nozzle.get('hardened')), 'plate': plate,
                             'filament': name or preset, 'owned_as': preset}
                    if name is None:
                        excluded.append({'printer': printer_name, 'nozzle': diameter, 'plate': plate, 'filament': preset,
                                         'reason': 'no installed preset of this filament for %s' % machine})
                        continue
                    score, reasons, cautions, blockers, purpose, supports, changes, material = evaluate(
                        combo, config, needs, shape, service_temp, mounted)
                    entry = {'printer': printer_name, 'model': printer['model'], 'nozzle': eq.nozzle_key(diameter),
                             'plate': plate, 'filament': name, 'owned_as': preset, 'material': material}
                    if blockers:
                        excluded.append(dict(entry, reason='; '.join(blockers)))
                        continue
                    sliceable = (printer['model'] in eq.SLICING_MODELS and eq.nozzle_key(diameter) in PURPOSES
                                 and material in SLICEABLE_TYPES)
                    entry.update(score=score, purpose=purpose, supports=supports, physical_changes=changes,
                                 reasons=reasons, cautions=cautions, sliceable_by_b360=sliceable)
                    if sliceable:
                        entry['command'] = ['b360', 'optimize', *paths, '--out', 'NEW_JOB_DIRECTORY',
                                            '--nozzle', eq.nozzle_key(diameter), '--plate', plate,
                                            '--filament', name, '--purpose', purpose, '--supports',
                                            'none' if supports == 'none' else 'auto']
                    ranked.append(entry)
    ranked.sort(key=lambda e: (-e['score'], len(e['physical_changes']), e['filament'], e['nozzle'], e['plate']))
    for index, entry in enumerate(ranked, 1):
        entry['rank'] = index
    suggestions = []
    owned_families = {family(e['material']) for e in ranked}
    hardened = any(n.get('hardened') for pr in data['printers'].values() for n in pr.get('nozzles', []))
    machine = eq.machine_preset('Bambu Lab A1', mounted.get('nozzle', '0.4'))
    for need in sorted(needs & TARGETS.keys()):
        if owned_families & set(TARGETS[need]):
            continue
        names = []
        for name, (raw, _) in sorted(catalog.index['filament'].items()):
            if str(raw.get('instantiation', 'false')).lower() != 'true':
                continue
            config, _ = catalog.resolve('filament', name)
            fam = family(first(config.get('filament_type')))
            if (fam in TARGETS[need] and machine in config.get('compatible_printers', []) and
                    number(config.get('required_nozzle_HRC'), 0) <= NOZZLE_HRC[hardened]):
                names.append((TARGETS[need].index(fam), not name.startswith('Bambu'), name))
        suggestions.append({'need': need, 'missing_material': TARGETS[need],
                            'installed_presets_to_consider': [n for _, _, n in sorted(names)[:3]]})
    nozzles = [float(n['diameter']) for pr in data['printers'].values() for n in pr.get('nozzles', [])]
    plates = {pl for pr in data['printers'].values() for pl in pr.get('plates', [])}
    if 'fine-detail' in needs and not any(d <= 0.2 for d in nozzles):
        suggestions.append({'need': 'fine-detail', 'missing_equipment': '0.2 mm nozzle'})
    if 'visible-bottom' in needs and 'smooth' not in plates:
        suggestions.append({'need': 'visible-bottom', 'missing_equipment': 'smooth PEI (High Temp) plate'})
    return {
        'ok': bool(ranked), 'needs': sorted(needs), 'service_temp_c': service_temp,
        'geometry': {k: v for k, v in shape.items() if k not in ('bounds', 'sizes_mm')},
        'equipment_source': 'built_in_defaults' if note else 'equipment_profile', 'note': note,
        'recommendations': ranked[:top], 'candidates_ranked': len(ranked),
        'excluded': excluded[:20], 'excluded_count': len(excluded), 'consider_acquiring': suggestions,
        **({} if ranked else {'error': 'No owned combination satisfies the part and needs'}),
        'limits': ('Rule-based ranking from geometry, presets and stated needs. It does not measure wall '
                   'thickness or strength; slice the top choices, compare estimates and review Preview.'),
    }
