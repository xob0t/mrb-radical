# Mother Russia Bleeds browser VPK builder

The [browser builder](https://xob0t.github.io/mrb-radical/web/) accepts Steam build `1390163` and GOG
Windows installer `2.4.0.6`. Select the GOG game folder or its `windows_x64` subfolder (the builder ignores
`windows_x86`). Pyodide, `.NET 11` Browser WebAssembly, LLVM/Clang WebAssembly, and the Chromium File System
Access API build `MotherRussiaBleeds.vpk`—including `eboot.bin`—100% locally on your computer. No game files
are uploaded, and **zero encrypted game assets or game executables are hosted**.

## How the browser builds the VPK

Mother Russia Bleeds shipped on **Unity 5.3.6p5 (Mono)** with `3.2 GiB` of data (`2.7 GiB` of `.resS` textures,
`505 MiB` of `.resource` audio, `51 MiB` of serialized scene/asset files). The browser builder mounts the player's
game folder read-only via `WORKERFS` (so `.resS` files are never copied whole into browser RAM) and builds every
output client-side:

| Piece | Source | How the browser builds it |
|---|---|---|
| Game executable (`eboot.bin`) | Player's own Unity 5.3 `Managed/*.dll` + open-source Radical AOT toolchain (`aot-toolchain-v1`) | `web/aot_mrb_worker.js` runs `tools/web-aot/` (`.NET 11` WASM: Roslyn `MrbCompat` → `MrbUpgrade.Rewriter` 5.3→6000.3 → Roslyn `MrbDiag` → Roslyn `MrbRadical` + 6 Cecil passes → `RadicalDn2Cpp`), then compiles the generated C++17 to ARMv7-A via `llvm.wasm` (Clang PCH + parallel Web Workers + `ld.lld --target2=rel`), `vita-elf-create.wasm`, `relpack.js`, and `fself.js`. |
| First-launch shader jobs | Converted 6000.3 serialized files + plain `cg/` + plain `builtin-cg.json` | Generated client-side as `cg-jobs.bin` by Radical's `cg_jobs.py`. |
| Unity 5.3 → 6000.3 data | `Mother Russia Bleeds_Data` serialized files + `Managed/*.dll` | `convert/cil_layouts.py` extracts 5.3 & 6000.3 MonoBehaviour layouts directly from the player's 5.3 `Managed/*.dll`; U2's pure-Python converter (`tools/upgrade/convert/stage.py`) converts all serialized files in-browser. |
| U2 metadata, first-use & AOT reflection hints | Player's `globalgamemanagers` + converted 6000.3 data + plain numeric `first-use-hints.json` | `app.info` comes from `PlayerSettings`; `RuntimeInitializeOnLoads.json` & `ScriptingAssemblies.json` come from clean-room constants; `radical-first-use.txt` is expanded from numeric `first-use-hints.json` via `BuildSettings`; `engine-classes.txt` & `persistent-calls.tsv` are scanned client-side by Radical's `engine_classes.py` & `persistent_calls.py`. |
| Texture substitution pack | Converted serialized files + `.resS` byte ranges read on demand from `WORKERFS` | Discovered dynamically via `subst.inventory` and built by `tools/textures/texture_build.py`. `subst.skippable_streams` omits all substituted `.resS` files (`2.7 GiB`). |
| Audio streams (`.resource`) | Player's `Mother Russia Bleeds_Data/*.resource` (`504.7 MiB`) | Verified and streamed directly from disk into `data/` in 4 MiB chunks. |
| LiveArea artwork | Site-hosted `base/store/` copies of Steam store art pinned by `radical/livearea.json` | Composed and validated in-browser by `tools/mrb_livearea.py` + Radical's `livearea.py`. |
| Native PS Vita trophies | Site-hosted `base/trophies.json` + `base/trophy_icons.zip` | Packed into `sce_sys/trophy/MRBR00001_00/TROPHY.TRP` by `tools/mrb_trophies.py` + Radical's `trp.py`. |

## Open-source format 3 base (`web/base/`)

Both Steam and GOG share the single unified open-source `web/base/` directory (format 3, `aot_mode: "browser"`,
zero `.enc` files, zero hosted `eboot.bin`). Every file is pinned by exact size and SHA-256 in `base-manifest.json`
and verified by the browser before use (including uncompressed `llvm.wasm` and every `.NET` `_framework/` resource):

- `param.sfo` (pure-Python `export_base.make_param_sfo`) and `radical-game.txt`
- `builds.json` (combined Steam `1390163` + GOG `2.4.0.6` install verification pins)
- `cg/` custom Cg shaders and `builtin-cg.json` (extracted from Radical's C++ shader tables)
- `first-use-hints.json` (zero-IP numeric preload table validated by `first_use_hints.validate_hints`)
- `typetrees/6000.3.23f1.bin` (Unity 6000.3.23f1 type-tree schema)
- `livearea.json`, `store/*`, `trophies.json`, `trophy_icons.zip`
- `aot/sources.tar.gz` (MRB's open-source C# compat/diag sources and retarget JSON tables)
- `aot/unity-6000.tar.gz` (Unity 6000.3.23f1 player reference modules + MIT `netstandard` 2.1 facades)
- `aot/llvm.wasm.gz`, `aot/vita-elf-create.wasm`, `aot/headers.tar.gz`, `aot/sdk.tar.gz`, `aot/bcl-win-11.tar.gz` (from `xob0t/radical` release pinned in `web/aot-toolchain.json`)
- `aot/mrb-aot-wasm/_framework/` (published `.NET 11` Browser WASM `tools/web-aot/MrbAotWasm.csproj`)

## Staging and GitHub Pages deployment

GitHub Actions (`.github/workflows/web-builder.yml`) builds and deploys
**[https://xob0t.github.io/mrb-radical/](https://xob0t.github.io/mrb-radical/)** automatically on every push to `main`
with zero private release bundles and zero game files on CI:

1. Runs Radical's `tools/web-builder/tests` and MRB's `tools/test_web_builder.py` + `tools/test_web_install.mjs`.
2. Publishes `tools/web-aot/MrbAotWasm.csproj` with the `.NET 11` preview SDK + `wasm-tools`.
3. Downloads and SHA-256-verifies Radical's open-source `aot-toolchain-v1` artifacts (`web/aot-toolchain.json`) and
   fetches Unity 6000.3.23f1 player modules + `NETStandard.Library.Ref` 2.1.0 facades.
4. Generates `typetrees/6000.3.23f1.bin`, stages `site/` with `scripts/vita/stage_web.py --assemble-site` and
   `--stage-open-base`, verifies every file with `--verify-base`, and deploys to GitHub Pages.

To test locally, run `python -I scripts/vita/build_web_base.py --aot-toolchain <dir> --mrb-aot-wasm <dir> --serve 8080`
and open `http://127.0.0.1:8080/web/` in desktop Chrome or Edge.
