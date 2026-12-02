"""Regression tests for project compatibility, kit composition and dimensional checks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

CLI = Path(__file__).resolve().parents[1] / 'cli'
sys.path.insert(0, str(CLI))
from cad_fit import report_fit
from printbridge.kit import build_kit, load_kit
from printbridge.project import MODEL, MODEL_SETTINGS, SETTINGS, check_requested_settings, compare_projects
from printbridge.studio import inspect_project
from printbridge.toolpaths import inspect_toolpaths, print_evidence


MODEL_XML = '''<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
 <resources>
  <object id="1"><mesh><vertices><vertex x="0" y="0" z="0"/></vertices></mesh></object>
  <object id="2"><components><component objectid="1"/><component objectid="3"
    transform="1 0 0 0 1 0 0 0 1 0 2 0"/></components></object>
  <object id="3"><mesh><vertices><vertex x="0" y="0" z="0"/></vertices></mesh></object>
 </resources><build><item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 20 0 0"/></build>
</model>'''
MODEL_CONFIG = '''<config>
 <object id="1"><metadata key="name" value="Plate"/></object>
 <object id="2"><metadata key="name" value="Bracket"/><metadata key="wall_loops" value="4"/>
  <part id="3" subtype="support_blocker"><metadata key="name" value="Opening"/></part>
 </object>
 <plate><metadata key="plater_id" value="1"/><metadata key="bed_type" value="Supertack Plate"/>
  <model_instance><metadata key="object_id" value="1"/><metadata key="identify_id" value="17"/></model_instance>
  <model_instance><metadata key="object_id" value="2"/><metadata key="identify_id" value="19"/></model_instance>
 </plate>
</config>'''
GCODE = '''; curr_bed_type = Supertack Plate
M190 S45
G90
M83
G1 X20 Y0 Z0.2
; start printing object, unique label id: 19
; FEATURE: Support interface
G1 X22 E0.5
G1 E-0.5
G1 X24 E0.5
G3 X26 Y0 I1 J0 E0.5
; stop printing object
; FEATURE: Brim
G1 X28 E0.5
'''


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def write_json(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def project(self, name, model=MODEL_XML, model_config=MODEL_CONFIG, gcode=GCODE, **settings):
        path = self.root / name
        config = dict(curr_bed_type='Supertack Plate', wall_loops='3', sparse_infill_density='20%',
                      different_settings_to_system=['', 'machine_custom', 'filament_custom'])
        config.update(settings)
        with ZipFile(path, 'w') as archive:
            archive.writestr(MODEL, model)
            archive.writestr(MODEL_SETTINGS, model_config)
            archive.writestr(SETTINGS, json.dumps(config))
            if gcode:
                archive.writestr('Metadata/plate_1.gcode', gcode)
        return path

    def test_round_trip_checks_effective_overrides_plate_and_blocker_geometry(self):
        expected = inspect_project(self.project('before.3mf'))
        actual = inspect_project(self.project('after.3mf', gcode='', curr_bed_type='Cool Plate SuperTack'))
        self.assertTrue(compare_projects(expected, actual)['ok'])
        revised = inspect_project(self.project('changed.3mf',
            model=MODEL_XML.replace('1 0 2 0', '1 0 4 0'),
            model_config=MODEL_CONFIG.replace('value="4"', 'value="2"')
                                     .replace('Supertack Plate', 'Textured PEI Plate')))
        differences = compare_projects(expected, revised)['differences']
        self.assertEqual({item['setting'] for item in differences}, {'wall_loops', 'bed_type', 'modifiers'})
        self.assertIn('object Bracket [1]', {item['scope'] for item in differences})
        self.assertEqual(expected['plates'][0]['gcode_bed']['bed_targets_c'], [45.0])

    def test_project_serialization_changes_only_settings_and_rejects_wrong_value(self):
        path = self.project('project.3mf')
        check_requested_settings(path, {'wall_loops': 3, 'sparse_infill_density': '20%'})
        with ZipFile(path) as archive:
            self.assertEqual(archive.read(MODEL), MODEL_XML.encode())
            self.assertEqual(archive.read('Metadata/plate_1.gcode'), GCODE.encode())
            settings = json.loads(archive.read(SETTINGS))
        self.assertEqual(settings['different_settings_to_system'],
                         ['sparse_infill_density;wall_loops', 'machine_custom', 'filament_custom'])
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'wall_loops'):
            check_requested_settings(path, {'wall_loops': 2})
        self.assertEqual(path.read_bytes(), before)

    def test_round_trip_uses_plate_bounds_instead_of_native_mesh_origin(self):
        source = inspect_project(self.project('before.3mf'))
        recentered = MODEL_XML.replace('<vertex x="0" y="0" z="0"/>',
                                       '<vertex x="0" y="0" z="-2"/>')
        recentered = recentered.replace('<item objectid="1"/>',
                                        '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 2"/>')
        recentered = recentered.replace('1 20 0 0', '1 20 0 2')
        actual = inspect_project(self.project('recentered.3mf', model=recentered))
        self.assertTrue(compare_projects(source, actual)['ok'])
        moved = inspect_project(self.project('moved.3mf', model=recentered.replace('1 20 0 2', '1 20 0 3')))
        self.assertIn('bounds_mm', {item['setting'] for item in compare_projects(source, moved)['differences']})

    def test_manifest_selects_parts_preserves_transform_and_native_blocker(self):
        self.project('source.3mf')
        manifest = {'schema': 1, 'source': 'source.3mf', 'parts': [
            {'name': 'Bracket', 'revision': 'v2', 'quantity': 1, 'modifiers': ['support_blocker'],
             'settings': {'brim_width': 3, 'enable_support': True}},
        ]}
        path = self.write_json('kit.json', manifest)
        _, source, spec = load_kit(path)
        target = self.root / 'kit.3mf'
        inventory = build_kit(source, target, spec, 'Supertack Plate', '0.4')
        report = inspect_project(target)
        self.assertFalse(report['sliced'])
        self.assertEqual(report['plate_settings'][0]['objects'], ['Bracket'])
        self.assertEqual(report['objects'][0]['settings']['enable_support'], '1')
        self.assertEqual(report['objects'][0]['placements'][0][9:12], [20, 0, 0])
        self.assertEqual(report['objects'][0]['modifiers'][0]['bounds_mm'][0][0], [20, 2, 0])
        self.assertEqual(len(inventory[0]['sha256']), 64)
        manifest['parts'][0]['requires'] = ['Plate']
        with self.assertRaisesRegex(ValueError, 'dependencies'):
            load_kit(self.write_json('kit.json', manifest))
        manifest['parts'][0]['requires'] = []
        manifest['parts'][0]['sha256'] = '0' * 64
        _, source, spec = load_kit(self.write_json('kit.json', manifest))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            build_kit(source, self.root / 'wrong.3mf', spec, 'Supertack Plate', '0.4')

    def test_manifest_keeps_only_printable_instances(self):
        model = MODEL_XML.replace('<item objectid="2"', '<item objectid="2" printable="0"/><item objectid="2"')
        config = MODEL_CONFIG.replace('<metadata key="identify_id" value="19"/>',
                                      '<metadata key="instance_id" value="1"/><metadata key="identify_id" value="19"/>')
        source = self.project('project.3mf', model=model, model_config=config)
        target = self.root / 'kit.3mf'
        build_kit(source, target, {'parts': [{'name': 'Bracket', 'revision': 'v1', 'quantity': 1}]},
                  'Supertack Plate', '0.4')
        report = inspect_project(target)
        self.assertEqual(report['plate_settings'][0]['objects'], ['Bracket'])
        self.assertEqual(report['objects'][0]['placements'][0][9:12], [20, 0, 0])

    def test_toolpaths_resolve_object_and_detect_middle_of_lines_and_arcs(self):
        regions = [
            {'name': 'support line', 'object': 'Bracket', 'features': ['Support*'],
             'bounds_mm': [[21, -0.1, 0.19], [21.1, 0.1, 0.21]]},
            {'name': 'retraction recovery', 'features': ['Support*'], 'max_segments': 0,
             'bounds_mm': [[23, -0.1, 0.19], [23.1, 0.1, 0.21]]},
            {'name': 'support arc', 'object': 'Bracket', 'features': ['Support*'], 'min_layers': 1,
             'bounds_mm': [[24.9, -1.1, 0.19], [25.1, -0.9, 0.21]]},
            {'name': 'polygon excludes a line inside its bounding box', 'features': ['Support*'],
             'max_segments': 0, 'bounds_mm': [[20, -1, 0.19], [22, 1, 0.21]],
             'polygon_xy_mm': [[20, 0.1], [22, 0.1], [22, 0.9], [20, 0.9]]},
            {'name': 'unassigned brim', 'features': ['Brim'],
             'bounds_mm': [[27, -0.1, 0.19], [27.1, 0.1, 0.21]]},
            {'name': 'unknown object must not pass absence check', 'object': 'Unknown',
             'features': ['Support*'], 'max_segments': 0, 'bounds_mm': [[0, 0, 0], [1, 1, 1]]},
        ]
        report = inspect_toolpaths(self.project('paths.3mf'), self.write_json('regions.json', regions))
        self.assertFalse(report['ok'])
        self.assertEqual([item['segments'] for item in report['regions']], [1, 0, 1, 0, 1, 0])
        self.assertEqual([item['ok'] for item in report['regions']], [True, True, True, True, True, False])

    def test_support_summary_keeps_unassigned_moves_explicit(self):
        path = self.project('support.3mf', gcode=GCODE + '; FEATURE: Support\nG1 X29 E0.5\n')
        summary = print_evidence(path, inspect_project(path)['plates'])
        self.assertEqual(summary['objects']['Bracket']['support_moves'], 2)
        self.assertEqual(summary['unassigned_support_moves'], 1)
        self.assertEqual(summary['brim_moves'], 1)

    def test_fit_converts_units_and_detects_collision_between_clear_endpoints(self):
        sheet = {'schema': 1, 'unit': 'cm', 'reference': 'Front lower corner', 'dimensions': [
            {'name': 'Width', 'axis': 'Y', 'component': 'Plug', 'reference': 'Outside faces',
             'status': 'provisional', 'value': 0.4},
        ], 'envelopes': [
            {'name': 'Plug', 'reference': 'Connector envelope', 'revision': 'v1', 'status': 'confirmed',
             'bounds': [[0, 0, 0], [1, 1, 1]]},
            {'name': 'Stop', 'reference': 'Inner wall', 'revision': 'v1', 'status': 'confirmed',
             'bounds': [[2, 0, 0], [3, 1, 1]], 'frozen': True},
        ], 'checks': [{'name': 'Stroke', 'kind': 'sweep', 'moving': 'Plug', 'against': 'Stop',
                        'waypoints': [[0, 0, 0], [4, 0, 0]]}]}
        baseline = self.write_json('baseline.json', sheet)
        result = report_fit(baseline, baseline)
        self.assertEqual(result['dimensions'][0]['value_mm'], 4)
        self.assertEqual(result['checks'][0]['intersections'], [{'segment': 1, 'interval': [0.25, 0.75]}])
        self.assertEqual(result['frozen_interfaces'][0]['status'], 'passed')
        sheet['envelopes'][1].update(revision='v2', status='provisional')
        current = self.write_json('current.json', sheet)
        result = report_fit(current, baseline)
        self.assertEqual(result['checks'][0]['status'], 'unverified')
        self.assertEqual(result['frozen_interfaces'][0]['differences'], ['revision changed'])
        run = subprocess.run([sys.executable, str(CLI / 'cad360'), 'fit', str(current)], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(json.loads(run.stdout)['ok'])
