# Prepare a kit and verify its print settings

## Prepare finished CAD exports automatically

```bash
b360 optimize plate.stl bracket.3mf --out outputs/print-review \
  --plate supertack --filament 'Bambu PLA Basic @BBL A1'
```

This workflow is for one plate and one filament on a supported A1 setup. It accepts finished STL and geometry-only 3MF exports. It uses the chosen process profile as the starting point and preserves import orientation by default. For raw exports, it first slices with small-overhang support enabled. It trials disabling support on an object only when annotated model extrusion is present, no support is deposited on that object, and all observed support is attributed. A tall, narrow bounding footprint can trigger a trial of a 3 mm outer brim. The trial must deposit that brim in the expected region.

Use a `--parts print-intent.json` file when the parts' functions or settings are already known. An entry can name a unique input filename or the exact imported Studio object. Supported purposes use installed A1 presets for layers, walls, infill and top/bottom shells. Explicit `settings` override the chosen purpose. Existing native Studio projects are supplied alone. The optimizer preserves their layout, modifiers and existing object settings, and applies explicit intent when provided.

```json
{
  "schema": 1,
  "parts": {
    "plate.stl": {"purpose": "strength", "settings": {"wall_loops": 4, "sparse_infill_density": "25%"}},
    "bracket.3mf": {"purpose": "detail", "settings": {"support_remove_small_overhang": false}}
  }
}
```

Use `--regions checks.json` for required supports, protected engravings or other local checks. The selected file must pass them. `optimization.json` records requested and effective per-object settings, time and filament estimates, support and brim observations, and reasons for accepting or rejecting a trial. A trial that introduces warnings or loses observed supports is rejected. An adhesion trial may cost additional material or time, which the report shows. The `project` field is the selected 3MF and the `job` field is the directory for `b360 handoff`. Review the selected project in Studio Preview, especially contact surfaces and features that lack annotated checks. The profile and footprint checks do not establish strength or adhesion.

## Reuse a reviewed Studio layout

Use a native one-plate Bambu Studio 3MF containing the named objects, positions and modifiers you want to reuse. Configure a support blocker on its intended object in Studio before saving that source file. The kit manifest selects and configures objects from the source project.

```json
{
  "schema": 1,
  "source": "studio-layout.3mf",
  "parts": [
    {"name": "Plate", "revision": "v1", "quantity": 1,
     "settings": {"layer_height": 0.20, "wall_loops": 3, "enable_support": false}},
    {"name": "Bracket", "revision": "v2", "quantity": 1, "requires": ["Plate"],
     "modifiers": ["support_blocker"],
     "settings": {"layer_height": 0.16, "enable_support": true,
                  "support_remove_small_overhang": false, "brim_type": "outer_only", "brim_width": 3}}
  ]
}
```

Use the names from `b360 inspect studio-layout.3mf`. Each selected name must identify one source object. `quantity` must match its printable instances already placed in Studio. Entries omitted from the manifest are removed from the print layout. `requires` names other included objects. `modifiers` lists required native subtype names. The job records source and component geometry hashes, transforms, settings and modifiers. To lock the input for future runs, copy its digest into `source_sha256` and the relevant digests into each part's `sha256`.

```bash
b360 prepare --kit kit.json --out outputs/jobs/kit-01 --plate supertack \
  --filament 'Bambu PLA Basic @BBL A1' --set-process wall_loops 3 --set-process sparse_infill_density 20%
b360 inspect outputs/jobs/kit-01/project.3mf
```

Kits preserve layout and orientation. For a single existing 3MF without a kit manifest, use `prepare input.3mf --layout preserve`. Check the printer, plate and previews in Studio. Open the sliced 3MF as a project and save a separate copy with **Save Project As**, then compare it before using the prepared job.

```bash
b360 handoff outputs/jobs/kit-01 --reopened reopened.3mf
b360 inspect reopened.3mf --compare outputs/jobs/kit-01/project.3mf
```

Changes produce a nonzero exit and a list of affected settings, objects or plates. Placement uses orientation and bounds in plate coordinates, including the height above Z=0. The comparison accepts an unsliced Studio save. When both files are sliced, it also compares bed settings read from their G-code. A GUI review is part of verifying how Studio interprets the file. The tool learns about a GUI round trip from the copy you supply.

## Verify deposits in a region

Write a JSON list of plate regions using XYZ coordinates in millimeters. `features` matches the annotations in Bambu G-code, including wildcards such as `Support*`. The optional `object` is the exact Studio object name. Use an exact spatial region without `object` for paths with a shared or unassigned label, such as brim. A named object must be observed in the toolpaths for its check to pass.

```json
[
  {"name": "Support under bracket", "object": "Bracket", "features": ["Support*"],
   "bounds_mm": [[110, 70, 5], [115, 75, 7]], "min_layers": 2},
  {"name": "Keep the engraving clear", "features": ["Support*"], "plate": 1,
   "bounds_mm": [[115, 75, 0], [125, 85, 0.6]], "max_segments": 0}
]
```

```bash
b360 inspect outputs/jobs/kit-01/project.3mf --regions regions.json
```

Each count is the number of extrusion moves whose centerline enters the region. An arc counts as one move. For an irregular feature such as an engraving, add `polygon_xy_mm` with its outline vertices inside the box. Its Z range still comes from `bounds_mm`. An assertion without `max_segments` defaults to at least one move. Choose the bounds with the intended extrusion width in mind. First-layer, adhesion and fit still require physical observation.

## Check CAD dimensions and motion

Use a consistent XYZ reference for the entire sheet. Record the measured surfaces or views for the individual entries. Units can be `mm` or `cm` and output is normalized to millimeters. A check involving a provisional envelope reports `unverified`.

```json
{
  "schema": 1,
  "unit": "mm",
  "reference": "Assembly origin at the lower front corner, Z up",
  "dimensions": [
    {"name": "Cable width", "component": "Cable", "axis": "Y", "value": 6,
     "reference": "Outer faces of the molded connector", "status": "confirmed"}
  ],
  "envelopes": [
    {"name": "Cable", "revision": "v1", "bounds": [[1, 1, 1], [11, 7, 5]],
     "reference": "Connector body in the assembly frame", "status": "confirmed"},
    {"name": "Opening", "revision": "v1", "bounds": [[0, 0, 0], [12, 8, 6]],
     "reference": "Clear volume when fully seated", "status": "confirmed", "frozen": true}
  ],
  "checks": [
    {"name": "Seated cable", "kind": "containment", "moving": "Cable",
     "against": "Opening", "margin": 0.5}
  ]
}
```

```bash
cad360 fit dimensions.json --baseline dimensions-reviewed.json
```

For a motion check, use `kind: "sweep"`, select an obstacle with `against` and list XYZ translation offsets in `waypoints`, starting at `[0, 0, 0]` for the nominal pose. The check covers the entire translation between consecutive waypoints using axis-aligned boxes. Keep the motion and obstacle in the sheet's coordinate system. A frozen envelope in the baseline is checked for changes in its revision, reference or bounds.

With `--design design.sc`, envelopes that declare a native `body` name use that SolidCraft body's bounding box. The named body and the sheet must share their XYZ reference. The check uses a temporary copy of the named design and reports its hash. Fit checks are bounding-envelope checks. Verify contact geometry, cable flexibility and mechanical performance on the assembly.
