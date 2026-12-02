# FusionBridge

**Build CAD parts in SolidCraft with an AI assistant, inspect the geometry, and prepare sliced Bambu Studio projects. Autodesk Fusion remains supported as a legacy backend.**

FusionBridge uses **SolidCraft by default** through `cad360`, which launches its installed native CLI. Existing Autodesk Fusion workflows keep the original `f360` client and add-in, also accessible with `cad360 --backend fusion`. `b360` prepares sliced projects from either CAD's STL/3MF exports. All CLIs also work directly from a terminal.

[Guida in italiano](docs/README.it.md) · [Installation and troubleshooting](docs/installation.md) · [Default agent workflow](skill/cad360/SKILL.md) · [Legacy Fusion workflow](skill/fusion360/SKILL.md)

## What works today

- **Model in SolidCraft:** run native command scripts, inspect geometry and parameters, render snapshots, save editable `.sc` designs and export STL/3MF/STEP. Its own MCP server can also be launched through `cad360 mcp`.
- **Check printability on any backend:** `cad360 check` screens `.sc` designs or STL/3MF exports for open meshes, shells in mid-air, bed contact, overhangs, bridges and build-volume fit.
- **Maintain Fusion designs:** existing Python scripts, helpers, document guards, inspection, FDM prechecks and exports remain available through unchanged `f360` commands.
- **Prepare A1 jobs:** resolve installed printer/material/process presets, slice with the real Bambu Studio CLI, and inspect embedded G-code, settings, estimates and warnings.
- **Know your equipment:** a local profile records owned nozzles, plates and filaments and the mounted setup, can import the Bambu Studio GUI selection, and supplies job defaults and physical-change warnings.
- **Review before printing:** produce a checked project for the official Bambu Studio interface and record observed submission states.

**Supported installation: macOS. Current slicing target: Bambu Lab A1**, with 0.4 or 0.2 mm nozzles and installed compatible PLA, PETG, TPU, TPU for AMS, PLA-CF and PETG-CF presets. Fibre-filled presets need a hardened nozzle (`--hardened-nozzle` or the equipment profile); plain TPU is fed from the external spool. Windows/Linux installation and other printer models are not currently supported by this workflow.

Cloud submission and physical print completion remain **unverified**. `b360` does not upload files or start a print. Sending a job uses the authenticated Bambu Studio interface, manually or through an assistant with computer-control tools. See [verification scope](VERIFICATION.md).

## Install

