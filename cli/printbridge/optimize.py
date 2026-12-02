"""Prepare and compare single-plate print jobs from finished CAD exports."""
import json
import math
from pathlib import Path
from zipfile import ZipFile

from .jobs import prepare
from .presets import PLATES, PROCESS_KEYS, PURPOSES, Presets, configuration, normalize_plate
from .project import MODEL_SETTINGS, SETTINGS, normalized
from .studio import inspect_project, locate, sha256
from .toolpaths import inspect_toolpaths, print_evidence, read_regions


PROCESS_INTENT = {'layer_height', 'wall_loops', 'sparse_infill_density', 'sparse_infill_pattern',
                  'top_shell_layers', 'bottom_shell_layers'}
PER_PART = {'layer_height', 'wall_loops', 'sparse_infill_density'}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def read_intent(path):
    if path is None:
        return {}
    data = json.loads(Path(path).expanduser().read_text())
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('parts'), dict):
        raise ValueError('Part intent requires schema 1 and a parts object keyed by file or object name')
    for key, specification in data['parts'].items():
        if not key.strip() or not isinstance(specification, dict) or specification.keys() - {'purpose', 'settings'}:
            raise ValueError(f'Invalid part intent for {key}')
        purpose = specification.get('purpose', 'balanced')
        values = specification.get('settings', {})
        if (purpose not in PURPOSES['0.4'] or not isinstance(values, dict) or values.keys() - PROCESS_KEYS or
                any(type(x) not in (str, int, float, bool) or x == '' or
                    (type(x) is float and not math.isfinite(x)) for x in values.values())):
            raise ValueError(f'Invalid purpose or process settings for {key}')
    return data['parts']


def native_project(files):
    project = None
    for path in files:
        if path.suffix.lower() != '.3mf':
            continue
        with ZipFile(path) as archive:
            if {SETTINGS, MODEL_SETTINGS} <= set(archive.namelist()):
                if len(files) != 1:
                    raise ValueError('Pass an existing native Bambu project by itself to preserve its layout')
                project = inspect_project(path)
    return project


def objects_on_plate(report):
    if len(report['plate_settings']) != 1:
        raise ValueError('Automatic per-part optimization requires a single Bambu plate')
    objects = [obj for obj in report['objects'] if obj['placements']]
    if not objects or len({obj['name'] for obj in objects}) != len(objects):
        raise ValueError('Automatic per-part optimization requires unique printable object names')
    return objects


def part_manifest(path, project, updates=None):
    source = Path(project['path'])
    parts = []
    for obj in objects_on_plate(project):
        name = obj['name']
        settings = {k: v for k, v in obj['settings'].items() if k in PROCESS_KEYS}
        settings.update((updates or {}).get(name, {}))
        parts.append({'name': name, 'revision': 'imported', 'quantity': len(obj['placements']),
                      'settings': settings, 'modifiers': [m['type'] for m in obj['modifiers']]})
    write_json(path, {'schema': 1, 'source': str(source), 'source_sha256': sha256(source), 'parts': parts})
    return path


def settings_for_intent(project, job, intents, files, native, app):
    objects = objects_on_plate(project)
    names = {obj['name'] for obj in objects}
    source_names = {name: [name] for name in names}
    if not native:
        for index, path in enumerate(files, 1):
            imported = f'{index:02d}-{path.name}'
            matches = [obj['name'] for obj in objects
                       if obj['name'] == imported or imported in obj.get('source_files', ())]
            if len(files) == len(objects) == 1:
                matches = [objects[0]['name']]
            if matches and sum(file.name == path.name for file in files) == 1:
                source_names.setdefault(path.name, matches)
    options, causes = {}, {}
    if not intents:
        return options, causes
    nozzle = str(job['selection']['nozzle_mm'])
    catalog = Presets(locate(app)['profiles']) if any('purpose' in value for value in intents.values()) else None
    for name, specification in intents.items():
        if name not in source_names:
            raise ValueError(f'Unknown or ambiguous part {name}; imported names: {", ".join(sorted(names))}')
        values = {}
        if 'purpose' in specification:
            selected = configuration(catalog, nozzle, specification['purpose'],
                                     filament=job['selection']['filament'],
                                     hardened=job['selection'].get('nozzle_type') == 'hardened_steel')
            values.update({k: selected['process'][k] for k in sorted(PROCESS_INTENT & selected['process'].keys())})
        values.update(specification.get('settings', {}))
        for imported in source_names[name]:
            if imported in options:
                raise ValueError(f'More than one intent names {imported}')
            options[imported] = values
            causes[imported] = {'purpose': specification.get('purpose'),
                                'rationale': ['explicit part intent: ' + specification.get('purpose', 'settings')]}
    return options, causes


