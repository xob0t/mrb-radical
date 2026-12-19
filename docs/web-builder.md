# Mother Russia Bleeds browser VPK builder

A static web page (`web/`) where a player picks or drops their own Steam PC copy of Mother Russia Bleeds
(`Mother Russia Bleeds`, build `1390163`, app `361300`) and the browser builds a complete, self-contained
`MotherRussiaBleeds.vpk` locally using Pyodide and the Chromium File System Access API. Nothing is uploaded, and no
toolchain or Unity editor is needed.

The page uses the verified Steam artwork already staged in `base/store/`. The encrypted-base / texture-pack
pipeline follows Rubinite's builder (`xob0t/rubinite-radical`, `web/`), reusing Radical's shared `tools/web-builder/`
(`export_base.py`, `livearea.py`, `trp.py`, `base_crypto.py`/`base_crypto.js`, `zip_stream.js`, `worker_helpers.js`).

## How the browser builds the VPK

Mother Russia Bleeds shipped on **Unity 5.3.6p5 (Mono)** with `3.2 GiB` of data (`2.7 GiB` of `.resS` textures,
`505 MiB` of `.resource` audio, `51 MiB` of serialized scene/asset files). The browser builder mounts the player's
Steam folder read-only via `WORKERFS` (so `.resS` files are never copied whole into browser RAM) and reproduces
everything `scripts/vita/stage_data.py` stages into `app0:/data` inside the VPK:

| Piece | Source | How the browser handles it |
|---|---|---|
| Game code & shaders | Prebuilt `dn2cpp` ARMv7 `eboot.bin`, `param.sfo`, `cg/`, `cg-jobs.bin` or `shader-cache.bin`, `typetrees/6000.3.23f1.bin`, `radical-game.txt` (`app0:/data`) | Exported from the CLI VPK by `export_base.py`; `eboot.bin` and the shader bundle are served encrypted and decrypted in-browser with a key derived from the player's shipped Steam `Managed/*.dll` files (`radical/steam-builds.json`) |
| Unity 5.3 -> 6000.3 data | `Mother Russia Bleeds_Data` serialized files (`51.3 MiB`) | Converted in-browser by U2's pure-Python converter (`tools/upgrade/convert/stage.py`) using decrypted `layouts-5.3.json` and `layouts-6000.3.json`, verified byte-for-byte against `plan.json` |
| U2 metadata & first-use | `RuntimeInitializeOnLoads.json`, `ScriptingAssemblies.json`, `app.info`, `radical-first-use.txt` | Decrypted from `base/` and verified by SHA-256 against `plan.json` |
| Texture substitution pack | Converted serialized files + `.resS` byte ranges read on demand from `WORKERFS` | Built by `tools/textures/texture_build.py` using the port's texture rules and verified texture by texture against `plan.json`. The VPK omits all 48 `.resS` files (`2.7 GiB`). |
| Audio streams (`.resource`) | Player's `Mother Russia Bleeds_Data/*.resource` (`504.7 MiB`) | Verified by SHA-256 against `plan.json` and streamed directly from disk into `data/` in 4 MiB chunks |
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
handles padded textures and mip chains. Workers verify each converted file and texture against the release
plan. The main worker assembles the compressed blocks in release order and verifies the finished pack.

## Encrypted base

Nothing the game ships is served readable in the static site. At staging time, `scripts/vita/stage_web.py` encrypts
every game-derived file in `web/base/` (`eboot.bin`, `cg-jobs.bin` or `shader-cache.bin`, `plan.json`, `first-use.txt`,
`layouts-5.3.json`, `layouts-6000.3.json`, `RuntimeInitializeOnLoads.json`, `ScriptingAssemblies.json`, `app.info`)
using Radical's `tools/web-builder/base_crypto.py` with a key derived from the four pinned Steam `Managed/*.dll` files
listed in `radical/steam-builds.json` (`Assembly-CSharp.dll`, `Assembly-CSharp-firstpass.dll`, `Rewired_Core.dll`,
`UnityEngine.UI.dll`).

Plain files in `web/base/` are limited to non-game-asset metadata and publicly redistributable inputs:
`base-manifest.json`, `param.sfo`, `radical-game.txt`, `cg/`, `typetrees/`, `steam-builds.json`, `livearea.json`,
`trophies.json`, `trophy_icons.zip`, and `store/` (SHA-256-pinned Steam store images).

## Building a release base

On a trusted Windows build machine with the game, the port prerequisites and a built
Radical checkout, set `RADICAL_ROOT` and run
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
3. Reads the pinned release tag from `web/base-release.txt` (semantic version `vMAJOR.MINOR.PATCH`), downloads `mrb-web-base.tar.gz` and `mrb-web-base.tar.gz.sha256` from that GitHub Release, and verifies and extracts them into `site/web/base` via `scripts/vita/stage_web.py --verify-bundle ... --sha256-file ... --extract-to site/web/base`.
4. Uploads and deploys `site/` to GitHub Pages.

To ship a new base release: upload `mrb-web-base.tar.gz` and `mrb-web-base.tar.gz.sha256` to the next `vX.Y.Z` GitHub Release (keep it a draft if it requires a `web/` change not yet on `main`), update `web/base-release.txt` on `main`, and publish the release. Publishing triggers the workflow to verify and deploy the pinned base.

## Tests

```
python -I tools/test_web_builder.py
node --check web/app.js
node --check web/worker.js
node --check web/pyrun.js
node --check web/dxt.js
node --check web/vpk.js
```
