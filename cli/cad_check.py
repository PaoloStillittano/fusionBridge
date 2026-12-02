"""Backend-independent FDM precheck of exported meshes (STL/3MF) or SolidCraft designs.

Reads every printable object, checks mesh integrity (closed, manifold, consistent winding,
positive volume, separate shells) and runs the shared FDM analysis used by the legacy Fusion
`fdm` command: overhangs, bridges, bed contact, footprint and build-volume fit.
It is a geometric screening tool; slicing and Preview review remain required.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# One FDM implementation for both backends. It is pure Python and lives in the add-in package
# for compatibility with the legacy Fusion command; importing it does not require Fusion.
_spec = importlib.util.spec_from_file_location(
    'cad360_fdm', ROOT / 'addin/FusionBridge/fbridge/fdm.py')
fdm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fdm)

CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
PRODUCTION = 'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'
UNITS_MM = {'micron': 0.001, 'millimeter': 1.0, 'centimeter': 10.0, 'inch': 25.4,
            'foot': 304.8, 'meter': 1000.0}
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def bed_size(text):
    try:
        values = tuple(float(v) for v in text.lower().split('x'))
    except ValueError:
        values = ()
    if len(values) != 3 or any(not math.isfinite(v) or v <= 0 for v in values):
        raise argparse.ArgumentTypeError('expected a build volume such as 256x256x256 (mm)')
    return values


# ---------------------------------------------------------------- readers

def read_stl(path):
    data = path.read_bytes()
    if len(data) >= 84:
        count = struct.unpack_from('<I', data, 80)[0]
        if 84 + 50 * count == len(data):
            coords, indices = [], []
            for t in range(count):
                values = struct.unpack_from('<12f', data, 84 + 50 * t)
                coords.extend(float(v) for v in values[3:12])
                indices.extend(range(3 * t, 3 * t + 3))
            return [{'name': path.stem, 'coords': coords, 'indices': indices}]
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise ValueError('STL is neither a valid binary nor an ASCII file: %s' % path)
    coords = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[0] == 'vertex':
            coords.extend(float(v) for v in parts[1:])
    if not coords or len(coords) % 9:
        raise ValueError('ASCII STL has no complete triangles: %s' % path)
    return [{'name': path.stem, 'coords': coords, 'indices': list(range(len(coords) // 3))}]


def _matrix(text):
    if not text:
        return IDENTITY
    values = tuple(float(v) for v in text.split())
    if len(values) != 12:
        raise ValueError('Invalid 3MF transform')
    return values


def _compose(outer, inner):
    """3MF row-vector transforms: p' = p * inner * outer."""
    a, b = inner, outer
    m = [0.0] * 12
    for r in range(4):
        for c in range(3):
            m[3 * r + c] = sum(a[3 * r + k] * b[3 * k + c] for k in range(3)) + (b[9 + c] if r == 3 else 0)
    return tuple(m)


def _apply(m, x, y, z):
    return (x * m[0] + y * m[3] + z * m[6] + m[9],
            x * m[1] + y * m[4] + z * m[7] + m[10],
            x * m[2] + y * m[5] + z * m[8] + m[11])


def read_3mf(path):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        root_name = next((n for n in ('3D/3dmodel.model', '3D/3DModel.model') if n in names), None)
        if root_name is None:
            raise ValueError('3MF has no 3D/3dmodel.model part: %s' % path)
        models = {}

        def model(part):
            part = part.lstrip('/')
            if part not in models:
                if part not in names:
                    raise ValueError('3MF references a missing model part: %s' % part)
                root = ET.fromstring(archive.read(part))
                scale = UNITS_MM.get(root.get('unit', 'millimeter'))
                if scale is None:
                    raise ValueError('Unsupported 3MF unit: %s' % root.get('unit'))
                objects = {o.get('id'): o for o in root.iter('{%s}object' % CORE)}
                models[part] = (root, scale, objects)
            return models[part]

        def collect(part, object_id, transform, coords, indices, depth=0):
            if depth > 16:
                raise ValueError('3MF component nesting is too deep')
            _, _, objects = model(part)
            obj = objects.get(object_id)
            if obj is None:
                raise ValueError('3MF references a missing object %s in %s' % (object_id, part))
            mesh = obj.find('{%s}mesh' % CORE)
            if mesh is not None:
                base = len(coords) // 3
                for v in mesh.iter('{%s}vertex' % CORE):
                    coords.extend(_apply(transform, float(v.get('x')), float(v.get('y')), float(v.get('z'))))
                for t in mesh.iter('{%s}triangle' % CORE):
                    indices.extend(base + int(t.get(k)) for k in ('v1', 'v2', 'v3'))
            for component in obj.iter('{%s}component' % CORE):
                child = component.get('{%s}path' % PRODUCTION) or part
                collect(child, component.get('objectid'),
                        _compose(transform, _matrix(component.get('transform'))), coords, indices, depth + 1)

        root, scale, objects = model(root_name)
        unit = (scale, 0, 0, 0, scale, 0, 0, 0, scale, 0, 0, 0)
        bodies = []
        for item in root.iter('{%s}item' % CORE):
            obj = objects.get(item.get('objectid'))
            if obj is None:
                raise ValueError('3MF build item references a missing object')
            if obj.get('type', 'model') not in ('model', 'solidsupport'):
                continue
            coords, indices = [], []
            collect(root_name, item.get('objectid'),
                    _compose(unit, _matrix(item.get('transform'))), coords, indices)
            bodies.append({'name': obj.get('name') or 'object %s' % item.get('objectid'),
                           'coords': coords, 'indices': indices})
        if not bodies:
            raise ValueError('3MF has no printable build items: %s' % path)
        return bodies