def brim_check(obj, objects, project_settings):
    lower, upper = obj['bounds_mm'][0]
    neighbor_bounds = []
    for part in objects:
        if part['name'] == obj['name']:
            continue
        pad = max(3.5, float(part['settings'].get('brim_width', project_settings.get('brim_width', 5))))
        neighbor_bounds.extend((lo, hi, pad) for lo, hi in part['bounds_mm'])
    for axis in range(2):
        for edge, direction in ((lower[axis], -1), (upper[axis], 1)):
            start, stop = list(lower), list(upper)
            start[axis], stop[axis] = sorted((edge + 0.2 * direction, edge + 3.5 * direction))
            start[2], stop[2] = 0, 0.4
            if any(all(lo[i] - pad <= stop[i] and hi[i] + pad >= start[i] for i in range(2))
                   for lo, hi, pad in neighbor_bounds):
                continue
            return {'name': f'Automatic brim for {obj["name"]}', 'features': ['Brim'], 'bounds_mm': [start, stop]}
    return None


def automatic_settings(project, evidence, native, locked, automatic_supports, nozzle):
    settings, reasons, brim_regions = {}, {}, []
    objects = objects_on_plate(project)
    for obj in objects:
        name = obj['name']
        effective = {**project['settings'], **obj['settings']}
        protected = set(locked.get(name, {}))
        obj_evidence = evidence['objects'].get(name, {})
        values = {key: effective[key] for key in sorted(PER_PART & effective.keys())
                  if key not in obj['settings']}
        reasons[name] = []
        if not native and not obj['modifiers'] and automatic_supports and 'enable_support' not in protected:
            if (normalized(effective.get('enable_support')) == '1' and
                    normalized(effective.get('support_remove_small_overhang')) == '0' and
                    obj_evidence.get('model_moves', 0) > 0 and obj_evidence.get('support_moves') == 0 and
                    evidence['unassigned_support_moves'] == 0):
                values['enable_support'] = '0'
                reasons[name].append('no support deposition in the reference slice, with small overhangs enabled')
            elif obj_evidence.get('support_moves', 0):
                reasons[name].append('support deposition observed in the reference slice')
            elif normalized(effective.get('enable_support')) == '1':
                reasons[name].append('support evidence incomplete; retained the reference setting')
        if (not native and not obj['modifiers'] and len(obj['bounds_mm']) == 1 and
                not {'brim_type', 'brim_width'} & protected and
                effective.get('brim_type') in ('auto_brim', 'no_brim') and
                obj_evidence.get('model_moves', 0) > 0):
            lower, upper = obj['bounds_mm'][0]
            width = min(upper[0] - lower[0], upper[1] - lower[1])
            height = upper[2] - lower[2]
            if abs(lower[2]) <= 0.02 and 0 < width <= 20 * nozzle and height >= 2 * width:
                region = brim_check(obj, objects, project['settings'])
                if region:
                    values.update(brim_type='outer_only', brim_width='3')
                    reasons[name].append('tall part with a narrow bounding footprint; trial outer brim of 3 mm')
                    brim_regions.append(region)
                else:
                    reasons[name].append('nearby objects prevent independent brim verification')
        if values:
            settings[name] = values
    return settings, reasons, brim_regions