You need Git, **Python 3.9+**, and [SolidCraft](https://solidcraft.io/) installed separately. The default integration was exercised with SolidCraft **0.30.1**. [Autodesk Fusion](https://www.autodesk.com/products/fusion-360/overview) is needed only for legacy Fusion work. Install [Bambu Studio](https://bambulab.com/en/download/studio) if you want slicing. A cloud account and configured printer are needed only when sending a print through Studio.

```bash
git clone https://github.com/PaoloStillittano/fusionBridge.git
cd fusionBridge
./install.sh --dry-run
./install.sh --agent codex
```

Use `--agent claude`, `--agent both` (the default), or `--agent none` for CLI-only use. Both the default `cad360` and legacy `fusion360` skills are installed for the selected agents. `--skip-fusion` skips the optional legacy add-in; existing owned Fusion links remain compatible. No pip packages are required. The installer creates user-level symlinks and downloads nothing; **keep the checkout in place**.

If `cad360` is not found, add this to your current terminal, and optionally your shell configuration:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

```bash
cad360 doctor
b360 doctor   # optional: checks Studio, not cloud login or printer connectivity
```

`cad360` discovers `solidcraft-cli` on PATH or in the standard macOS app locations. Override with `cad360 --solidcraft '/path/to/SolidCraft.app' doctor` or `SOLIDCRAFT_CLI`. The assistant needs local shell access or a configured native MCP client. The installer does not configure MCP clients. See the [installation guide](docs/installation.md) for paths, updates, conflicts, uninstall and sandbox troubleshooting.

## First part: a plate with two holes

Run from the repository directory. The script creates an isolated SolidCraft design; use fresh output paths.

```bash
mkdir -p outputs
cad360 run examples/plate.json --save outputs/plate.sc \
  --out outputs/plate.stl --out outputs/plate.3mf
cad360 eval outputs/plate.sc
cad360 snapshot outputs/plate.sc --out outputs/plate.png --view iso
cad360 check outputs/plate.sc --bed 256x256x256 --strict
```

The example creates a **40 × 30 × 4 mm** plate with two **3.4 mm** through holes, **24 mm** apart. `plate_thickness` drives the extrusion; sketch sizes are numeric. Open the image and inspect the geometry before slicing. `check` exports the design to a temporary 3MF and applies the same FDM analysis as legacy `f360 fdm`; `--mode part` (default) evaluates each body at its own base, `--mode plate` keeps file positions on a global Z=0 bed. Keep the `.sc` for editable history. To change an existing design, pass its explicit path with `cad360 run changes.json --in outputs/plate.sc --save outputs/plate-revised.sc`.

`cad360` preserves native commands, output, exit codes and MCP stdio. Backend selection does not translate scripts or native document formats. If SolidCraft is unavailable it reports an error; it never redirects work to Fusion.

## Legacy Fusion compatibility

All existing `f360` commands and scripts retain their behavior. In Fusion, open **Utilities → Add-Ins → Scripts and Add-Ins → Add-Ins**, select **FusionBridge**, and click **Run**. If absent, use **+** to select this checkout's `addin/FusionBridge` directory. Then run:

```bash
f360 new
f360 exec examples/plate.py
f360 tree
f360 shot -o outputs/plate.png -v iso,front,top
f360 fdm --bed 256x256x256 --strict
f360 export outputs/plate.stl
f360 export outputs/plate.3mf
```

The Python example produces the same plate and refuses nonempty documents. Open its screenshots and inspect the model before proceeding. Save in Fusion or export F3D to retain its native editable design.

When editing an existing design, copy `document_id` from `f360 ping` or `tree` and guard subsequent commands:

```bash
f360 --document-id YOUR_DOCUMENT_ID params --set plate_thickness '5 mm'
cad360 --backend fusion --document-id YOUR_DOCUMENT_ID tree
```

## Record your equipment

```bash
b360 equipment set --printer A1 --model 'Bambu Lab A1' --nozzle 0.4 --plate textured \
  --own-nozzle 0.2 --own-plate smooth --slot 1 'Bambu PLA Basic @BBL A1' '#000000'
b360 equipment sync    # after Sync in Studio: imports its printer/nozzle preset and filaments
b360 equipment show
```

The profile is stored at `~/.config/fusionbridge/equipment.json` (override with `B360_EQUIPMENT` or `b360 --equipment PATH`), outside the repository. Names are checked against installed Studio presets and a mismatched change is not saved. `sync` reads only the selected machine preset, filament list/colors and plate selection from Studio's local configuration, never account data, access codes or device identifiers. It mirrors the printer only after Sync in Studio, and the plate always stays a manual declaration.

To pick the combination for a part, describe what it must withstand:

```bash
b360 recommend outputs/plate.sc --needs outdoor,impact
```

`recommend` ranks only owned combinations. It uses installed preset facts (material type, nozzle variants, supported plates, required nozzle hardness, softening temperature), the part geometry from `cad360 check` (size, overhangs, bridges, footprint) and your stated needs (`outdoor`, `heat`, `water`, `impact`, `snap-fit`, `flexible`, `rigid`, `strength`, `fine-detail`, `aesthetic`, `fast`, `visible-bottom`, `textured-bottom`, `no-supports`; `--service-temp C`). Each recommendation lists reasons, cautions, physical changes from the mounted setup and a ready `b360 optimize` command when b360 can slice it. Excluded combinations state why, and `consider_acquiring` names installed presets or equipment that would meet an unmet need. The ranking is explainable, not an optimum, and does not measure wall thickness or strength.

To compare real slicer results, add `--slice 2 --out outputs/jobs/plate-compare`. The best sliceable setups (after the first, preferring a different nozzle or filament) and the mounted setup as reference each run through `b360 optimize` into their own job directory; `comparison.json` lists time, grams, warnings, deposited support and trade-offs such as "66% faster, no physical changes". The selection keeps the needs ranking; a faster or lighter alternative is reported, not chosen automatically.

With a profile, omitted `--nozzle`, `--plate` and `--filament` default to the mounted setup (the filament only when a single preset is loaded), `cad360 check` uses the mounted printer's build volume, and every job reports `equipment.physical_changes`. The profile is a declaration, not live printer telemetry.

## Slice for Bambu A1

For an A1 with a 0.4 mm nozzle, PLA and textured PEI (or your mounted setup), start with:

```bash
b360 doctor
b360 presets filament --search PLA --compatible 'Bambu Lab A1 0.4 nozzle'
b360 optimize outputs/plate.stl --out outputs/jobs/plate-01 \
  --nozzle 0.4 --purpose balanced --plate textured
```

Open the `project` returned in `optimization.json` as a Bambu Studio project. Use its `job` path for `b360 handoff`. The [automatic preparation guide](docs/kit-and-fit.md) covers per-object settings and support checks. For a single run with settings you have already selected, use `b360 prepare`.

Both commands use installed presets. For new exports without `--filament`, they select the machine preset's default. To match your actual material, choose an exact name from `presets` and pass `--filament 'EXACT PRESET NAME'`.

Each job needs a **new output directory**. It contains input copies, resolved presets, the exact command, slicer logs, checksums and a sliced `project.3mf`. Studio uses an isolated data directory, separate from the GUI's account settings.

Choose `balanced`, `strength`, `detail` or `draft` for a starting process preset. You can specify installed process/material names, supports, plate type, orientation and selected process overrides. Use `b360 prepare --help` and the [Bambu workflow](skill/cad360/reference/bambu.md) for details. Preset selection does not prove optimality or physical strength.

For per-object settings, preserved layout, 3MF round-trip checks, toolpath regions and dimensional fit, see the [kit and fit guide](docs/kit-and-fit.md).

`handoff` verifies integrity and returns the project path; it does not open or upload it. Open that file **as a project** in Studio, inspect Preview, and check the actual printer, nozzle, filament, plate, layers and supports before **Print plate**. An uncertain Send result requires checking Device before retrying.

`b360 record` saves a state you actually observed; `b360 status` reads that local history. Neither provides live printer telemetry. Documentation, installation and slicing do not authorize a physical print.

## How it fits together

```text
Assistant / terminal → cad360 → installed SolidCraft CLI / native MCP → .sc + STL/3MF/STEP
                    → f360 (legacy) → localhost HTTP → FusionBridge add-in → Fusion API
STL/3MF from either CAD → b360 → installed Bambu Studio CLI → sliced project.3mf
User / GUI-capable assistant → authenticated Studio GUI → cloud-connected printer
```

This repository provides **three CLIs, two skills and the legacy Fusion add-in**. SolidCraft supplies its own MCP server; `cad360 mcp` passes through to it. The repository does not implement an additional MCP server or an autonomous agent.

| Component | Purpose |
| --- | --- |
| `cli/cad360` | Default SolidCraft launcher; explicit legacy Fusion routing |
| `addin/FusionBridge/` | Legacy add-in; executes queued commands on Fusion's main thread |
| `cli/f360` | Compatible legacy Fusion command-line client |
| `cli/b360`, `cli/printbridge/` | Installed preset resolution, equipment profile, slicing, project integrity and observed-state records |
| `cli/cad_check.py`, `cli/cad_fit.py` | Backend-independent mesh precheck and dimensional fit sheets |
| `skill/cad360/` | Default SolidCraft workflow and shared intake, FDM and Bambu references |
| `skill/fusion360/` | Legacy Fusion workflow, helpers and API notes |
| `examples/plate.json`, `examples/plate.py` | SolidCraft and legacy Fusion examples |
| `scripts/install.py` | Reversible user-level installation |

## Limits and privacy

- Geometric checks are screening tools, not proof of adhesion, collision-free toolpaths, minimum wall thickness or load capacity. `cad360 check` and legacy `f360 fdm` share one analysis: `--mode plate` checks global Z=0 and combined bounds, `part` checks individual bases. Neither replaces slicer review.
- In the Fusion backend, STEP explicitly rejects visible meshes; STL/3MF include supported visible solids and meshes with nonempty-file checks. SolidCraft exports follow its native contracts; inspect bodies and verify nonempty files.
- A successful command reports execution. Also inspect feature health, geometry, warnings and Preview. FusionBridge rollback covers only supported appended timeline entries; inspect SolidCraft batch rollback results too. A timed-out command may still be running.
- The legacy bridge listens on `127.0.0.1` and uses a private token file at `~/.fusion-bridge/connection.json`. Fusion `exec` runs Python inside your Fusion process: run trusted scripts only and do not expose the bridge publicly.
- Keep personal CAD files, photos, exports, sliced jobs, screenshots, logs and credentials under ignored `outputs/` or outside this repository. Do not attach unsanitized job bundles to public issues. See [AGENTS.md](AGENTS.md).

## Development

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check.py
python3 scripts/check_privacy.py --staged
```

The combined checks cover syntax, local documentation links, skill metadata, unit tests and
clean-copy installation. The privacy command checks the exact Git index and effective
identities; history mode also inspects older snapshots and commit messages. Optional local
hooks and the GitHub Actions workflow are described in the [development guide](docs/development.md).

Tests use synthetic fixtures and temporary directories. They do not use cloud accounts or start prints. Installer tests leave your real application and skill directories untouched. Live Fusion and Studio integration checks are separate; [VERIFICATION.md](VERIFICATION.md) states the recorded scope.

`addin/FusionBridge/fbridge/fdm.py` is pure Python and also used by `cad360 check`; keep it free of Fusion imports. After changing `helpers.py`, `commands.py` or `fdm.py`, run `f360 reload`. Changes to `server.py` or `FusionBridge.py` require stopping and restarting the add-in.

For SolidCraft scripts, start with [examples/plate.json](examples/plate.json), `cad360 commands` and `cad360 exec engine.describe`. Legacy Fusion scripts use the [helper reference](skill/fusion360/reference/helpers.md), [Fusion API notes](skill/fusion360/reference/fusion-api.md), and [recipes](skill/fusion360/reference/recipes.md).
