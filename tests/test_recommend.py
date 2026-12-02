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
from printbridge.recommend import compare, parse_needs, recommend  # noqa: E402

A04, A02 = 'Bambu Lab A1 0.4 nozzle', 'Bambu Lab A1 0.2 nozzle'
PLA, PLA02, PETG, TPU, PLACF = ('Bambu PLA Basic @BBL A1', 'Bambu PLA Basic @BBL A1 0.2 nozzle',
                                'Bambu PETG HF @BBL A1', 'Bambu TPU 95A HF @BBL A1', 'Bambu PLA-CF @BBL A1')
ASA = 'Bambu ASA @BBL A1 0.4 nozzle'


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
        self.preset('filament', ASA, filament_id='GFB01', filament_type=['ASA'], compatible_printers=[A04],
                    temperature_vitrification=['100'], required_nozzle_HRC=['3'], **plates)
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

    def test_flexible_needs_tpu_fed_from_the_external_spool(self):
        result = self.run_rules('flexible')
        self.assertFalse(result['ok'])
        self.assertEqual(result['consider_acquiring'][0]['installed_presets_to_consider'], [TPU])
        profile = eq.update(self.profile, add_filaments=[(TPU, None)], add_plates=['supertack'])
        result = self.run_rules('flexible', profile=profile, top=20)
        self.assertTrue(result['ok'])
        self.assertEqual({r['material'] for r in result['recommendations']}, {'TPU'})
        self.assertNotIn('supertack', {r['plate'] for r in result['recommendations']})
        best = result['recommendations'][0]
        self.assertTrue(best['sliceable_by_b360'])
        self.assertIn('--filament', best['command'])
        self.assertTrue(any('external spool' in c for c in best['cautions']))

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


    def fake_slicer(self, outcomes):
        calls = []

        def slice_one(entry, destination):
            calls.append((entry['rank'], destination.name))
            outcome = outcomes[len(calls) - 1] if isinstance(outcomes, list) else outcomes[entry['rank']]
            if isinstance(outcome, Exception):
                raise outcome
            seconds, grams, warnings, support = outcome
            destination.mkdir(parents=True)
            return {'job': str(destination / 'trial'), 'project': str(destination / 'trial/project.3mf'),
                    'selected_stage': 'trial', 'runs': {'trial': {
                        'seconds': seconds, 'grams': grams, 'warnings': [{'msg': w} for w in warnings],
                        'toolpaths': {'objects': {'part': {'support_moves': support}}, 'unassigned_support_moves': 0}}}}
        return slice_one, calls

    def test_compare_keeps_rule_rank_and_reports_tradeoffs(self):
        ranked = self.run_rules(top=20)['recommendations']
        slice_one, calls = self.fake_slicer([(600, 10.0, ['timelapse'], 0), (420, 12.0, ['timelapse', 'thin wall'], 5),
                                             ValueError('slicer failed')])
        result = compare(ranked, self.root / 'compare', slice_one, 3)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0], 1)
        sliced = {(ranked[rank - 1]['nozzle'], ranked[rank - 1]['owned_as']) for rank, _ in calls}
        self.assertEqual(len(sliced), 3)  # nozzle/filament diversity before plate variants
        self.assertTrue(calls[0][1].startswith('01-04-textured-bambu-pla-basic'))
        self.assertEqual(result['selected_rank'], 1)
        notes = result['tradeoffs'][0]['notes']
        self.assertIn('30% faster', notes)
        self.assertIn('2.0 g heavier', notes)
        self.assertIn('adds slicer warnings: thin wall', notes)
        self.assertIn('deposits support material', notes)
        self.assertTrue(any('slicing failed' in n for n in result['tradeoffs'][-1]['notes']))
        self.assertEqual(result['runs'][0]['time'], '10m 00s')

    def test_compare_skips_unsliceable_and_reports_total_failure(self):
        profile = eq.update(self.profile, add_filaments=[(ASA, None)])
        ranked = self.run_rules('outdoor', profile=profile, top=20)['recommendations']
        self.assertFalse([e for e in ranked if e['material'] == 'ASA'][0]['sliceable_by_b360'])
        ranked.sort(key=lambda e: e['sliceable_by_b360'])  # put the unverified ASA setups first
        for index, entry in enumerate(ranked, 1):
            entry['rank'] = index
        slice_one, calls = self.fake_slicer({e['rank']: ValueError('no slicer') for e in ranked})
        result = compare(ranked, self.root / 'failed', slice_one, 1)
        self.assertTrue(result['skipped_not_sliceable'])
        self.assertTrue(all(ranked[rank - 1]['sliceable_by_b360'] for rank, _ in calls))
        self.assertIsNone(result['selected_rank'])
        self.assertIn('No recommended setup', result['error'])

    def test_cli_slice_options_are_validated_before_work(self):
        fake = self.root / 'studio'
        fake.write_text('#!/bin/sh\nexit 0\n')
        fake.chmod(0o755)
        env = dict(os.environ, B360_EQUIPMENT=str(self.root / 'absent.json'), BAMBU_STUDIO_PROFILES=str(self.presets))
        existing = self.root / 'existing'
        existing.mkdir()
        for extra in (['--slice', '2'], ['--out', str(self.root / 'new')], ['--slice', '1', '--out', str(existing)]):
            done = subprocess.run([sys.executable, str(ROOT / 'cli/b360'), '--app', str(fake), 'recommend',
                                   'part.stl', *extra], capture_output=True, text=True, env=env)
            self.assertEqual(done.returncode, 1)
            self.assertIn('error', json.loads(done.stdout))
        self.assertFalse((self.root / 'new').exists())


    def test_pick_diversifies_and_adds_the_mounted_reference(self):
        from printbridge.recommend import pick
        ranked = self.run_rules('fine-detail', top=20)['recommendations']
        chosen = pick(ranked, 2)
        self.assertEqual(len({(c['nozzle'], c['owned_as']) for c in chosen}), len(chosen))
        self.assertIn(('0.4', 'textured', PLA), {(c['nozzle'], c['plate'], c['filament']) for c in chosen})
        chosen = pick(ranked, 1)
        self.assertEqual(len(chosen), 2)
        reference = [c for c in chosen if c.get('reference_mounted')]
        self.assertEqual(len(reference), 1)
        self.assertEqual((reference[0]['nozzle'], reference[0]['plate'], reference[0]['filament']), ('0.4', 'textured', PLA))
        plain = pick(self.run_rules(top=20)['recommendations'], 2)
        self.assertEqual(len(plain), 2)  # the best setup is already the mounted one
        self.assertFalse(any(c.get('reference_mounted') for c in plain))


if __name__ == '__main__':
    unittest.main()
