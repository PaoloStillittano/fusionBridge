"""Rule-based combination ranking with synthetic presets, geometry and equipment."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(ROOT / 'tests'))
from printbridge import equipment as eq  # noqa: E402
from printbridge.presets import Presets  # noqa: E402
from printbridge.recommend import parse_needs, recommend  # noqa: E402

A04, A02 = 'Bambu Lab A1 0.4 nozzle', 'Bambu Lab A1 0.2 nozzle'
PLA, PLA02, PETG, TPU, PLACF = ('Bambu PLA Basic @BBL A1', 'Bambu PLA Basic @BBL A1 0.2 nozzle',
                                'Bambu PETG HF @BBL A1', 'Bambu TPU 95A HF @BBL A1', 'Bambu PLA-CF @BBL A1')


def shape(size=(40, 30, 4), contact=1200, over45=0.0, over40=0.0, bridge=0.0, warnings=()):
    def check(paths, overhang):
        area = over45 if overhang == 45 else over40
        regions = [{'kind': 'bridge', 'min_span_mm': bridge}] if bridge else []
        return {'bodies': [{'bbox_mm': {'min': [0, 0, 0], 'max': list(size), 'size': list(size)},
                            'bed_contact_mm2': contact, 'overhang_area_mm2': area,
                            'overhang_regions': regions, 'warnings': list(warnings)}]}
    return check


class RecommendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='recommend-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.presets = self.root / 'profiles'
        for kind in ('machine', 'process', 'filament'):
            (self.presets / kind).mkdir(parents=True)
        self.preset('machine', A04, default_filament_profile=[PLA])
        self.preset('machine', A02, default_filament_profile=[PLA02])
        plates = dict(textured_plate_temp=['65'], hot_plate_temp=['65'], cool_plate_temp=['35'],
                      supertack_plate_temp=['45'])
        self.preset('filament', PLA, filament_id='GFA00', filament_type=['PLA'], compatible_printers=[A04],
                    temperature_vitrification=['45'], required_nozzle_HRC=['3'], **plates)
        self.preset('filament', PLA02, filament_id='GFA00', filament_type=['PLA'], compatible_printers=[A02],
                    temperature_vitrification=['45'], required_nozzle_HRC=['3'], **plates)
        self.preset('filament', PETG, filament_id='GFG02', filament_type=['PETG'], compatible_printers=[A04],
                    temperature_vitrification=['70'], required_nozzle_HRC=['3'],
                    **dict(plates, cool_plate_temp=['0']))
        self.preset('filament', TPU, filament_id='GFU00', filament_type=['TPU'], compatible_printers=[A04],
                    temperature_vitrification=['30'], required_nozzle_HRC=['3'],
                    **dict(plates, supertack_plate_temp=['0']))
        self.preset('filament', PLACF, filament_id='GFA50', filament_type=['PLA-CF'], compatible_printers=[A04],
                    temperature_vitrification=['45'], required_nozzle_HRC=['40'], **plates)
        self.catalog = Presets(self.presets)
        self.profile = eq.update(None, printer='A1', model='Bambu Lab A1', nozzle='0.4', plate='textured',
                                 slots=[(1, PLA, None)], add_nozzles=['0.2'], add_plates=['smooth'],
                                 add_filaments=[(PETG, None)])

    def preset(self, kind, name, **data):
        (self.presets / kind / (name + '.json')).write_text(json.dumps(dict(name=name, instantiation='true', **data)))

    def run_rules(self, needs='', check=None, profile='default', **options):
        return recommend(['part.stl'], parse_needs(needs), self.profile if profile == 'default' else profile,
                         self.catalog, check or shape(), **options)

    def test_mounted_pla_wins_a_plain_part_and_has_a_command(self):
        result = self.run_rules()
        best = result['recommendations'][0]
        self.assertEqual((best['filament'], best['nozzle'], best['plate']), (PLA, '0.4', 'textured'))
        self.assertEqual(best['physical_changes'], [])
        self.assertIn('matches the mounted setup', best['reasons'])
        self.assertEqual(best['command'][:2], ['b360', 'optimize'])
        self.assertIn('--filament', best['command'])
        self.assertEqual(best['supports'], 'none')

    def test_outdoor_impact_prefers_petg_with_its_physical_change(self):
        best = self.run_rules('outdoor,impact')['recommendations'][0]
        self.assertEqual(best['material'], 'PETG')
        self.assertEqual(best['physical_changes'], ['load %s' % PETG])

    def test_fine_detail_uses_the_nozzle_variant_and_excludes_missing_ones(self):
        result = self.run_rules('fine-detail')
        best = result['recommendations'][0]
        self.assertEqual((best['nozzle'], best['filament'], best['owned_as']), ('0.2', PLA02, PLA))
        self.assertEqual(best['purpose'], 'detail')
        self.assertIn('change nozzle to 0.2 mm', best['physical_changes'])
        self.assertEqual(best['physical_changes'], ['change nozzle to 0.2 mm'])  # same spool, other preset
        self.assertTrue(any(e.get('filament') == PETG and 'no installed preset' in e['reason'] for e in result['excluded']))

    def test_small_nozzle_on_a_large_part_is_penalized_without_fine_detail(self):
        result = self.run_rules(check=shape(size=(120, 80, 10)))
        small = [r for r in result['recommendations'] if r['nozzle'] == '0.2']
        self.assertTrue(all('3-4x' in ' '.join(r['cautions']) for r in small))
        self.assertEqual(result['recommendations'][0]['nozzle'], '0.4')

    def test_visible_bottom_selects_smooth_plate_and_warns_petg_release(self):
        best = self.run_rules('visible-bottom')['recommendations'][0]
        self.assertEqual(best['plate'], 'smooth')
        petg = [r for r in self.run_rules('visible-bottom,water', top=20)['recommendations']
                if r['material'] == 'PETG' and r['plate'] == 'smooth'][0]
        self.assertTrue(any('glue stick' in c for c in petg['cautions']))

    def test_service_temperature_excludes_soft_materials(self):
        result = self.run_rules('heat', top=20)
        self.assertEqual({r['material'] for r in result['recommendations']}, {'PETG'})
        self.assertTrue(any('softens near 45' in e['reason'] for e in result['excluded']))
        self.assertEqual(result['service_temp_c'], 60.0)
        self.assertTrue(any('above the service temperature' in r for r in result['recommendations'][0]['reasons']))
        close = self.run_rules('heat', service_temp=65)['recommendations'][0]
        self.assertTrue(any('under 10 C margin' in c for c in close['cautions']))

    def test_flexible_needs_tpu_which_is_not_sliceable_yet(self):
        result = self.run_rules('flexible')
        self.assertFalse(result['ok'])
        self.assertEqual(result['consider_acquiring'][0]['installed_presets_to_consider'], [TPU])
        profile = eq.update(self.profile, add_filaments=[(TPU, None)], add_plates=['supertack'])
        result = self.run_rules('flexible', profile=profile, top=20)
        self.assertTrue(result['ok'])
        self.assertEqual({r['material'] for r in result['recommendations']}, {'TPU'})
        self.assertNotIn('supertack', {r['plate'] for r in result['recommendations']})
        self.assertFalse(result['recommendations'][0]['sliceable_by_b360'])
        self.assertNotIn('command', result['recommendations'][0])

    def test_abrasive_filament_requires_a_hardened_nozzle(self):
        profile = eq.update(self.profile, add_filaments=[(PLACF, None)])
        result = self.run_rules('rigid', profile=profile, top=20)
        self.assertNotIn('PLA-CF', {r['material'] for r in result['recommendations']})
        self.assertTrue(any('hardened nozzle' in e['reason'] for e in result['excluded']))
        hardened = eq.update(profile, hardened=['0.4'])
        result = self.run_rules('rigid', profile=hardened, top=20)
        self.assertIn('PLA-CF', {r['material'] for r in result['recommendations']})

    def test_overhangs_choose_supports_and_no_supports_warns(self):
        best = self.run_rules(check=shape(over45=50, over40=80))['recommendations'][0]
        self.assertEqual(best['supports'], 'tree')
        best = self.run_rules('no-supports', check=shape(over45=50, over40=80))['recommendations'][0]
        self.assertEqual(best['supports'], 'none')
        self.assertTrue(any('reorient' in c for c in best['cautions']))
        petg = [r for r in self.run_rules('water', check=shape(over45=0, over40=30), top=20)['recommendations']
                if r['material'] == 'PETG'][0]
        self.assertEqual(petg['supports'], 'tree')

    def test_tall_narrow_part_prefers_supertack(self):
        profile = eq.update(self.profile, add_plates=['supertack'])
        check = shape(size=(10, 10, 60), contact=100, warnings=['Tall part on a small footprint (60 mm high)'])
        plates = [r['plate'] for r in self.run_rules(check=check, profile=profile, top=20)['recommendations']
                  if r['filament'] == PLA and r['nozzle'] == '0.4']
        self.assertEqual(plates[0], 'supertack')

    def test_oversize_part_missing_profile_and_bad_needs(self):
        result = self.run_rules(check=shape(size=(300, 20, 20)))
        self.assertFalse(result['ok'])
        self.assertIn('does not fit', result['excluded'][0]['reason'])
        result = self.run_rules(profile=None)
        self.assertEqual(result['equipment_source'], 'built_in_defaults')
        self.assertEqual(result['recommendations'][0]['filament'], PLA)
        self.assertEqual(result['recommendations'][0]['physical_changes'], [])
        with self.assertRaises(ValueError):
            parse_needs('outdoor,sparkly')
        missing = self.run_rules('fine-detail,visible-bottom', profile=eq.update(None, printer='A1',
                                 model='Bambu Lab A1', nozzle='0.4', plate='textured', slots=[(1, PLA, None)]))
        self.assertEqual({s.get('missing_equipment') for s in missing['consider_acquiring']},
                         {'0.2 mm nozzle', 'smooth PEI (High Temp) plate'})

    def test_cli_ranks_a_real_mesh(self):
        from test_cad_check import box, write_stl
        stl = write_stl(self.root / 'part.stl', box((0, 0, 0), (40, 30, 4)))
        profile = self.root / 'equipment.json'
        eq.save(self.profile, profile)
        fake = self.root / 'studio'
        fake.write_text('#!/bin/sh\nexit 0\n')
        fake.chmod(0o755)
        env = dict(os.environ, B360_EQUIPMENT=str(profile), BAMBU_STUDIO_PROFILES=str(self.presets))
        done = subprocess.run([sys.executable, str(ROOT / 'cli/b360'), '--app', str(fake), 'recommend', str(stl),
                               '--needs', 'water', '--top', '2'], capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        result = json.loads(done.stdout)
        self.assertEqual(len(result['recommendations']), 2)
        self.assertEqual(result['recommendations'][0]['material'], 'PETG')
        self.assertEqual(result['geometry']['largest_xy_mm'], 40)


if __name__ == '__main__':
    unittest.main()