def estimate(project):
    return {'seconds': sum(plate['estimated_seconds'] for plate in project['plates'])
                       if all(plate.get('estimated_seconds') is not None for plate in project['plates']) else None,
            'grams': sum(plate['filament_grams'] for plate in project['plates'])
                     if all(plate.get('filament_grams') is not None for plate in project['plates']) else None,
            'warnings': [{'plate': plate['index'], **warning} for plate in project['plates']
                         for warning in plate.get('warnings', [])]}


def lost_support(before, after, allowed=()):
    return sorted(name for name, counts in before['objects'].items()
                  if name not in allowed and counts['support_moves'] > 0 and
                  not after['objects'].get(name, {}).get('support_moves'))


def candidate_issues(reference, proposal, before, after, has_brim=False):
    issues = []
    existing = {json.dumps(warning, sort_keys=True) for warning in reference['warnings']}
    if any(json.dumps(warning, sort_keys=True) not in existing for warning in proposal['warnings']):
        issues.append('the trial introduced slicer warnings')
    if not after['total_moves']:
        issues.append('the trial has no verifiable extrusion moves')
    lost = lost_support(before, after)
    if lost:
        issues.append('the trial lost observed support on ' + ', '.join(lost))
    if (before['unassigned_support_moves'] and not after['unassigned_support_moves'] and
            not any(counts['support_moves'] for counts in after['objects'].values())):
        issues.append('the trial lost previously unassigned support extrusion')
    if not has_brim:
        for key, tolerance in (('seconds', 5), ('grams', 0.05)):
            if reference[key] is None or proposal[key] is None or proposal[key] > reference[key] + tolerance:
                issues.append(f'the trial did not preserve the reference estimate for {key}')
    return issues


