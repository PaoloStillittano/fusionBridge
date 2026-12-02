---
name: cad360
description: Create, inspect, revise and export CAD parts with SolidCraft, the default CAD backend, and prepare Bambu Studio jobs. Use for CAD and model-to-print requests without an explicit Autodesk Fusion requirement; use the fusion360 skill for legacy Fusion designs or f360 commands.
---

# CAD modeling with SolidCraft

Use `cad360` for new work. It launches the installed native SolidCraft CLI; it preserves
native commands, JSON output and MCP stdio. Fusion remains available through `f360` and
`cad360 --backend fusion`; its scripts, helpers and document formats remain specific to Fusion.

If the command is missing from PATH, resolve this skill's symlink and invoke
`python3 <checkout>/cli/cad360`. Run `cad360 doctor` to locate SolidCraft and check its version.
The integration was exercised with SolidCraft 0.30.1; discover newer command contracts from
the installed runtime rather than assuming identical behavior.

## Printer profile

Read the user's equipment first: `b360 equipment show`. It lists owned printers, nozzles,
plates and filament presets, and the setup declared as mounted (`mounted_defaults`), with its
age and source. `cad360 check`, `b360 prepare` and `b360 optimize` use the mounted printer,
nozzle, plate and single loaded filament when options are omitted, and report every
`physical_changes` a job would need. Design for the mounted setup unless the part needs another
owned option; then say why and let the user confirm the physical change.

- To choose a setup for a part, run `b360 recommend <part.sc|stl|3mf> --needs <list>` with the
  needs the user stated or the function implies (outdoor, heat, water, impact, snap-fit,
  flexible, rigid, strength, fine-detail, aesthetic, fast, visible-bottom, textured-bottom,
  no-supports; `--service-temp C` for a known temperature). It ranks only owned combinations
  from installed preset facts and geometry, lists physical changes, cautions and exclusions, and
  `consider_acquiring` when nothing owned fits. Present the top choice with its reasons and
  changes; use its `command` (replace `NEW_JOB_DIRECTORY`) once the user accepts any change.
  When the choice matters (a physical change, a long print, close scores), add
  `--slice 2 --out <new-dir>`: it runs `optimize` for the best setups, diversified by nozzle and
  filament, plus the mounted setup as reference, and writes `comparison.json` with time, grams,
  warnings, support and trade-offs. The selection keeps the needs ranking; report the trade-offs
  (e.g. "the mounted setup is 66% faster") and let the user decide. Review Preview before printing.
- When the user says what they mounted or loaded, record it: `b360 equipment set --nozzle 0.2`,
  `--plate smooth`, `--slot 1 "EXACT PRESET" "#RRGGBB"`, `--own-filament "EXACT PRESET"`.
  Names must match installed Studio presets; a refused change is not saved.
- After the user presses Sync in Studio's Prepare panel, `b360 equipment sync` imports its
  selected printer/nozzle preset and filament list. It is the GUI selection as last saved, not
  telemetry, and the plate is never imported: ask for it. Freshness warnings mean the mounted
  setup must be confirmed before a print.
