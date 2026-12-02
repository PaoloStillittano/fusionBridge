"""Automatic settings rely on slicer evidence and preserve explicit part intent."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from printbridge.optimize import automatic_settings, candidate_issues, lost_support, optimize, settings_for_intent


def evidence(unassigned=0, **support):
    return {'objects': {name: {'model_moves': 25, 'support_moves': count} for name, count in support.items()},
            'unassigned_support_moves': unassigned, 'total_moves': 100, 'brim_moves': 0}


def project(path, parts):
    return {'path': str(path), 'plate_settings': [{'index': '1'}],
            'settings': {'enable_support': '1', 'support_remove_small_overhang': '0', 'brim_type': 'auto_brim',
                         'sparse_infill_density': '15%', 'wall_loops': '2', 'layer_height': '0.2'},
            'objects': parts,
            'plates': [{'index': '1', 'estimated_seconds': 120, 'filament_grams': 3.0, 'warnings': []}]}


def part(name, bounds=((1, 1, 0), (25, 25, 7)), settings=None, modifiers=(), sources=()):
    return {'name': name, 'bounds_mm': [bounds], 'settings': settings or {}, 'modifiers': list(modifiers),
            'placements': [None], 'source_files': list(sources)}


class OptimizeTests(unittest.TestCase):
    def test_slicer_support_probe_and_narrow_brim(self):
        parts = [part('Flat'), part('Bracket'), part('Tower', ((40, 40, 0), (46, 46, 28)))]
        settings, reasons, brims = automatic_settings(project('ignored', parts),
            evidence(Flat=0, Bracket=10, Tower=0), False, {}, True, 0.4)
        self.assertEqual(settings['Flat']['enable_support'], '0')
        self.assertNotIn('enable_support', settings['Bracket'])
        self.assertIn('support deposition observed', reasons['Bracket'][0])
        self.assertEqual(settings['Tower']['brim_type'], 'outer_only')
        self.assertEqual(brims[0]['features'], ['Brim'])

    def test_does_not_remove_support_when_evidence_is_ambiguous_or_intent_is_locked(self):
        items = [part('A'), part('B', modifiers=[{'type': 'support_blocker'}])]
        original = project('ignored', items)
        for inputs in (evidence(A=0, B=0, unassigned=40), evidence(B=0)):
            settings, _, _ = automatic_settings(original, inputs, False, {}, True, 0.4)
            self.assertNotIn('enable_support', settings['A'])
            self.assertNotIn('enable_support', settings['B'])
        settings, _, _ = automatic_settings(original, evidence(A=0, B=0), False,
                                             {'A': {'enable_support': True}}, True, 0.4)
        self.assertNotIn('enable_support', settings['A'])
        self.assertNotIn('enable_support', settings['B'])
        settings, _, _ = automatic_settings(original, evidence(A=0, B=0), True, {}, True, 0.4)
        self.assertNotIn('enable_support', settings['A'])

    def test_one_file_intent_maps_to_every_studio_object_from_the_file(self):
        items = [part('First part', sources=['01-assembly.3mf']), part('Second part', sources=['01-assembly.3mf'])]
        job = {'selection': {'nozzle_mm': 0.4, 'filament': 'PLA'}}
        result, _ = settings_for_intent(project('ignored', items), job,
            {'assembly.3mf': {'settings': {'sparse_infill_density': '22%'}}}, [Path('assembly.3mf')], False, None)
        self.assertEqual(result, {name: {'sparse_infill_density': '22%'} for name in ('First part', 'Second part')})
        with self.assertRaisesRegex(ValueError, 'More than one intent'):
            settings_for_intent(project('ignored', items), job,
                {'assembly.3mf': {'settings': {}}, 'Second part': {'settings': {}}},
                [Path('assembly.3mf')], False, None)

    def test_trial_with_new_warning_lost_support_and_worse_estimate_is_rejected(self):
        original = {'seconds': 120, 'grams': 3.0, 'warnings': []}
        trial = {'seconds': 140, 'grams': 3.1, 'warnings': [{'msg': 'new warning'}]}
        issues = candidate_issues(original, trial, evidence(Bracket=20), evidence(Bracket=0))
        self.assertEqual(len(issues), 4)
        self.assertTrue(any('lost observed support' in issue for issue in issues))
        self.assertEqual(lost_support(evidence(Bracket=20), evidence(Bracket=0), {'Bracket'}), [])

    def test_finished_export_flows_to_verified_candidate_kit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'reference.3mf'
            original.write_text('synthetic geometry for checksum')
            variant = root / 'variant.3mf'
            variant.write_text('synthetic processed geometry')
            raw = '01-part.stl'
            result = project(original, [part(raw)])
            output = project(variant, [part(raw, settings={'enable_support': '0'})])
            def job(report):
                return {'project': report, 'selection': {'nozzle_mm': 0.4, 'filament': 'PLA'},
                        'cloud_state': 'not_submitted', 'status': 'sliced_needs_visual_review'}
            marks = evidence(**{raw: 0})
            with patch('printbridge.optimize.prepare', side_effect=[job(result), job(output)]) as run, \
                    patch('printbridge.optimize.print_evidence', return_value=marks):
                summary = optimize([root / 'part.stl'], root / 'work')
            self.assertEqual(summary['selected_stage'], 'trial')
            self.assertEqual(summary['parts'][0]['settings']['enable_support'], '0')
            manifest = json.loads(run.call_args.kwargs['kit'].read_text())
            self.assertEqual(manifest['source'], str(original))
            self.assertEqual(manifest['parts'][0]['settings']['sparse_infill_density'], '15%')
            self.assertEqual(manifest['parts'][0]['settings']['enable_support'], '0')
