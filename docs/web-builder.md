# Mother Russia Bleeds browser VPK builder

The [browser builder](https://xob0t.github.io/mrb-radical/web/) accepts Steam build `1390163` and GOG
Windows installer `2.4.0.6`. Select the GOG game folder or its `windows_x64` subfolder. The builder ignores
`windows_x86`. Pyodide and the Chromium File System Access API build `MotherRussiaBleeds.vpk` locally.
No game files are uploaded.

The browser looks up the SHA-256 of `Assembly-CSharp.dll` in `builds.json` to choose the release directory.
The worker checks all six file hashes for that build before using its encrypted files. Steam and GOG have
different assemblies and serialized data, so each has its own executable, conversion plan and encrypted base.
Both bundles use the original internal filename `steam-builds.json` for their respective store's pins.

The page uses the verified Steam artwork already staged in `base/store/`. The encrypted-base / texture-pack
pipeline follows Rubinite's builder (`xob0t/rubinite-radical`, `web/`), reusing Radical's shared `tools/web-builder/`
(`export_base.py`, `livearea.py`, `trp.py`, `base_crypto.py`/`base_crypto.js`, `zip_stream.js`, `worker_helpers.js`).

## How the browser builds the VPK

Mother Russia Bleeds shipped on **Unity 5.3.6p5 (Mono)** with `3.2 GiB` of data (`2.7 GiB` of `.resS` textures,
`505 MiB` of `.resource` audio, `51 MiB` of serialized scene/asset files). The browser builder mounts the player's
game folder read-only via `WORKERFS` (so `.resS` files are never copied whole into browser RAM) and reproduces
everything `scripts/vita/stage_data.py` stages into `app0:/data` inside the VPK:

| Piece | Source | How the browser handles it |
|---|---|---|
| Game code | Prebuilt `dn2cpp` ARMv7 `eboot.bin`, `param.sfo`, `cg/`, `builtin-cg.json`, `typetrees/6000.3.23f1.bin`, `radical-game.txt` (`app0:/data`) | Exported from the CLI VPK by `export_base.py(..., client_cg_jobs=True)`; **only `eboot.bin`** is served encrypted and decrypted in-browser with a key derived from the player's shipped `Managed/*.dll` files (`radical/steam-builds.json` or `radical/gog-builds.json`) |
| First-launch shader jobs | Converted 6000.3 serialized files + plain `cg/` + plain `builtin-cg.json` | Generated client-side in-browser as `cg-jobs.bin` by Radical's `cg_jobs.py` (zero game-derived shader bundles hosted) |
| Unity 5.3 -> 6000.3 data | `Mother Russia Bleeds_Data` serialized files (`51.3 MiB`) + `Managed/*.dll` | `convert/cil_layouts.py` extracts 5.3 & 6000.3 MonoBehaviour layouts directly from the player's 5.3 `Managed/*.dll`; U2's pure-Python converter (`tools/upgrade/convert/stage.py`) converts all serialized files in-browser (no `plan.json` or hosted `layouts-*.json`) |
| U2 metadata & first-use | Player's `globalgamemanagers` + plain zero-IP `first-use-hints.json` | `app.info` is derived from `PlayerSettings`; `RuntimeInitializeOnLoads.json` & `ScriptingAssemblies.json` come from clean-room port constants; `radical-first-use.txt` is expanded client-side from numeric `first-use-hints.json` via `BuildSettings` |
| Texture substitution pack | Converted serialized files + `.resS` byte ranges read on demand from `WORKERFS` | Discovered dynamically via `subst.inventory` and built by `tools/textures/texture_build.py` using the port's texture rules. `subst.skippable_streams` omits all substituted `.resS` files (`2.7 GiB`) |
| Audio streams (`.resource`) | Player's `Mother Russia Bleeds_Data/*.resource` (`504.7 MiB`) | Discovered dynamically and streamed directly from disk into `data/` in 4 MiB chunks |
| LiveArea artwork | Site-hosted `base/store/` copies of Steam store art pinned by `radical/livearea.json` | Composed and validated in-browser by `tools/mrb_livearea.py` + Radical's `livearea.py` |
| Native PS Vita trophies | Site-hosted `base/trophies.json` + `base/trophy_icons.zip` | Packed into `sce_sys/trophy/MRBR00001_00/TROPHY.TRP` by `tools/mrb_trophies.py` + Radical's `trp.py` |

### Conversion and texture packing

After checking the audio streams, the builder divides the serialized files among up to four Web Workers.
It keeps each file with its textures and assigns larger jobs first. Each worker has a separate Pyodide heap,
so the builder limits the count to half the reported logical CPUs and one worker per 2 GiB of reported RAM.
It uses a single worker on smaller machines and retries with one worker if a helper cannot start or runs
out of memory. Failed game file checks stop the build.

For single-level DXT1, DXT1A and DXT5 textures with dimensions divisible by four, `web/dxt.js` encodes
4×4 blocks directly from Pyodide memory. The NumPy implementation in `tools/textures/texture_codecs.py`
handles padded textures and mip chains. Workers convert each batch and encode their partial packs using
client-extracted layouts and dynamic `subst.inventory()` discovery. The main worker joins the compressed
blocks, verifies every referenced non-skippable audio/data stream range, generates `cg-jobs.bin` via
Radical's `cg_jobs.py`, and verifies the finished pack.

## Encrypted base

Nothing the game ships is served readable in the static site, and **no non-executable game-derived data files are hosted at all**. At staging time, `scripts/vita/stage_web.py` encrypts only `eboot.bin` (and optional local dev `shader-cache.bin`) using Radical's `tools/web-builder/base_crypto.py` with a key derived from the four pinned `Managed/*.dll` files listed in `radical/steam-builds.json` or `radical/gog-builds.json` (`Assembly-CSharp.dll`, `Assembly-CSharp-firstpass.dll`, `Rewired_Core.dll`, `UnityEngine.UI.dll`).

Plain files in `web/base/` are limited to open-source engine/port metadata and publicly redistributable inputs:
`base-manifest.json`, `param.sfo`, `radical-game.txt`, `cg/`, `builtin-cg.json`, `first-use-hints.json` (zero-IP numeric preload table with no game scene or asset names), `typetrees/`, `steam-builds.json`, `livearea.json`, `trophies.json`, `trophy_icons.zip`, and `store/` (SHA-256-pinned Steam store images).

## Building a release base

On a trusted Windows build machine with the game, the port prerequisites and a built
Radical checkout, set `RADICAL_ROOT`. For GOG set `MRB_GAME` to the installed `windows_x64` folder.
Use a clean worktree for each store so the converted player, VPK and texture pack all come from the same copy.
Run
`python -I scripts/vita/build_web_base.py`. This runs the steps below with
`--bundle`. For releases the Vita compiles the exported shader list on first launch
with `libshacccg.suprx`. The game saves a checkpoint every 24 new compilations.
After an interruption it may repeat work since the last checkpoint. Later launches
verify and reuse the completed pack.
Only the encrypted base bundle and its checksum go to Releases. The packager rejects
precompiled shader caches, including a cache supplied alongside the job list.
The browser can still open older releases with a cache. For local development,
use `python -I radical/build.py --arch armv7 --precompile-shaders` and omit
`--bundle` when staging a test site.
The public Pages job still verifies the pinned bundle and needs no SDK or game.
If the runner has already prepared the Unity runtime, set `MRB_UNITY_RUNTIME`
to its directory to reuse it across clean builds.

## Staging the site

```
# 1. Build the U2 player, Vita texture pack, ARMv7 dn2cpp VPK, and local slim data
python -I tools/upgrade/convert/runtime.py work/unity-runtime
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I tools/textures/build_pack.py
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection --first-launch-shaders
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I scripts/vita/stage_data.py \
    --local work/stage-local --schemas <radical>/work/typetrees

# 2. Stage the static site into work/web-site (requires the `cryptography` Python package)
#    Add `--bundle` to also write a deterministic work/web-base/mrb-web-base.tar.gz (+ .sha256)
#    for GitHub Releases / GitHub Pages deployment.
RADICAL_ROOT=<radical> python -I scripts/vita/stage_web.py \
    --staged work/stage-local --schemas <radical>/work/typetrees [--bundle] [--serve 8080]
```

Open `http://127.0.0.1:8080/web/` in desktop Chrome or Edge to test locally.
Pass `--store-images <dir>` / `--trophies-cache <dir>` to reuse cached Steam store artwork and trophy assets offline.
Pass `--allow-stale-radical` only for local test staging when the VPK was built from an older Radical revision (refused with `--bundle`).

## GitHub Pages deployment

The Pages workflow (`.github/workflows/web-builder.yml`) publishes **[https://xob0t.github.io/mrb-radical/](https://xob0t.github.io/mrb-radical/)** without storing any binaries or game-derived files in git:

1. Runs Radical's `tools/web-builder/tests` and MRB's `tools/test_web_builder.py` + `node --check`.
2. Runs `scripts/vita/stage_web.py --assemble-site site` to assemble the clean static UI and `web/py/` bundle.
3. Downloads each bundle and its `.sha256` sidecar, verifies the checksum, manifest and store pins with
   `stage_web.py --verify-bundle --store steam` or `--store gog`, then extracts it into the site.
4. Uploads and deploys `site/` to GitHub Pages.

| Store | Release tag file | Release asset | Pages directory |
|---|---|---|---|
| Steam | `web/base-release.txt` | `mrb-web-base.tar.gz` | `web/base/` |
| GOG | `web/gog-release.txt` | `mrb-web-base-gog.tar.gz` | `web/base-gog/` |

For a new game build, publish the encrypted bundle and its checksum on a new `vX.Y.Z` GitHub Release.
Update that store's tag file on `main` to deploy it. Publishing a release only triggers a Pages build if
`main` already points to that tag. This lets a release branch publish its assets before the builder changes
land. For a builder-only patch, keep both store tags and let the push to `main` deploy the site.

Local staging places the selected store's bundle under `web/base/` and generates a single-store `builds.json`.
Pages assembles both stores together.

## Tests

```
python -I tools/test_web_builder.py
node --test tools/test_web_install.mjs
node --check web/app.js
node --check web/install.js
node --check web/worker.js
node --check web/pyrun.js
node --check web/dxt.js
node --check web/vpk.js
```