def export_solidcraft(executable, design, work):
    out = Path(work) / (design.stem + '.3mf')
    done = subprocess.run([str(executable), 'run', '--in', str(design), '--out', str(out)],
                          capture_output=True, text=True, timeout=300)
    if done.returncode or not out.is_file() or out.stat().st_size == 0:
        raise ValueError('SolidCraft export for checking failed (exit %s): %s'
                         % (done.returncode, (done.stderr or done.stdout).strip()[-400:]))
    return out


# ---------------------------------------------------------------- integrity

def integrity(coords, indices, weld=1e-3):
    """Weld nodes, then classify edges and shells. Returns a report and welded triangles."""
    ids, remap = {}, []
    for i in range(len(coords) // 3):
        key = tuple(round(coords[3 * i + k] / weld) for k in range(3))
        remap.append(ids.setdefault(key, len(ids)))
    points = [None] * len(ids)
    for i, j in enumerate(remap):
        points[j] = coords[3 * i:3 * i + 3]
    triangles = []
    for t in range(0, len(indices), 3):
        a, b, c = (remap[i] for i in indices[t:t + 3])
        if a != b and b != c and a != c:
            triangles.append((a, b, c))
    undirected, directed = {}, {}
    for tri in triangles:
        for u, v in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            undirected[frozenset((u, v))] = undirected.get(frozenset((u, v)), 0) + 1
            directed[(u, v)] = directed.get((u, v), 0) + 1
    boundary = sum(1 for n in undirected.values() if n == 1)
    nonmanifold = sum(1 for n in undirected.values() if n > 2)
    flipped = sum(1 for n in directed.values() if n > 1)

    parent = list(range(len(points)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in triangles:
        for u in (b, c):
            ru, ra = find(u), find(a)
            if ru != ra:
                parent[ru] = ra
    shells = {}
    for tri in triangles:
        shells.setdefault(find(tri[0]), []).append(tri)

    def signed_volume(tris):
        total = 0.0
        for a, b, c in tris:
            (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = points[a], points[b], points[c]
            total += (x1 * (y2 * z3 - z2 * y3) - y1 * (x2 * z3 - z2 * x3) + z1 * (x2 * y3 - y2 * x3)) / 6
        return total

    shell_reports = []
    for tris in shells.values():
        nodes = {v for tri in tris for v in tri}
        shell_reports.append({'triangles': len(tris), 'volume_mm3': signed_volume(tris),
                              'z_min_mm': min(points[v][2] for v in nodes)})
    volume = signed_volume(triangles)
    return {'triangles': len(triangles), 'boundary_edges': boundary, 'nonmanifold_edges': nonmanifold,
            'inconsistent_edges': flipped, 'closed': boundary == 0 and nonmanifold == 0,
            'oriented': flipped == 0, 'volume_mm3': volume, 'shells': shell_reports}, points, triangles


# ---------------------------------------------------------------- analysis

def analyze_body(body, overhang, bed, bed_z, bed_tol=0.05):
    report, points, triangles = integrity(body['coords'], body['indices'])
    if report['volume_mm3'] < 0:
        triangles = [(a, c, b) for a, b, c in triangles]  # analyze with outward normals
    coords = [value for point in points for value in point]
    flat = [v for tri in triangles for v in tri]
    result = fdm.analyze(coords, flat, overhang_deg=overhang, bed_size=bed, bed_z=bed_z)
    warnings = list(result.get('warnings', []))
    volume = report['volume_mm3']
    prefix = []
    if report['triangles'] == 0:
        prefix.append('Body has no valid triangles.')
    if not report['closed']:
        prefix.append('Mesh is not closed (%d open, %d non-manifold edges): the slicer may repair or fail.'
                      % (report['boundary_edges'], report['nonmanifold_edges']))
    if not report['oriented']:
        prefix.append('Mesh triangles are not consistently oriented (%d edges).' % report['inconsistent_edges'])
    if volume < 0:
        prefix.append('Mesh normals point inward (negative volume); analysis used flipped winding.')
    elif volume == 0:
        prefix.append('Body does not have positive volume.')
    base = result.get('bed_z_mm', 0) if bed_z is None else bed_z
    floating = [s for s in report['shells']
                if (s['volume_mm3'] > 0) == (volume > 0) and s['z_min_mm'] > base + bed_tol]
    if len(report['shells']) > 1 and floating:
        prefix.append('%d separate shell(s) start above the bed (lowest at Z %.3g mm): they would print in mid-air.'
                      % (len(floating), min(s['z_min_mm'] for s in floating)))
    shells = [{'triangles': s['triangles'], 'volume_mm3': round(abs(s['volume_mm3']), 1),
               'kind': 'cavity' if (s['volume_mm3'] > 0) != (volume > 0) else 'solid',
               'z_min_mm': round(s['z_min_mm'], 3)} for s in report['shells']]
    return dict({'body': body['name'], 'closed': report['closed'], 'oriented': report['oriented'],
                 'boundary_edges': report['boundary_edges'], 'nonmanifold_edges': report['nonmanifold_edges'],
                 'shells': shells, 'volume_mm3': round(abs(volume), 1),
                 'mass_g_pla_solid': round(abs(volume) * fdm.PLA_DENSITY_G_MM3, 1) if volume else None},
                **dict(result, warnings=prefix + warnings))


def check(paths, *, overhang=45.0, bed=None, mode='part', bed_z=0.0, solidcraft=None):
    if mode not in ('plate', 'part'):
        raise ValueError('mode must be plate or part')
    if not 0 <= overhang < 90:
        raise ValueError('overhang must be between 0 and 90 degrees')
    bodies, sources = [], []
    with tempfile.TemporaryDirectory(prefix='cad360-check-') as work:
        for item in paths:
            path = Path(item).expanduser().resolve()
            if not path.is_file():
                raise ValueError('Input not found: %s' % path)
            suffix = path.suffix.lower()
            if suffix == '.sc':
                if solidcraft is None:
                    raise ValueError('Checking a .sc design requires the SolidCraft backend')
                loaded = read_3mf(export_solidcraft(solidcraft(), path, work))
            elif suffix == '.3mf':
                loaded = read_3mf(path)
            elif suffix == '.stl':
                loaded = read_stl(path)
            else:
                raise ValueError('Expected STL, 3MF or SolidCraft .sc input (Fusion: use f360 fdm): %s' % path)
            for body in loaded:
                if len(paths) > 1:
                    body['name'] = '%s: %s' % (path.name, body['name'])
            bodies.extend(loaded)
            sources.append(str(path))
    level = bed_z if mode == 'plate' else None
    reports = [analyze_body(body, overhang, bed, level) for body in bodies]
    warnings = [w for r in reports for w in r['warnings']]
    result = {'ok': True, 'sources': sources, 'unit': 'mm', 'mode': mode,
              'overhang_threshold_deg': overhang, 'bodies': reports,
              'validation': {'passed': not warnings, 'warning_count': len(warnings),
                             'scope': 'geometric_precheck_not_slicing'}}
    if mode == 'plate':
        coords, indices = [], []
        for body in bodies:
            offset = len(coords) // 3
            coords.extend(body['coords'])
            indices.extend(i + offset for i in body['indices'])
        plate = fdm.analyze(coords, indices, overhang_deg=overhang, bed_size=bed, bed_z=bed_z)
        result['plate'] = {'bbox_mm': plate.get('bbox_mm'), 'fits_bed': plate.get('fits_bed'), 'bed_z_mm': bed_z,
                           'note': 'Combined bounds of the file positions; collisions and exclusion zones require slicing'}
        if plate.get('fits_bed') is False:
            result['validation']['passed'] = False
    return result


def main(argv, executable=None):
    parser = argparse.ArgumentParser(prog='cad360 check', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('inputs', nargs='+', help='STL/3MF exports or a SolidCraft .sc design')
    parser.add_argument('--overhang', type=float, default=45.0, help='degrees from vertical (default 45)')
    parser.add_argument('--bed', type=bed_size, default=os.environ.get('CAD360_BED'),
                        help='build volume XxYxZ mm (default: CAD360_BED, else the mounted printer '
                             'in the b360 equipment profile); A1: 256x256x256')
    parser.add_argument('--mode', choices=['part', 'plate'], default='part',
                        help='part (default): each body dropped to its own base, as Studio imports exports; '
                             'plate: global Z bed and combined bounds as positioned, for preserved layouts')
    parser.add_argument('--bed-z', type=float, default=0.0, help='global bed Z in mm (plate mode)')
    parser.add_argument('--strict', action='store_true', help='exit 1 when geometric checks need review')
    args = parser.parse_args(argv)
    bed = bed_size(args.bed) if isinstance(args.bed, str) else args.bed
    source = 'option' if bed else None
    if bed is None:
        from printbridge import equipment
        mounted = equipment.defaults(equipment.load())
        if mounted:
            bed, source = tuple(mounted['build_volume_mm']), 'equipment profile: %s' % mounted['printer']
    result = check(args.inputs, overhang=args.overhang, bed=bed, mode=args.mode, bed_z=args.bed_z,
                   solidcraft=executable)
    result['build_volume'] = {'mm': list(bed) if bed else None, 'source': source or 'not checked'}
    if args.strict and not result['validation']['passed']:
        result['ok'] = False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['ok'] else 1
