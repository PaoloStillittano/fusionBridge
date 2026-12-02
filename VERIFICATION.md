# Verification scope

This document separates recorded integration results from behavior that has not been verified. Local evidence, CAD files, logs and sliced jobs are private test artifacts and are not distributed in the public repository.

## SolidCraft default and Fusion compatibility — 8 November 2026

- SolidCraft **0.30.1** is the default CAD integration through `cad360`. Fusion remains
  the explicit legacy backend; the original `f360` client and add-in implementation are unchanged.
- **77 automated tests passed**, including native argument/exit forwarding, MCP stdio,
  explicit backend/document-guard routing, installer upgrades from legacy links/receipts,
  conflict preservation and uninstall. Combined static checks and clean-copy installation
  passed; both skills passed the skill validator.
- The installed `cad360` launcher was exercised with SolidCraft 0.30.1: doctor, the supplied
  plate script, native save, inspection, 3MF/STEP export, screenshot and native MCP
  initialization/measurement passed. Live legacy `ping` and rejection of a mismatched
  `document_id` passed through `cad360 --backend fusion` using Fusion 2705.1.30.
- Live comparison with Fusion **2705.1.30** covered three synthetic single-body parts:
  a two-hole plate, an open shell and a block with vertical edge fillets. Twelve parameter
  states per CAD, native save/reopen/edit, and STL/3MF/STEP exports succeeded.
- SolidCraft native volume checks agreed with analytic values within **0.000426%**.
  Importing both sets of STEP exports into Fusion and intersecting temporary BRep bodies
  detected no volumetric differences at the kernel's numerical tolerance in these cases.
- One deliberately impossible fillet after a parameter edit was tested. SolidCraft's
  native MCP batch restored the previous parameter and geometry. FusionBridge `exec`
  preserved the preceding parameter edit after failure, consistent with its documented
  limited rollback. This compares those integration paths, not general CAD undo capabilities.
- Bambu Studio **02.08.02.61** successfully sliced all six exported 3MF files with the same
  A1/PLA 0.4 setup. Handoff integrity checks passed; timelapse warnings were retained.
  No project was submitted and no physical print was started.
- These checks do not establish reliability for assemblies, lofts/sweeps, topology changes,
  crash recovery, complex sketches or prolonged desktop GUI use. Screenshots in the
  SolidCraft CLI check used its CPU renderer. Private evidence stays outside the public clone.

## Kit preparation and dimensional fit — 25 November 2026

- Bambu Studio CLI 02.08.02.61 sliced a synthetic two-object kit on one A1 SuperTack plate at 45 °C. The output retained its layout and distinct 0.20 mm / three-wall and 0.16 mm / four-wall settings. Reimporting and reslicing in the native CLI produced an equivalent result in `b360 handoff --reopened`.
- `b360 inspect --compare` agreed on the settings, placement and support blocker in an existing sliced project and its previously GUI-saved copy. The attempt to open the new synthetic kit in the GUI timed out in the window automation; the GUI round trip was completed manually on 2 December 2026.
- The toolpath checks verified a first layer and selective brim in the synthetic kit. A read-only check of a previous sliced project also found support under both retaining tabs and zero support centerlines within the engraving outline up to 0.6 mm.
- SolidCraft CLI 0.30.1 evaluated an isolated copy of the synthetic plate. `cad360 fit` used the native 40 × 30 × 4 mm body envelope to check seating clearance, travel and a frozen baseline. Collision between waypoints is also covered by a synthetic regression test.
- These checks used local files and apps. Slicing and the reported dimensions are preparation evidence. Physical fit and printing require separate tests.

## Automatic preparation from CAD exports — 25 November 2026

- Bambu Studio CLI **02.08.02.61** sliced synthetic SolidCraft exports for an A1, 0.4 mm nozzle, PLA and SuperTack. With no per-part input, the selected 3MF disabled support on the flat plate after the reference slice showed zero support deposition there. It retained the bracket's observed support. The estimates changed from 29 min 28 s to 29 min 10 s at 7.19 g in both runs.
- A three-part run verified explicit strength and detail intent, including 4 walls / 25% infill on the bracket and a 0.12 mm layer / 12% infill on the tower. `--regions` required support on the bracket and no support on the flat plate. The selected trial also deposited a 3 mm outer brim beside the tower, away from neighboring parts. The prepared job passed `handoff` integrity checks.
- Reimporting and reslicing the native three-part 3MF preserved per-object settings, bed and placement in `handoff --reopened`. The tests exercised CLI reimport. GUI review and a physical print are separate checks.
- `python3 scripts/check.py` passed 90 tests along with its syntax, local links, skill metadata and clean-copy installation checks.

## GUI round trip of a per-object kit — 2 December 2026