- Without a profile: Bambu Lab A1, **256 x 256 x 256 mm**, design defaults **0.4 nozzle, PLA,
  textured PEI**. Alternatives such as 0.2 nozzle, PETG or smooth PEI need the user's hardware.
  Do not read Studio account data, access codes or device identifiers to fill the profile. When and what changes in the design: [FDM guidance](reference/fdm.md#printer-options).
Design a part for one setup, and state it in the final summary: nozzle, material, plate, orientation.

## Working on a part

- Start from [intake](reference/intake.md): what a request must contain, when to write a
  brief first (complex parts only), how to use the user's images and how many snapshots to take.

- Keep private designs, scripts, images and exports under the user's chosen directory,
  or ignored `outputs/` inside this public repository.
- Prefer an isolated, file-bound session: `cad360 run build.json --save design.sc --out part.3mf`.
  To edit an existing design use its explicit absolute path with `--in`, saving a reviewed
  result. Do not replace it with the app's currently active document.
- Scripts are JSON command lists. `cad360 exec engine.describe '{"command":"solid.extrude"}'`
  describes a command without changing a design; `exec` alone starts a fresh CLI session.
- `cad360 eval design.sc` reads geometry, parameters, timeline errors and sketch degrees of
  freedom. Check body count, closure, dimensions and volume against the requested part.
  The native volume measurement can be approximate; the reported precision is not geometric proof.
- Obtain and open an image after each meaningful modeling stage:
  `cad360 snapshot design.sc --out view.png --view iso`. Use top/front/bottom when holes,
  cavities or bed-facing details need checking. A successful command alone is insufficient.
- Before export, run `cad360 check design.sc --bed 256x256x256 --strict` (or on the exported
  STL/3MF). It reports open or inconsistently oriented meshes, shells in mid-air, missing bed
  contact, overhangs, wide bridges and build-volume fit. Address or explicitly accept every
  warning; it is a geometric screen, not a slicer or strength check.
- Before delivery, change the driving parameters through their intended range and back,
  then save/reopen the native design. A sketch that still has degrees of freedom can move
  unexpectedly: constrain it before relying on changes to its dimensions or placements.
- Export STL/3MF for slicing and STEP when needed. Check that files are nonempty and that
  expected bodies are present. Keep `.sc` for editable history; changing a file extension
  does not convert a native design to an interchange format.
- For assemblies, record dimension references and provisional measurements in a fit sheet.
  Run `cad360 fit <sheet.json>`, with `--design <design.sc>` for envelopes tied to a named body
  and `--baseline <sheet.json>` to check previously frozen interfaces. See the
  [kit and fit guide](../../docs/kit-and-fit.md).

The [small plate example](../../examples/plate.json) demonstrates the command format;
only its extrusion thickness is a named parameter. For dimensions, clearances and supports,
read the [FDM guidance](reference/fdm.md) before designing fits, holes, threads, snaps,
thin walls or overhangs.

## Persistent sessions and live modeling

For several dependent operations, the native MCP server is available through
`cad360 mcp --headless --in /path/to/design.sc --allow-path /path/to/work`.
This is an stdio server for a compatible client, not a one-shot shell modeling command.
Use its `skill_reference` tool for SolidCraft's installed modeling/checking instructions.
Use `describe_command` for uncertain contracts and `batch` for a stage, inspecting
`failed`, `applied` and `rolled_back` after errors. This project does not configure MCP clients.

Connect to the desktop app only when live modeling is wanted. Inspect the open design before
changing it, preserve unrelated work and follow the native control-channel documentation.
Do not run native `mcp setup` as a side effect of modeling. A timeout/disconnection can leave
an uncertain result: inspect the session or saved design before repeating modifications.

## Slicing and legacy routing

For slicing, preparation, submission or monitoring read the
[Bambu workflow](reference/bambu.md). `b360` accepts SolidCraft STL/3MF
exports and currently targets A1. Selecting SolidCraft does not extend printer support.
When finishing CAD intended for Bambu printing, complete the print preparation in the same
task with `b360 optimize <exports...> --out <new-directory>`. Use the known printer setup and
derive a `--parts` file from the parts' intended roles when those roles are already known.
Record any critical support or first-layer requirements with `--regions`, run the optimizer,
and deliver the selected `project` and estimates from `optimization.json`. Check Preview in
Studio when available. See the [automatic preparation guide](../../docs/kit-and-fit.md).
Job integrity, GUI review, observed-state records and authorization for a specific print
continue to apply. Preparation does not send or start a print.
For a kit on a verified layout, use `b360 prepare --kit <kit.json>`. Check a Studio-saved
copy with `b360 handoff <job> --reopened <copy.3mf>` and verify support or brim in critical
regions with `b360 inspect <project.3mf> --regions <checks.json>`.

When the user explicitly chooses Fusion or needs an existing Fusion workflow, use the
[legacy Fusion skill](../fusion360/SKILL.md). Do not translate native scripts or silently
switch CAD backends when the selected application is unavailable.
