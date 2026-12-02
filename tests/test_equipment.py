"""Equipment profile, Studio GUI import and b360 defaults with synthetic presets only."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from printbridge import equipment as eq  # noqa: E402
from printbridge.presets import Presets  # noqa: E402

DEVICE = 'SYNTHETICSERIAL0001'
SECRET = 'EXAMPLE_ACCESS_CODE'


class EquipmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='equipment-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = self.root / 'config/equipment.json'
        self.presets = self.root / 'profiles'
        for kind in ('machine', 'process', 'filament'):
            (self.presets / kind).mkdir(parents=True)
        for nozzle in ('0.4', '0.2'):
            self.preset('machine', 'Bambu Lab A1 %s nozzle' % nozzle)
        self.preset('machine', 'Bambu Lab P1S 0.4 nozzle')
        self.preset('filament', 'Bambu PLA Basic @BBL A1', compatible_printers=['Bambu Lab A1 0.4 nozzle'])
        self.preset('filament', 'Bambu PETG HF @BBL A1', compatible_printers=['Bambu Lab A1 0.4 nozzle'])
        self.preset('filament', 'Bambu PLA Basic @BBL A1 0.2 nozzle', compatible_printers=['Bambu Lab A1 0.2 nozzle'])
        self.catalog = Presets(self.presets)
        self.conf = self.root / 'BambuStudio.conf'

    def preset(self, kind, name, **data):
        (self.presets / kind / (name + '.json')).write_text(json.dumps(dict(name=name, instantiation='true', **data)))

    def studio_conf(self, machine='Bambu Lab A1 0.4 nozzle', filaments=('Bambu PLA Basic @BBL A1',),
                    colors='#FF0000FF'):
        config = {'access_code': {DEVICE: SECRET}, 'ams_filament_ids': {DEVICE: 'GFA00'},
                  'app': {'user_last_selected_machine': DEVICE, 'curr_bed_type': 5},
                  'presets': {'machine': machine, 'filaments': list(filaments), 'filament_colors': colors},
                  'user_bed_type_list': {machine: 'Supertack Plate'}}
        self.conf.write_text(json.dumps(config) + '\n# MD5 checksum 0123456789abcdef\n')

    def base(self):
        return eq.update(None, printer='A1', model='Bambu Lab A1', nozzle='0.4', plate='textured',
                         slots=[(1, 'Bambu PLA Basic @BBL A1', '#000000')], add_nozzles=['0.2'])

    def test_profile_round_trip_and_owned_items_follow_mounting(self):
        data = self.base()
        path = eq.save(data, self.profile)
        self.assertEqual(oct(path.stat().st_mode & 0o777), '0o600')
        loaded = eq.load(self.profile)
        printer = loaded['printers']['A1']
        self.assertEqual(printer['build_volume_mm'], [256, 256, 256])
        self.assertEqual([n['diameter'] for n in printer['nozzles']], [0.2, 0.4])
        self.assertEqual(printer['plates'], ['textured'])
        self.assertEqual(loaded['filaments'], [{'preset': 'Bambu PLA Basic @BBL A1', 'color': '#000000'}])
        self.assertEqual(loaded['current']['source'], 'manual')
        self.assertTrue(eq.validate(loaded, self.catalog)['ok'])

    def test_invalid_changes_are_refused(self):
        data = self.base()
        with self.assertRaises(ValueError):
            eq.update(data, remove_nozzles=['0.4'])
        with self.assertRaises(ValueError):
            eq.update(data, remove_filaments=['Bambu PLA Basic @BBL A1'])
        with self.assertRaises(ValueError):
            eq.update(None, printer='X', model='Unknown printer')
        with self.assertRaises(ValueError):
            eq.update(data, plate='glass')
        with self.assertRaises(ValueError):
            eq.update(data, slots=[(1, 'Bambu PLA Basic @BBL A1', 'red')])
        data['schema'] = 2
        eq.save(self.base(), self.profile)
        self.profile.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            eq.load(self.profile)

    def test_validation_names_unknown_and_incompatible_presets(self):
        data = eq.update(self.base(), slots=[(2, 'Bambu PLA Typo', None)])
        issues = eq.validate(data, self.catalog)['issues']
        self.assertEqual(len([i for i in issues if 'not installed' in i]), 1)
        data = eq.update(self.base(), nozzle='0.2')
        self.assertTrue(any('not compatible' in i for i in eq.validate(data, self.catalog)['issues']))
        other = eq.update(None, printer='P1S', model='Bambu Lab P1S', volume=[256, 256, 256], nozzle='0.4')
        self.assertIn('inventory', eq.validate(other, self.catalog)['notes'][0])

    def test_defaults_prefer_explicit_values_and_refuse_ambiguous_filament(self):
        data = self.base()
        chosen, notes = eq.apply_defaults(data)
        self.assertEqual(chosen, {'nozzle': '0.4', 'plate': 'textured', 'filament': 'Bambu PLA Basic @BBL A1'})
        self.assertEqual(len(notes), 3)
        chosen, _ = eq.apply_defaults(data, plate='smooth', filament='Bambu PETG HF @BBL A1')
        self.assertEqual((chosen['plate'], chosen['filament']), ('smooth', 'Bambu PETG HF @BBL A1'))
        chosen, notes = eq.apply_defaults(data, nozzle='0.2')
        self.assertIsNone(chosen['filament'])
        self.assertIn('not inherited', notes[0])
        two = eq.update(self.base(), slots=[(2, 'Bambu PETG HF @BBL A1', None)])
        with self.assertRaises(ValueError):
            eq.apply_defaults(two)
        self.assertEqual(eq.apply_defaults(two, filament='Bambu PETG HF @BBL A1')[0]['nozzle'], '0.4')
        other = eq.update(None, printer='P1S', model='Bambu Lab P1S', volume=[256, 256, 256], nozzle='0.4')
        self.assertEqual(eq.apply_defaults(other)[0], {'nozzle': None, 'plate': None, 'filament': None})
        self.assertEqual(eq.apply_defaults(None), ({'nozzle': None, 'plate': None, 'filament': None}, []))

    def test_hardened_nozzle_comes_from_the_mounted_printer(self):
        data = self.base()
        self.assertFalse(eq.nozzle_hardened(data, '0.4'))
        data = eq.update(data, hardened=['0.4'])
        self.assertTrue(eq.nozzle_hardened(data, '0.4'))
        self.assertFalse(eq.nozzle_hardened(data, '0.2'))
        self.assertFalse(eq.nozzle_hardened(None, '0.4'))

    def test_physical_changes_compare_job_with_mounted_setup(self):
        data = self.base()
        same = {'printer': 'Bambu Lab A1 0.4 nozzle', 'nozzle_mm': 0.4, 'plate': 'Textured PEI Plate',
                'filament': 'Bambu PLA Basic @BBL A1'}
        self.assertEqual(eq.physical_changes(data, same), [])
        changed = dict(same, nozzle_mm=0.2, plate='High Temp Plate', filament='Bambu PETG HF @BBL A1')
        self.assertEqual(len(eq.physical_changes(data, changed)), 3)
        self.assertEqual(eq.physical_changes(None, changed), [])
        variant = dict(same, nozzle_mm=0.2, filament='Bambu PLA Basic @BBL A1 0.2 nozzle')
        self.assertEqual(len(eq.physical_changes(data, variant)), 1)  # nozzle only: same spool

    def test_freshness_warns_when_stale_or_studio_is_newer(self):
        data = self.base()
        self.assertEqual(eq.freshness(data, self.root / 'absent.conf')['warnings'], [])
        data['current']['updated_at'] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        self.studio_conf()
        warnings = eq.freshness(data, self.conf)['warnings']
        self.assertTrue(any('30 days' in w for w in warnings))
        self.assertTrue(any('newer GUI selection' in w for w in warnings))
        self.assertFalse(eq.freshness(None)['mounted_declared'])

    def test_studio_import_reads_only_whitelisted_selection(self):
        self.studio_conf(filaments=['Bambu PLA Basic @BBL A1', 'Bambu PETG HF @BBL A1'],
                         colors='#FF0000FF;#00FF00FF')
        seen = eq.read_studio_selection(self.conf)
        self.assertEqual((seen['model'], seen['nozzle']), ('Bambu Lab A1', '0.4'))
        self.assertEqual(seen['loaded'], [(1, 'Bambu PLA Basic @BBL A1', '#FF0000'),
                                          (2, 'Bambu PETG HF @BBL A1', '#00FF00')])
        self.assertEqual(seen['plate_selected_in_gui'], 'supertack')
        data, _ = eq.sync_from_studio(self.base(), conf=self.conf)
        self.assertEqual(data['current']['plate'], 'textured')  # the printer does not report the plate
        self.assertEqual(data['current']['source'], 'bambu_studio_gui')
        self.assertEqual(len(data['current']['loaded']), 2)
        text = json.dumps([seen, data])
        self.assertNotIn(DEVICE, text)
        self.assertNotIn(SECRET, text)
        self.conf.write_text('not json')
        with self.assertRaises(ValueError):
            eq.read_studio_selection(self.conf)
        self.studio_conf(machine='Default Printer')
        with self.assertRaises(ValueError):
            eq.read_studio_selection(self.conf)

    def b360(self, *args):
        fake = self.root / 'studio'
        fake.write_text('#!/bin/sh\nexit 0\n')
        fake.chmod(0o755)
        env = dict(os.environ, B360_EQUIPMENT=str(self.profile), BAMBU_STUDIO_PROFILES=str(self.presets))
        done = subprocess.run([sys.executable, str(ROOT / 'cli/b360'), '--app', str(fake), *args],
                              capture_output=True, text=True, env=env)
        return done.returncode, json.loads(done.stdout)

    def test_cli_set_sync_and_refusal_without_saving(self):
        code, result = self.b360('equipment', 'show')
        self.assertEqual((code, result['equipment']), (0, None))
        code, result = self.b360('equipment', 'set', '--printer', 'A1', '--model', 'Bambu Lab A1',
                                 '--nozzle', '0.4', '--plate', 'textured', '--own-plate', 'smooth',
                                 '--slot', '1', 'Bambu PLA Basic @BBL A1', '#112233')
        self.assertEqual(code, 0, result)
        self.assertEqual(result['mounted_defaults']['filament'], 'Bambu PLA Basic @BBL A1')
        before = self.profile.read_text()
        code, result = self.b360('equipment', 'set', '--slot', '2', 'Bambu PLA Typo')
        self.assertEqual(code, 1)
        self.assertIn('not saved', result['error'])
        self.assertEqual(self.profile.read_text(), before)
        self.studio_conf(filaments=['Bambu PETG HF @BBL A1'])
        code, result = self.b360('equipment', 'sync', '--studio-conf', str(self.conf))
        self.assertEqual(code, 0, result)
        self.assertEqual(result['mounted_defaults']['filament'], 'Bambu PETG HF @BBL A1')
        self.assertEqual(result['mounted_defaults']['plate'], 'textured')
        self.assertNotIn(SECRET, self.profile.read_text() + json.dumps(result))

    def test_check_uses_mounted_build_volume(self):
        eq.save(eq.update(None, printer='mini', model='Bambu Lab A1 mini', nozzle='0.4'), self.profile)
        stl = self.root / 'wide.stl'
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_cad_check import box, write_stl
        write_stl(stl, box((0, 0, 0), (200, 10, 10)))
        env = dict(os.environ, B360_EQUIPMENT=str(self.profile), SOLIDCRAFT_CLI='/absent')
        env.pop('CAD360_BED', None)
        done = subprocess.run([sys.executable, str(ROOT / 'cli/cad360'), 'check', str(stl), '--strict'],
                              capture_output=True, text=True, env=env)
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(result['build_volume'], {'mm': [180, 180, 180], 'source': 'equipment profile: mini'})


if __name__ == '__main__':
    unittest.main()