- A new synthetic kit (the example plate and a 12 × 12 × 40 mm SolidCraft tower) was prepared with `b360 optimize --parts`: strength settings on the plate (6 walls, 25%) and detail settings on the tower (0.12 mm layers, 4 walls), A1 0.4 mm, SuperTack, one PLA preset. The sliced job passed `handoff`.
- The user opened the project in the Bambu Studio **02.08.02.61** GUI and saved it with Save Project As. The saved copy had a different hash. `b360 handoff --reopened` and `b360 inspect --compare` reported no differences in effective settings, per-object overrides, plate, filament or placement.
- The GUI copy contained no G-code, because the project was saved without slicing in the GUI. Printing from the GUI therefore requires slicing there and reviewing Preview.

## TPU and fibre-filled materials — 2 December 2026

- Bambu Studio **02.08.02.61** sliced the SolidCraft example plate for an A1 0.4 mm nozzle with Bambu TPU 95A HF and Bambu TPU for AMS on textured PEI, Bambu PLA-CF on SuperTack and Bambu PETG-CF on textured PEI. Each project contained G-code and the expected `filament_type` (TPU, TPU-AMS, PLA-CF, PETG-CF), with estimates between 13 m 06 s and 14 m 24 s. The only slicer warning was the traditional-timelapse notice also seen with PLA.
- With `--hardened-nozzle` the fibre projects declared `nozzle_type = hardened_steel` in settings and G-code; TPU kept `stainless_steel`. Plain TPU reported the external-spool requirement; TPU for AMS did not.
- b360 refused TPU on SuperTack (preset plate temperature 0), PLA-CF without a hardened nozzle (preset HRC 40) and ASA (not verified), before running the slicer.
- `b360 recommend --slice 1` selected and sliced TPU for `flexible` and PLA-CF for `rigid` on a profile with a hardened nozzle, the latter compared with the mounted PLA reference.
- These checks cover slicing only. Feeding, adhesion and print quality of TPU or fibre filaments have not been observed on a physical print.

## Sliced comparison of recommended setups — 2 December 2026

- `b360 recommend --slice 3` on the SolidCraft example plate (`.sc` exported once to a 3MF) ran `optimize` for three setups in about 8 s with Bambu Studio **02.08.02.61**. With `water`, PETG on SuperTack was selected; the alternatives differed only by physical changes, with estimates within 10 s and 0.05 g.
- On the 230 mm revolved bowl with `fine-detail`, the best setup (0.2 mm nozzle, loaded PLA variant) estimated 27 h 04 min and 168.45 g. The mounted 0.4 mm setup, added as reference, estimated 9 h 08 min and 162.74 g. The report listed it as 66% faster with no physical changes while keeping the needs ranking. The two slices took 53 s.
- A first real run showed that plate-only variants with identical estimates filled the comparison. The selection now prefers a different nozzle or filament after the best setup and adds the mounted setup as reference.
- Synthetic tests cover diversified selection, the mounted reference, trade-off notes, skipped unsliceable setups, failed slices and option validation. Nothing was opened in the Studio GUI or printed.

## Rule-based setup recommendation — 2 December 2026

- `b360 recommend` ranked the user's synced profile (A1, 0.4 mm, SuperTack, one loaded PLA preset) for the SolidCraft example plate. With `flexible` it found no owned combination and named installed TPU presets to consider; with `fine-detail` and `visible-bottom` it named the missing 0.2 mm nozzle and smooth plate.
- On a temporary profile extended with a 0.2 mm nozzle, a smooth plate and PETG, the revolved bowl (230 mm) ranked 12 combinations from installed Studio **02.08.02.61** presets: the mounted PLA without needs, PETG for `water`, the smooth plate for `visible-bottom,rigid`, and the 0.2 mm variant of the loaded filament for `fine-detail` with a 3-4x time caution. Nozzle variants of a loaded filament are treated as the same spool.
- Synthetic tests cover mounted preference, material rules, nozzle variants and missing variants, large-part nozzle penalty, plate finish, service temperature, TPU and abrasive exclusions, supports from overhangs, tall narrow parts, oversize parts, the built-in fallback and the CLI on a real mesh. `python3 scripts/check.py` passed 121 tests with its static and clean-copy installer checks.
- Rankings were not sliced or printed in this check; comparing sliced alternatives is phase 3.

## Equipment profile and Studio GUI import — 2 December 2026

- `b360 equipment sync` imported the local Bambu Studio **02.08.02.61** GUI selection: A1, 0.4 mm nozzle preset and one loaded filament preset with its color. The plate selection was reported for information only and not recorded as mounted. The resulting profile and command output contained no device identifier or access code; validation against installed presets passed.
- With that profile, `b360 prepare` on the SolidCraft example plate sliced with the mounted nozzle, the declared plate and the loaded filament, and reported no physical changes. Requesting a 0.2 mm nozzle did not inherit the 0.4-specific filament preset and reported both the nozzle change and the unloaded filament.
- An unknown filament preset name was refused without changing the saved profile.
- Studio's own log files are encrypted; no printer telemetry was read. Live AMS or nozzle state would require the printer's MQTT channel and its credentials, which this project does not use.
- Synthetic tests cover profile round-trip and permissions, refused changes, preset validation, explicit-versus-mounted defaults, physical-change reports, freshness warnings, whitelisted Studio import and the mounted build volume in `cad360 check`. `python3 scripts/check.py` passed 109 tests with its static and clean-copy installer checks.

