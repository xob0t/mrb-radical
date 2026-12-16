# Mother Russia Bleeds browser VPK builder

A static web page (`web/`) where a player picks or drops their own Steam PC copy of Mother Russia Bleeds
(`Mother Russia Bleeds`, build `1390163`, app `361300`) and the browser builds a complete, self-contained
`MotherRussiaBleeds.vpk` locally using Pyodide and the Chromium File System Access API. Nothing is uploaded, and no
toolchain or Unity editor is needed.

The CRT HUD UI follows Terminator 2D's builder (`xob0t/t2d-radical`, `web/`), and the encrypted-base / texture-pack
pipeline follows Rubinite's builder (`xob0t/rubinite-radical`, `web/`), reusing Radical's shared `tools/web-builder/`
(`export_base.py`, `livearea.py`, `trp.py`, `base_crypto.py`/`base_crypto.js`, `zip_stream.js`, `worker_helpers.js`).

## How the browser builds the VPK

Mother Russia Bleeds shipped on **Unity 5.3.6p5 (Mono)** with `3.2 GiB` of data (`2.7 GiB` of `.resS` textures,
`505 MiB` of `.resource` audio, `51 MiB` of serialized scene/asset files). The browser builder mounts the player's
Steam folder read-only via `WORKERFS` (so `.resS` files are never copied whole into browser RAM) and reproduces
everything `scripts/vita/stage_data.py` stages into `app0:/data` inside the VPK:

| Piece | Source | How the browser handles it |
|---|---|---|
| Game code & shaders | Prebuilt `dn2cpp` ARMv7 `eboot.bin`, `param.sfo`, `cg/`, `shader-cache.bin`, `typetrees/6000.3.23f1.bin`, `radical-game.txt` (`app0:/data`) | Exported from the CLI VPK by `export_base.py`; `eboot.bin` and `shader-cache.bin` are served encrypted and decrypted in-browser with a key derived from the player's shipped Steam `Managed/*.dll` files (`radical/steam-builds.json`) |
| Unity 5.3 -> 6000.3 data | `Mother Russia Bleeds_Data` serialized files (`51.3 MiB`) | Converted in-browser by U2's pure-Python converter (`tools/upgrade/convert/stage.py`) using decrypted `layouts-5.3.json` and `layouts-6000.3.json`, verified byte-for-byte against `plan.json` |
| U2 metadata & first-use | `RuntimeInitializeOnLoads.json`, `ScriptingAssemblies.json`, `app.info`, `radical-first-use.txt` | Decrypted from `base/` and verified by SHA-256 against `plan.json` |
| Texture substitution pack | Converted serialized files + `.resS` byte ranges read on demand from `WORKERFS` | Built by `tools/textures/texture_build.py` + `tools/textures/rules.py` + pure-NumPy `tools/textures/texture_codecs.py`, verified texture-by-texture against `plan.json`; all 48 `.resS` files (`2.7 GiB`) are omitted from the VPK |
| Audio streams (`.resource`) | Player's `Mother Russia Bleeds_Data/*.resource` (`504.7 MiB`) | Verified by SHA-256 against `plan.json` and streamed directly from disk into `data/` in 4 MiB chunks |
| LiveArea artwork | Site-hosted `base/store/` copies of Steam store art pinned by `radical/livearea.json` | Composed and validated in-browser by `tools/mrb_livearea.py` + Radical's `livearea.py` |
| Native PS Vita trophies | Site-hosted `base/trophies.json` + `base/trophy_icons.zip` | Packed into `sce_sys/trophy/MRBR00001_00/TROPHY.TRP` by `tools/mrb_trophies.py` + Radical's `trp.py` |

## Encrypted base

Nothing the game ships is served readable in the static site. At staging time, `scripts/vita/stage_web.py` encrypts
every game-derived file in `web/base/` (`eboot.bin`, `shader-cache.bin`, `plan.json`, `first-use.txt`,
`layouts-5.3.json`, `layouts-6000.3.json`, `RuntimeInitializeOnLoads.json`, `ScriptingAssemblies.json`, `app.info`)
using Radical's `tools/web-builder/base_crypto.py` with a key derived from the four pinned Steam `Managed/*.dll` files
listed in `radical/steam-builds.json` (`Assembly-CSharp.dll`, `Assembly-CSharp-firstpass.dll`, `Rewired_Core.dll`,
`UnityEngine.UI.dll`).

Plain files in `web/base/` are limited to non-game-asset metadata and publicly redistributable inputs:
`base-manifest.json`, `param.sfo`, `radical-game.txt`, `cg/`, `typetrees/`, `steam-builds.json`, `livearea.json`,
`trophies.json`, `trophy_icons.zip`, and `store/` (SHA-256-pinned Steam store images).

## Staging the site

```
# 1. Build the U2 player, Vita texture pack, ARMv7 dn2cpp VPK, and local slim data
python -I tools/upgrade/convert/runtime.py work/unity-runtime
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I tools/textures/build_pack.py
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection --precompile-shaders
RADICAL_ROOT=<radical> MRB_PLAYER=work/u2/player python -I scripts/vita/stage_data.py \
    --local work/stage-local --schemas <radical>/work/typetrees

# 2. Stage the static site into work/web-site (requires the `cryptography` Python package)
RADICAL_ROOT=<radical> python -I scripts/vita/stage_web.py \
    --staged work/stage-local --schemas <radical>/work/typetrees [--serve 8080]
```

Open `http://127.0.0.1:8080/web/` in desktop Chrome or Edge to test locally.
Pass `--store-images <dir>` / `--trophies-cache <dir>` to reuse cached Steam store artwork and trophy assets offline.
Pass `--allow-stale-radical` only for local test staging when the VPK was built from an older Radical revision.

## Tests

```
python -I tools/test_web_builder.py
node --check web/app.js web/worker.js web/pyrun.js web/vpk.js
```