def optimize(inputs, out, *, parts=None, regions=None, app=None, nozzle=None, plate=None, filament=None,
             process=None, purpose=None, supports=None, orientation='preserve', timeout=600, overrides=None,
             hardened=False):
    files = [Path(item).expanduser().resolve() for item in inputs]
    if not files:
        raise ValueError('Provide finished STL/3MF exports or one native Studio project')
    intents = read_intent(parts)
    critical = read_regions(Path(regions).expanduser()) if regions else []
    dest = Path(out).expanduser().resolve()
    if dest.exists():
        raise ValueError('Output directory already exists; use a new optimization directory')
    native = native_project(files)
    source_options = {}
    if native:
        if orientation != 'preserve':
            raise ValueError('An existing Bambu project must preserve its orientation and layout')
        objects_on_plate(native)
        source_options = native['settings']
        if len(source_options.get('filament_settings_id', [])) != 1:
            raise ValueError('Automatic optimization supports one filament per native Studio project')
        plate = plate or next((key for key, name in PLATES.items()
                              if name == normalize_plate(source_options.get('curr_bed_type'))), None)
        if plate is None:
            raise ValueError('The native 3MF does not specify a supported plate; choose --plate explicitly')
        machine = source_options.get('printer_settings_id')
        if machine not in (None, 'Bambu Lab A1 0.4 nozzle', 'Bambu Lab A1 0.2 nozzle') and nozzle is None:
            raise ValueError('Optimization targets Bambu A1; select an A1 nozzle explicitly to change print setup')
    settings = dict(overrides or {})
    if native and process is None and purpose is None:
        # Honor the known global print settings, while the kit carries existing local overrides and modifiers.
        for key in sorted((PROCESS_KEYS - {'enable_support', 'support_type'}) & source_options.keys()):
            settings.setdefault(key, source_options[key])
    if not native and supports in (None, 'auto'):
        settings.setdefault('support_remove_small_overhang', '0')
    default_supports = 'tree'
    if native:
        support_type = source_options.get('support_type')
        if (supports is None and normalized(source_options.get('enable_support')) == '1' and
                support_type not in (None, 'tree(auto)', 'normal(auto)')):
            raise ValueError('Choose --supports explicitly for a native project with a custom support mode')
        default_supports = ('none' if normalized(source_options.get('enable_support')) == '0' else
                            'tree' if support_type == 'tree(auto)' else 'auto')
    options = {'app': app, 'nozzle': nozzle or normalized((source_options.get('nozzle_diameter') or ['0.4'])[0]),
               'plate': plate or 'textured', 'filament': filament or (source_options.get('filament_settings_id') or [None])[0],
               'process': process or (source_options.get('print_settings_id') if purpose is None else None),
               'purpose': purpose or 'balanced', 'supports': supports or default_supports,
               'overrides': settings, 'timeout': timeout, 'hardened': hardened}
    if options['nozzle'] not in PURPOSES:
        raise ValueError('Automatic optimization supports A1 nozzles of 0.4 or 0.2 mm')
    dest.mkdir(parents=True, exist_ok=False)
    report_path = dest / 'optimization.json'
    report = {'ok': False, 'runs': {}, 'parts': [], 'selected_stage': None, 'requested_part_intent': intents}

    def stage(name, project=None, updates=None):
        job = (prepare(files, dest / name, orientation=orientation, **options) if project is None else
               prepare([], dest / name, kit=part_manifest(dest / f'{name}-parts.json', project, updates), **options))
        actual = job['project']
        metrics = estimate(actual)
        evidence = print_evidence(actual['path'], actual['plates'])
        report['runs'][name] = {'project': actual['path'], **metrics, 'toolpaths': evidence}
        return job, metrics, evidence

    def verify_regions(path, filename, limits):
        if not limits:
            return None
        spec = dest / filename
        write_json(spec, limits)
        return inspect_toolpaths(path, spec)

    try:
        job, metrics, evidence = stage('reference', native)
        reference = 'reference'
        explicit, rationale = settings_for_intent(job['project'], job, intents, files, native, app)
        if any(explicit.values()):
            reference = 'configured'
            previous = evidence
            job, metrics, evidence = stage(reference, job['project'], explicit)
            disabled = {name for name, values in explicit.items() if normalized(values.get('enable_support')) == '0'}
            lost = lost_support(previous, evidence, disabled)
            if lost:
                raise ValueError('Configured settings lost observed support on ' + ', '.join(lost))
        selected, selected_job = reference, job
        rules, reasons, brims = automatic_settings(job['project'], evidence, native, explicit,
                                                   supports in (None, 'auto'), float(options['nozzle']))
        if rules:
            try:
                trial, trial_metrics, trial_evidence = stage('trial', job['project'], rules)
                problems = candidate_issues(metrics, trial_metrics, evidence, trial_evidence, bool(brims))
                results = verify_regions(trial['project']['path'], 'trial-regions.json', critical + brims)
                if results:
                    report['runs']['trial']['regions'] = results
                    if not results['ok']:
                        problems.append('the trial failed a toolpath region check')
                if problems:
                    report['trial_rejected'] = problems
                else:
                    selected, selected_job = 'trial', trial
            except (ValueError, OSError) as error:
                report['trial_rejected'] = [str(error)]
        result = selected_job['project']
        checked = verify_regions(result['path'], 'selected-regions.json', critical)
        if checked:
            report['regions'] = checked
            if not checked['ok']:
                raise ValueError('The selected project failed a required toolpath region check')
        report['parts'] = [
            {'name': obj['name'], 'purpose': rationale.get(obj['name'], {}).get('purpose') or
                                                ('preserved' if native else options['purpose']),
             'settings': {k: v for k, v in sorted({**result['settings'], **obj['settings']}.items())
                          if k in PROCESS_KEYS},
             'rationale': rationale.get(obj['name'], {}).get('rationale', []) +
                          (reasons.get(obj['name'], []) if selected == 'trial' else ['reference settings retained'])}
            for obj in objects_on_plate(result)]
        report.update(ok=True, job=str(dest / selected), project=result['path'], selected_stage=selected,
                      status=selected_job['status'], cloud_state=selected_job['cloud_state'],
                      verification='sliced and checked locally; visual and physical review pending',
                      report=str(report_path))
    except (ValueError, OSError) as error:
        report['error'] = str(error)
        raise
    finally:
        write_json(report_path, report)
    return report
