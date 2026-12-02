"""Backend-independent mesh precheck with synthetic STL/3MF files and a fake SolidCraft CLI."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
import cad_check  # noqa: E402

CLI = Path(__file__).resolve().parents[1] / 'cli/cad360'
_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
_T = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
      (2, 3, 7), (2, 7, 6), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5)]


def box(lo, hi, flip=False):
    points = [tuple(lo[k] + v[k] * (hi[k] - lo[k]) for k in range(3)) for v in _V]
    return [tuple(points[i] for i in (reversed(t) if flip else t)) for t in _T]


def write_stl(path, triangles, ascii=False):
    if ascii:
        lines = ['solid test']
        for tri in triangles:
            lines += ['facet normal 0 0 0', 'outer loop'] + ['vertex %g %g %g' % p for p in tri]
            lines += ['endloop', 'endfacet']
        path.write_text('\n'.join(lines + ['endsolid test']))
        return path
    data = bytearray(b'test'.ljust(80, b' ') + struct.pack('<I', len(triangles)))
    for tri in triangles:
        data += struct.pack('<12fH', 0, 0, 0, *[c for p in tri for c in p], 0)
    path.write_bytes(bytes(data))
    return path


def mesh_xml(object_id, triangles, name):
    points, faces = [], []
    for tri in triangles:
        faces.append([len(points) + i for i in range(3)])
        points.extend(tri)
    vertices = ''.join('<vertex x="%g" y="%g" z="%g"/>' % p for p in points)
    tris = ''.join('<triangle v1="%d" v2="%d" v3="%d"/>' % tuple(f) for f in faces)
    return ('<object id="%s" type="model" name="%s"><mesh><vertices>%s</vertices>'
            '<triangles>%s</triangles></mesh></object>' % (object_id, name, vertices, tris))


def write_3mf(path, resources, build, unit='millimeter', extra=None):
    ns = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
          'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"')
    model = '<model unit="%s" %s><resources>%s</resources><build>%s</build></model>' % (unit, ns, resources, build)
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('3D/3dmodel.model', model)
        for name, text in (extra or {}).items():
            archive.writestr(name, text)
    return path


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='cad-check-test-')
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)

    def run_check(self, *paths, **options):
        return cad_check.check([str(p) for p in paths], **options)

    def test_closed_cube_passes_in_binary_and_ascii_stl(self):
        for ascii in (False, True):
            path = write_stl(self.root / ('cube-%s.stl' % ascii), box((0, 0, 0), (10, 10, 10)), ascii)
            result = self.run_check(path, bed=(256, 256, 256))
            body = result['bodies'][0]
            self.assertTrue(result['validation']['passed'], body['warnings'])
            self.assertTrue(body['closed'] and body['oriented'])
            self.assertAlmostEqual(body['volume_mm3'], 1000, places=1)
            self.assertEqual(body['bed_contact_mm2'], 100)

    def test_open_mesh_is_reported_and_strict_cli_fails(self):
        path = write_stl(self.root / 'open.stl', box((0, 0, 0), (10, 10, 10))[1:])
        body = self.run_check(path)['bodies'][0]
        self.assertFalse(body['closed'])
        self.assertTrue(any('not closed' in w for w in body['warnings']))
        done = subprocess.run([sys.executable, str(CLI), 'check', str(path), '--strict'],
                              capture_output=True, text=True, env=dict(os.environ, SOLIDCRAFT_CLI='/absent', B360_EQUIPMENT='/absent'))
        self.assertEqual(done.returncode, 1)
        self.assertFalse(json.loads(done.stdout)['ok'])

    def test_inverted_winding_is_reported_but_analyzed_outward(self):
        path = write_stl(self.root / 'inverted.stl', box((0, 0, 0), (10, 10, 10), flip=True))
        body = self.run_check(path)['bodies'][0]
        self.assertTrue(any('inward' in w for w in body['warnings']))
        self.assertEqual(body['bed_contact_mm2'], 100)
        self.assertEqual(body['overhang_area_mm2'], 0)

    def test_inconsistent_triangle_is_reported(self):
        triangles = box((0, 0, 0), (10, 10, 10))
        triangles[3] = tuple(reversed(triangles[3]))
        body = self.run_check(write_stl(self.root / 'mixed.stl', triangles))['bodies'][0]
        self.assertFalse(body['oriented'])

    def test_floating_shell_and_overhang_are_reported_but_cavity_is_not(self):
        floating = box((0, 0, 0), (10, 10, 10)) + box((20, 0, 5), (30, 10, 15))
        body = self.run_check(write_stl(self.root / 'floating.stl', floating))['bodies'][0]
        self.assertTrue(any('mid-air' in w for w in body['warnings']))
        hollow = box((0, 0, 0), (20, 20, 20)) + box((5, 5, 5), (15, 15, 15), flip=True)
        body = self.run_check(write_stl(self.root / 'hollow.stl', hollow))['bodies'][0]
        self.assertEqual([s['kind'] for s in body['shells']].count('cavity'), 1)
        self.assertFalse(any('mid-air' in w for w in body['warnings']))
        self.assertGreater(body['overhang_area_mm2'], 0)  # the cavity ceiling needs support

    def test_wide_ceiling_is_reported_as_bridge(self):
        table = box((0, 0, 0), (2, 2, 10)) + box((0, 0, 10), (30, 30, 12))
        body = self.run_check(write_stl(self.root / 'table.stl', table))['bodies'][0]
        self.assertTrue(any('bridge' in w for w in body['warnings']))

    def test_3mf_units_transforms_and_components_are_applied(self):
        resources = (mesh_xml(1, box((0, 0, 0), (1, 1, 1)), 'unit') +
                     '<object id="2" type="model" name="assembly"><components>'
                     '<component objectid="1" transform="2 0 0 0 2 0 0 0 2 0 0 0"/>'
                     '<component objectid="7" p:path="/3D/Objects/part.model" transform="1 0 0 0 1 0 0 0 1 5 0 0"/>'
                     '</components></object>')
        part = ('<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                '<resources>%s</resources></model>' % mesh_xml(7, box((0, 0, 0), (1, 1, 1)), 'other'))
        path = write_3mf(self.root / 'cm.3mf', resources,
                         '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 10 0 3"/>', unit='centimeter',
                         extra={'3D/Objects/part.model': part})
        result = self.run_check(path, mode='plate', bed=(256, 256, 256))
        body = result['bodies'][0]
        self.assertEqual(body['body'], 'assembly')
        self.assertEqual(body['bbox_mm']['min'], [100.0, 0.0, 30.0])
        self.assertEqual(body['bbox_mm']['max'], [160.0, 20.0, 50.0])
        self.assertAlmostEqual(body['volume_mm3'], 8000 + 1000, places=0)
        self.assertTrue(any('floating' in w for w in body['warnings']))

    def test_plate_mode_checks_combined_bounds_against_bed(self):
        a = write_stl(self.root / 'a.stl', box((0, 0, 0), (100, 10, 10)))
        b = write_stl(self.root / 'b.stl', box((150, 0, 0), (250, 10, 10)))
        result = self.run_check(a, b, mode='plate', bed=(200, 200, 200))
        self.assertFalse(result['plate']['fits_bed'])
        self.assertFalse(result['validation']['passed'])
        self.assertEqual([body['body'] for body in result['bodies']], ['a.stl: a', 'b.stl: b'])
        self.assertTrue(self.run_check(a, b, mode='part', bed=(200, 200, 200))['validation']['passed'])

    def test_solidcraft_design_is_exported_then_checked(self):
        mesh = self.root / 'mesh.3mf'
        write_3mf(mesh, mesh_xml(1, box((0, 0, 0), (4, 4, 4)), 'Body1'), '<item objectid="1"/>')
        fake = self.root / 'solidcraft-cli'
        fake.write_text('#!%s\nimport shutil, sys\nargs = sys.argv[1:]\n'
                        'assert args[:2] == ["run", "--in"] and args[3] == "--out"\n'
                        'shutil.copy(%r, args[4])\n' % (sys.executable, str(mesh)))
        fake.chmod(0o755)
        design = self.root / 'part.sc'
        design.write_text('synthetic')
        done = subprocess.run([sys.executable, str(CLI), 'check', str(design)], capture_output=True, text=True,
                              env=dict(os.environ, SOLIDCRAFT_CLI=str(fake), B360_EQUIPMENT='/absent'))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['bodies'][0]['volume_mm3'], 64)
        refused = subprocess.run([sys.executable, str(CLI), '--backend', 'fusion', 'check', str(design)],
                                 capture_output=True, text=True)
        self.assertEqual(refused.returncode, 2)
        self.assertIn('SolidCraft backend', refused.stderr)

    def test_invalid_inputs_fail_closed(self):
        bad = self.root / 'bad.stl'
        bad.write_bytes(b'\xff\xfe not a mesh')
        with self.assertRaises(ValueError):
            self.run_check(bad)
        with self.assertRaises(ValueError):
            self.run_check(write_3mf(self.root / 'empty.3mf', '', ''))
        with self.assertRaises(ValueError):
            self.run_check(self.root / 'missing.stl')
        with self.assertRaises(ValueError):
            self.run_check(write_stl(self.root / 'cube.stl', box((0, 0, 0), (1, 1, 1))), overhang=95)


if __name__ == '__main__':
    unittest.main()