## Backend-independent mesh precheck — 2 December 2026

- `cad360 check` was run against SolidCraft **0.30.1** on the example plate (`.sc` exported to a temporary 3MF, and its STL), a revolved bowl design (`.sc` and 3MF) and a sliced Bambu project 3MF with component references. Each reported one closed, consistently oriented shell and no warnings with a 256 mm build volume. The plate measured 4727.6 mm³ against 4727.4 mm³ analytically; the difference is hole tessellation.
- With a 100 mm build volume the bowl failed `--strict` with exit code 1.
- Synthetic tests cover binary/ASCII STL, 3MF units, transforms and production-extension components, open and inverted meshes, inconsistent winding, shells in mid-air versus internal cavities, wide ceilings, plate-mode bed fit and `.sc` export through the selected CLI. `python3 scripts/check.py` passed 100 tests with its static and clean-copy installer checks.
- The analysis module is the unchanged legacy Fusion `fdm.py`; the Fusion add-in itself was not exercised in this session.

## Recorded integration checks — 18 October 2026

- The original automated suite passed **34 tests**, using synthetic fixtures without cloud accounts or physical printing.
- The agent skill passed the `skill-creator` validator.
- Fusion **2705.1.30**: a temporary design exercised BRep and mesh inspection, parameters in declared units (20 mm and 10 degrees), plate FDM checks, mixed STL/3MF exports and F3D archive export. The original design was restored without changing its timeline.
- A mismatched `document_id` was rejected before command execution.
- Mixed STL export contained 24 triangles with X bounds of 0–40 mm; exported files were nonempty.
- Bambu Studio **02.08.02.61**: real slicing from STL and 3MF, including Fusion exports, with A1 PLA 0.4, detailed PLA 0.2 and structural PETG 0.4 configurations, plus automatic orientation.
- Sliced projects contained G-code; ZIP integrity, checksums and embedded printer/nozzle/plate/material settings were verified.
- Integrity and concurrency checks rejected modified projects/presets, duplicate uncertain submissions and concurrent attempts to reserve the same job.

These application versions describe the tested installation. They do not establish compatibility with every version, operating system or printer.

## Unverified behavior and limitations

- **No cloud submission, physical print start or print completion has been verified.** The GUI integration check encountered a disconnected-printer warning and a computer-control timeout.
- Cloud submission is a workflow through the official authenticated Bambu Studio GUI, not a `b360` cloud endpoint. Opening a project or recording a state does not prove submission.
- Preset selection is guided by part requirements and slicer results; it does not establish global optimality, mechanical strength or photographic likeness.
- Geometric checks do not certify minimum wall thickness, exact collisions, adhesion or load capacity.

## P0 follow-up — 21 October 2026

- **66 automated tests passed**, including staged-blob vs working-copy behavior, removed
  historical secrets, author/committer identities, commit messages, diagnostic redaction,
  private/generated files, and actual opt-in hook rejection in temporary repositories.
- Combined Python 3.9/shell syntax, local documentation links, skill metadata and clean-copy
  installation/help/uninstall checks passed. Workflow YAML and trigger/permission structure
  were checked locally. No new GitHub Actions run has been observed yet; publication is pending.
- Live Fusion **2705.1.30**: created the supplied 40 × 30 × 4 mm example plate with two 3.4 mm
  through holes, checked dimensions, inspected screenshots, passed strict FDM screening and
  exported nonempty STL, 3MF and F3D. Restored the original document without changing its timeline.
- Real Bambu Studio **02.08.02.61** slicing: A1 0.4, PLA Basic, textured PEI, Standard 0.20 mm,
  2 walls, 15% infill, supports disabled. One sliced plate with embedded G-code, settings and
  checksum verified, intact archive and no object reported outside the plate.
- Slicer estimates: **774 seconds, 3.42 g, 20 layers**. Traditional-timelapse warnings were
  preserved. These estimates are not physical measurements.
- Handoff integrity check passed; the job remains `not_submitted`. The user requested
  preparation only. Studio Preview, physical hardware setup, cloud submission and physical
  completion remain unverified. Private CAD/job evidence remains excluded from Git.

## Reproducing automated checks

On 20 October 2026 the expanded suite passed **44 tests**, including the installer cases
below. Python/shell syntax, local documentation links and the skill validator also passed.
Live Fusion modeling, slicing and cloud submission were not repeated for this documentation
and installation update.

```bash
python3 -m unittest discover -s tests -v
```

The suite also includes isolated installer checks added for public installation: fresh/repeated install, paths with spaces, conflict preservation, dry run, checkout relocation, legacy skills, rollback after receipt failure, custom AddIns paths and uninstall. These checks do not modify the real user's installation.

Live Fusion/Studio checks require those applications and separate integration testing. Use a new temporary design and ignored output directory. Any physical print requires a specific user request, an available printer and visual review in Studio; it is not part of automated development tests.
