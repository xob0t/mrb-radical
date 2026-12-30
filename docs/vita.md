# Mother Russia Bleeds on the PS Vita (Radical)

Mother Russia Bleeds (`MRBR00001`, dn2cpp ARMv7, from U2's Unity 6000.3.23f1 player) builds, stages, boots, and runs all 49 scenes (34 story levels, `Level 8-6`, all 10 Survival arenas, `Menu`, `Loading`, `EndScore`, and `Credits`) plus persistent Vita saves on Vita3K, and runs the 46-scene real-hardware benchmark in [docs/vita-perf.md](vita-perf.md) on PS Vita. The current Vita pack uses [approximate lighting on large sprites](vita-perf.md#11-vita-sprite-light-grid-and-texture-uploads), whole-texture substitution, and native Vita pad mapping through Rewired; local `--precompile-shaders` dev builds pack precompiled GXP blobs (`335` entries in the Section 14 build, `0` compile failures, `0` runtime misses), while browser VPKs compile shaders once on first launch from `app0:cg-jobs.bin`.

## Repeat it

Point `MRB_PLAYER` at U2's Unity 6000.3.23f1 player (or leave it unset to use `work/build/player`) and `RADICAL_ROOT` at a Radical checkout:

```
# 1. Build the texture substitution pack into work/textures/pack
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I tools/textures/build_pack.py

# 2. Stage slim data and the 6000.3.23f1 schema to the Vita host (Vita3K)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I scripts/vita/stage_data.py \
    --schemas <radical>/work/typetrees

# 3. Build the ARMv7 VPK (the wrapper auto-builds LiveArea art + TROPHY.TRP for vpk;
#    pass --no-livearea / --no-trophies to omit them, or --vita-livearea <dir> / --vita-trophy MRBR00001_00=<trp>)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection

# Standalone LiveArea art generation or injection into an existing VPK:
RADICAL_ROOT=<radical> python -I tools/mrb_livearea.py [--pack-vpk <vpk>]

# 4. Run Menu + Level 1-1 on Vita3K (holding the staged Data and typetrees versions)
RADICAL_ROOT=<radical> python -I scripts/vita/run.py --frames 1200 --seconds 420 \
    --env RADICAL_FIXED_DT=60 --env RADICAL_RENDER_SHOT=580,1180 --clear-saves \
    --arg -mrb-diag --arg -mrb-route --arg "Menu@600;Level 1-1@650"

# Optional: stage and run on a real PS Vita console (under that console's lock, screen-off default)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I scripts/vita/stage_data.py \
    --console <host> --schemas <radical>/work/typetrees
python -I <radical>/tools/vita-console/run.py --host <host> game \
    --vpk <vpk> --out work/vita/console --frames 1200 --seconds 300 --clear-saves \
    --env RADICAL_FIXED_DT=60 --env RADICAL_RENDER_SHOT=580,1180 \
    --arg=-mrb-diag --arg=-mrb-out --arg=ux0:data/radical-game/MRBR00001/mrb-diag \
    --arg=-mrb-route --arg="Menu@600;Level 1-1@650"
```

On real hardware `app0:` is read-only, so pass `--arg=-mrb-out --arg=ux0:data/radical-game/MRBR00001/mrb-diag` when running `MrbDiag`.

`scripts/vita/run.py` wraps Radical's `tools/recovered/vita_emu.sh` on `work/radical/recovered-build/armv7-dn2cpp/vpk/radical_vita_game.vpk` (`--vpk` for another) into `work/vita/emu`, holding the `Data` and `typetrees` version folders named by `stage.request` under the `stage-mrb` lock.

## Pack configuration (`radical/pack.json`)

The `vita` block configures:
- `title_id`: `MRBR00001` (`title`: `"Mother Russia Bleeds"`)
- `data`: `ux0:radical-data/mrb/Data`
- `platform`: `WindowsPlayer` (matches U2's player data and Rewired's Windows fallback hardware definitions)
- `cg_programs`: `cg/cg-programs.txt`
- `gc_time_slice_ms`: `3`
- The pack sets these Vita defaults in `env`. A later `--env NAME=value` in the run configuration overrides each setting independently.
  - `RADICAL_AUDIO_PRELOAD=0` and `RADICAL_AUDIO_KEEP_COMPRESSED=1` defer decoding to first play and keep clip data compressed to keep C-heap usage small.
  - `RADICAL_MRB_WALL_CAST=1` enables the port's wall cast optimization.
  - `RADICAL_LIGHT_SCISSOR=1` and `RADICAL_SPRITE_SPOT_SCISSOR=1` enable [spotlight clipping](vita-perf.md#10-vita-sprite-spotlight-clipping). `RADICAL_SPRITE_SPOT_OPAQUE=1` skips the extra alpha pass when the destination is already opaque.
  - `RADICAL_SPRITE_LIGHT_GRID=24` samples eligible sprite lighting every 24 screen pixels, with `RADICAL_GRID_NEON=1` (NEON), `RADICAL_GRID_COMPLEX=1` (larger meshes), `RADICAL_GRID_TWO=1` (2-light threshold), and `RADICAL_GRID_SPOT=1` (single spotlight threshold). Narrow highlights can change brightness. Use `--env RADICAL_SPRITE_LIGHT_GRID=0` for per-light rendering, or `16` for a finer grid at higher CPU cost.
  - `RADICAL_SPRITE_RECT_MESH_OVER=1024` simplifies large tight sprite meshes to render-only 4-vertex quads.
  - `RADICAL_FIRST_USE_RESERVE_BLOCK=1` reserves a shared 16 MiB CDRAM block during scene load when first-use uploads need it.
  - `RADICAL_TEXTURE_SUBST_REUSE_HEADER=1` reuses validated headers for eligible non-readable textures when the data requires the bound texture pack.

To reproduce the previous pack settings on the same engine, pass `--env RADICAL_SPRITE_SPOT_OPAQUE=0 --env RADICAL_SPRITE_LIGHT_GRID=0 --env RADICAL_GRID_NEON=0 --env RADICAL_TEXTURE_SUBST_REUSE_HEADER=0`. Both scissor switches remain enabled.

## Textures

`tools/textures/build_pack.py` and `tools/textures/rules.py` (adapted from `rubinite-radical`, MIT) build a Radical texture substitution pack (`docs/texture-subst.md` in Radical) so MRB's uncompressed pixel-art sheets (~501 MiB in `Menu` alone) fit in Vita CDRAM:

- **Point-filtered sprites:** capped at `1024` px on the longer side (`2048` for very wide/tall sheets `>= 2048` px; see `tools/textures/rules.py`), compressed to DXT1 / DXT1A (1-bit binary alpha) / DXT5 by measured alpha; tiny pixel-art sprites `<= 64x64` px and sub-block textures (`< 4` px on either side) stay RGBA8.
- **Bilinear textures:** capped at `1024` px, DXT1/DXT1A/DXT5.
- **U2 pack result:** `4,023` textures (`2,723.7 MiB` source texels) -> `798.8 MiB` packed texels (`DXT5` `409.6 MiB` / 1,167; `DXT1A` `259.0 MiB` / 1,998; `DXT1` `128.3 MiB` / 630; `RGBA8` `1.8 MiB` / 227; `A8` 1), stored in `textures.bin` at `192.1 MiB` (LZ4).
- **Slim staging (`scripts/vita/stage_data.py`):** drops `Managed/`, `Plugins/`, and 48 `.resS` stream files whose textures are all served from the pack, shrinking staged data from `3,279.6 MiB` to `748.8 MiB` and writing `radical-textures.required` to bind the data to the pack's SHA-256. Supports both Vita3K host staging and `--console <host>` (under Radical's per-console lock).

## Shaders

Built-in Vita Cg programs in Radical (`runtime/render/builtin_cg.cpp`) cover Unity's standard shaders MRB draws:
- `Sprites/Default`, `UI/Default`
- `Sprites/Diffuse` (ForwardBase pass 0 with/without `PIXELSNAP_ON`; ForwardAdd pass 1 for `POINT`, `SPOT`, `DIRECTIONAL`, and cookie variants)
- `Legacy Shaders/Diffuse` (ForwardBase pass 0 `DIRECTIONAL` and ForwardAdd pass 1)
- `Particles/Additive (Soft)`, `Particles/Alpha Blended`, `Particles/Alpha Blended Premultiply`

MRB's own shaders live in `radical/cg/cg-programs.txt` (55 entries, 42 `.cg` files):
- `Sprites/Pixel-Tint - Diffuse` (pass 0 ForwardBase + pass 1 ForwardAdd with `_PixelTint` palette swap and lighting)
- `Sprites/Shadow`, `Sprites/Greyscale`, `Sprites/Stencil Mask Clear`, `Sprites/Stencil Mask`, `Sprites/Stencil Draw In Mask`
- `2DxFX/Standard/Color` (`Level 6-2`), `2DxFX/Standard/Sepia` (`Tutorial` billboards), `2DxFX/Standard/Negative` (`Level 2-2` / taser)
- `Custom/Distortion` pass 1 (rain GrabPass in `Level 6-1`, `Level 6-2`, `Survival 6`: mapped with `blend=Zero:One` because GXM has no mid-frame framebuffer grab, leaving the framebuffer unchanged with zero missing-shader warnings)
- `Hidden/BlitCopy`, `Hidden/Internal-Colored` (binding `glstate_matrix_mvp` as in MRB's Unity 5.3-origin shaders)
- Standard Assets / MRB camera image effects: `Hidden/SimpleClear`, `Hidden/SunShaftsComposite` (passes 0–4, including radial blur with vertex-computed blur vector, depth/no-depth skybox mask, screen and add composites), `Hidden/BlurEffectConeTap` (4-tap `Graphics.BlitMultiTap` hit/kill blur), `Hidden/FisheyeShader`, `Hidden/GlitchShader`, `Hidden/Color Correction Effect`
- Colorful camera image effects: `Brightness Contrast Gamma`, `Grayscale`, `RGB Split`, `Levels`, `LensDistortionBlur` (4-tap radial lens distortion blur), `Wiggle` (passes 0–1), `Lookup Filter 2D` (passes 0–7, used on Vita since `supports3DTextures = false`), plus passthroughs for `Lookup Filter 3D` (passes 0–3), `Glitch` (passes 0–4), and `Analog TV` (passes 0–3)

All Vita Cg variants (`335` precompiled GXP entries in the [Section 14 build](vita-perf.md), up from `190` in the original sweep) precompile cleanly into `app0:shader-cache.bin` (`0` compile failures) for local dev builds (`--precompile-shaders` is the default when packaging) so `libshacccg.suprx` is not loaded at run time (`0` runtime shader misses, `0` `drawn with no Cg program` warnings across the entire game). Run the package stage with `--first-launch-shaders` to test the browser policy locally. A `vpk`-only build reuses the existing package. Browser VPK Builder packages ship `app0:cg-jobs.bin` instead so end users' Vitas compile shaders once on first launch via `libshacccg.suprx` with a resumable progress bar.

## LiveArea

PS Vita LiveArea artwork (`icon0.png` 128×128, `bg0.png` 840×500, `startup.png` 280×158, `pic0.png` 960×544, and `template.xml`) is generated at build time from SHA-256-pinned Steam store images (`radical/livearea.json`, Steam app `361300`) by `tools/mrb_livearea.py` and validated with Radical's `tools/web-builder/livearea.py`. On `--arch armv7` VPK builds, `radical/build.py` automatically generates `work/livearea/` and passes `--vita-livearea` (use `--no-livearea` to opt out, `--export-livearea [DIR]` to generate standalone, or `tools/mrb_livearea.py --pack-vpk <vpk>` to inject into an existing VPK).

## Trophies

Native PS Vita trophy support (`MRBR00001_00`, 1 Platinum + 33 trophies from Steam app `361300`) is wired through `tools/mrb_trophies.py`, `trophies.lock`, `radical/compat/MrbTrophies.cs`, and `radical/passes/Platform.cs`. On `--arch armv7` VPK builds, `radical/build.py` automatically builds `work/trophies/TROPHY.TRP` and passes `--vita-trophy MRBR00001_00=<trp>` (use `--no-trophies` to opt out, or `--export-trophies` to export `trophies.json` + `trophy_icons.zip`). Retail PS Vita consoles require the NoTrpDrm taiHEN plugin; see [docs/trophies.md](trophies.md).

## Browser VPK builder

A zero-encryption static Chromium web builder (`web/` + `scripts/vita/stage_web.py`) lets players build a self-contained `MotherRussiaBleeds.vpk` directly in their browser from their Steam (`build 1390163`) or GOG (`2.4.0.6`, 64-bit) copy — converting Unity 5.3 data via U2's pure-Python converter, packing textures with `tools/textures/texture_build.py`, compiling `eboot.bin` client-side in WebAssembly, and generating `cg-jobs.bin` for first-launch shader compilation on the PS Vita. See [docs/web-builder.md](web-builder.md).

## Input

Radical's Vita input backend exposes the built-in pad as joystick 1 named `"PS Vita"` with Unity's standard button/axis indices. Because MRB runs as `WindowsPlayer`, Rewired uses its `fallback_Windows` hardware definitions, which do not include `"PS Vita"`.

`radical/passes/Platform.cs` redirects `UnityEngine.Input.GetJoystickNames()` calls inside `Rewired_Core` to `MrbRadical.MrbVitaInput.GetJoystickNames()` (`radical/compat/MrbVitaInput.cs`), which maps `"PS Vita"` to `"Controller (Xbox One For Windows)"` so every physical Vita control routes through Rewired's Xbox One Gamepad template (and stays testable on PC with input scripts).

### Button prompts

In Vita UI mode, `Iconbank.GetIcon` supplies the same sprites to the tutorial signs, floating hints, dialogue and loading tips. The port draws L and R for the shoulders, green left and red right front touch for Life and Berserk, and a dotted rear panel for Taunt. When back touch is off, Taunt shows SELECT. Face buttons, the D-pad and START still use the game's sprites.

`MrbVitaIcons` uses the Sony sprite sizes (84×56 for shoulders, 84×92 for triggers, 84×88 for stick click), centered at 100 pixels per unit. Keep these dimensions when editing the art. `InputSprite` assigns world sprites directly, UI images call `SetNativeSize()`, and `PlayerHint` sizes the bubble from the sprite bounds.

For a headless PC check, set `MRB_VITA_UI=1` and `RADICAL_FIXED_DISPLAY=960x544` and run

```
python -I radical/run.py --play "-mrb-story 'Level 1-1' -mrb-skip -mrb-seed 1986" --input radical/input/vita-hints.txt --frames 960 --shots-at 890,900
python -I radical/run.py --play "-mrb-story 'Level 2-1' -mrb-no-press -mrb-seed 13" --input radical/input/vita-hints.txt --frames 200 --shots-at 190
```

The first run shows the syringe and left touch above Sergei. The second shows Taunt. Repeat it with `MRB_VITA_BACK_TOUCH_DEADZONE=OFF` for SELECT, or change the seed to 2 for L, 20 for R with Triangle, or 50 for right touch with Circle. Use `MRB_VITA_UI=0` to compare the original PC prompts.

## Verified Vita3K results

Build (`radical` `8b7e6eac`, U2 player): `work/radical/recovered-build/armv7-dn2cpp/vpk/radical_vita_game.vpk` (`11.3 MiB`, `eboot.bin` `11.4 MiB`, `.text` `10.4 MiB`, `.rodata` `13.9 MiB`, `.data+.bss` `1.1 MiB`, `190` precompiled GXP blobs in `0.15 MiB` `shader-cache.bin`).

### Full-game Vita3K sweep (all 49 scenes)

Run across four consecutive Vita3K batches (`RADICAL_FIXED_DT=60`, `--clear-saves`):
- **`story-1`** (`Tutorial` through `Level 3-4` -> `Level 4-1`, `-mrb-play -mrb-bot -mrb-god -mrb-skip -mrb-level-time 6 -mrb-seed 1986`): `RESULT exit 0`, `8,215` frames, `0` exceptions, `0` errors, `0` OOMs, `0` `drawn with no Cg program` warnings, `151` precompiled GXPs loaded (`0` misses, `libshacccg.suprx` not loaded), `992` pack textures (`0` failed), peak CDRAM `96.2 MiB`, peak LPDDR `12.0 MiB` (`0.0 MiB` texture spill).
- **`story-2`** (`Level 4-1` through `Level 6-3` -> `Level 7-1`): `RESULT exit 0`, `7,315` frames, `0` exceptions, `0` errors, `0` OOMs, `0` `drawn with no Cg program` warnings, `140` precompiled GXPs loaded (`0` misses, `libshacccg.suprx` not loaded), `936` pack textures (`0` failed), peak CDRAM `88.1 MiB`, peak LPDDR `10.0 MiB` (`0.0 MiB` texture spill).
- **`story-3`** (`Level 7-1` through `Level 8-5` -> `Menu`): `RESULT exit 0`, `4,471` frames, `0` exceptions, `0` errors, `0` OOMs, `0` `drawn with no Cg program` warnings, `154` precompiled GXPs loaded (`0` misses, `libshacccg.suprx` not loaded), `726` pack textures (`0` failed), peak CDRAM `88.5 MiB`, peak LPDDR `10.0 MiB` (`0.0 MiB` texture spill).
- **`survival-extras`** (`-mrb-diag -mrb-no-shots` across `Menu@120;Level 8-6@180;EndScore@120;Credits@120;Survival 0@180..Survival 9@180`): `RESULT exit 0`, `2,392` frames, `0` exceptions, `0` errors, `0` OOMs, `0` `drawn with no Cg program` warnings, `132` precompiled GXPs loaded (`0` misses, `libshacccg.suprx` not loaded), `819` pack textures (`0` failed), peak CDRAM `76.6 MiB`, peak LPDDR `10.0 MiB` (`0.0 MiB` texture spill).
- **`Loading`** runs on every scene transition across `story-1..3` (`0` exceptions, `0` errors).

Per-scene memory peaks across all 48 playable/UI scenes (`C heap` of `128 MiB`, `GC heap` steady at `15.5 MiB`, `LPDDR texture spill` `0.0 MiB`, `0` exceptions/errors on every row):

| Scene | Batch | Frames | End | C heap used / taken (MiB) | GC (MiB) | CDRAM peak (MiB) | LPDDR (MiB) | Min kernel free (MiB) |
|---|---|---:|---|---:|---:|---:|---:|---:|
| Menu | story-1 | 123 | boot | 26.5 / 27.7 | 15.5 | 72.5 | 10.0 | 219.5 |
| Tutorial | story-1 | 453 | forced | 23.6 / 31.4 | 15.5 | 72.8 | 10.0 | 219.5 |
| Level 0-1 | story-1 | 2461 | forced | 25.5 / 31.3 | 15.5 | 76.0 | 12.0 | 215.5 |
| Level 1-Intro | story-1 | 227 | natural | 25.5 / 31.3 | 15.5 | 76.0 | 12.0 | 215.5 |
| Level 1-1 | story-1 | 453 | forced | 25.7 / 32.3 | 15.5 | 77.9 | 10.0 | 215.5 |
| Level 1-2 | story-1 | 453 | forced | 31.9 / 40.3 | 15.5 | 83.1 | 10.0 | 215.5 |
| Level 1-3 | story-1 | 606 | forced | 35.4 / 40.3 | 15.5 | 82.6 | 10.0 | 215.5 |
| Level 2-1 | story-1 | 453 | forced | 32.4 / 41.7 | 15.5 | 81.8 | 10.0 | 215.5 |
| Level 2-2 | story-1 | 453 | forced | 33.3 / 41.7 | 15.5 | 84.2 | 10.0 | 215.5 |
| Level 2-3 | story-1 | 606 | forced | 42.1 / 54.1 | 15.5 | 92.7 | 10.0 | 215.5 |
| Level 3-1 | story-1 | 453 | forced | 39.2 / 46.1 | 15.5 | 89.0 | 10.0 | 215.5 |
| Level 3-2 | story-1 | 453 | forced | 37.6 / 51.5 | 15.5 | 91.8 | 10.0 | 215.5 |
| Level 3-3 | story-1 | 453 | forced | 37.3 / 51.5 | 15.5 | 90.2 | 10.0 | 215.5 |
| Level 3-4 | story-1 | 567 | forced | 47.2 / 63.9 | 15.5 | 91.2 | 10.0 | 215.5 |
| Level 4-1 | story-2 | 453 | forced | 24.7 / 31.5 | 15.5 | 73.5 | 10.0 | 219.5 |
| Level 4-2 | story-2 | 1548 | forced | 27.3 / 31.4 | 15.5 | 72.5 | 10.0 | 219.5 |
| Level 4-3 | story-2 | 453 | forced | 32.0 / 40.1 | 15.5 | 73.6 | 10.0 | 219.5 |
| Level 4-4 | story-2 | 579 | forced | 36.2 / 48.1 | 15.5 | 75.0 | 10.0 | 219.5 |
| Level 5-1 | story-2 | 718 | forced | 33.6 / 46.0 | 15.5 | 73.1 | 10.0 | 219.5 |
| Level 5-2 | story-2 | 453 | forced | 32.6 / 43.1 | 15.5 | 74.5 | 10.0 | 219.5 |
| Level 5-3 | story-2 | 453 | forced | 37.4 / 43.1 | 15.5 | 86.2 | 10.0 | 219.5 |
| Level 5-4 | story-2 | 453 | forced | 37.2 / 42.7 | 15.5 | 74.2 | 10.0 | 219.5 |
| Level 5-5 | story-2 | 587 | forced | 43.3 / 50.6 | 15.5 | 77.4 | 10.0 | 219.5 |
| Level 6-1 | story-2 | 453 | forced | 43.3 / 49.6 | 15.5 | 75.4 | 10.0 | 219.5 |
| Level 6-2 | story-2 | 453 | forced | 41.0 / 51.7 | 15.5 | 75.1 | 10.0 | 219.5 |
| Level 6-3 | story-2 | 588 | forced | 40.9 / 51.7 | 15.5 | 78.4 | 10.0 | 219.5 |
| Level 7-1 | story-3 | 453 | forced | 24.5 / 31.6 | 15.5 | 72.7 | 10.0 | 219.5 |
| Level 7-2 | story-3 | 453 | forced | 24.5 / 31.5 | 15.5 | 72.3 | 10.0 | 219.5 |
| Level 7-3 | story-3 | 576 | forced | 34.5 / 44.9 | 15.5 | 77.5 | 10.0 | 219.5 |
| Level 7-4 | story-3 | 453 | forced | 34.3 / 44.9 | 15.5 | 85.0 | 10.0 | 219.5 |
| Level 8-1 | story-3 | 453 | forced | 31.2 / 37.7 | 15.5 | 77.2 | 10.0 | 219.5 |
| Level 8-2 | story-3 | 453 | forced | 32.2 / 38.4 | 15.5 | 79.5 | 10.0 | 219.5 |
| Level 8-3 | story-3 | 453 | forced | 34.6 / 38.4 | 15.5 | 78.1 | 10.0 | 219.5 |
| Level 8-4 | story-3 | 453 | forced | 42.2 / 46.8 | 15.5 | 81.6 | 10.0 | 219.5 |
| Level 8-5 | story-3 | 600 | forced | 49.0 / 52.0 | 15.5 | 85.3 | 10.0 | 215.5 |
| Level 8-6 | survival-extras | 183 | diag | 21.9 / 30.1 | 15.5 | 71.8 | 10.0 | 219.5 |
| EndScore | survival-extras | 123 | diag | 21.9 / 30.1 | 15.5 | 70.0 | 10.0 | 219.5 |
| Credits | survival-extras | 123 | diag | 20.8 / 29.9 | 15.5 | 72.0 | 10.0 | 219.5 |
| Survival 0 | survival-extras | 183 | diag | 25.1 / 29.3 | 15.5 | 72.0 | 10.0 | 219.5 |
| Survival 1 | survival-extras | 183 | diag | 25.1 / 29.3 | 15.5 | 73.8 | 10.0 | 219.5 |
| Survival 2 | survival-extras | 183 | diag | 27.8 / 38.4 | 15.5 | 74.2 | 10.0 | 219.5 |
| Survival 3 | survival-extras | 183 | diag | 27.8 / 38.4 | 15.5 | 75.4 | 10.0 | 219.5 |
| Survival 4 | survival-extras | 183 | diag | 33.5 / 42.0 | 15.5 | 76.6 | 10.0 | 219.5 |
| Survival 5 | survival-extras | 183 | diag | 33.5 / 42.0 | 15.5 | 72.0 | 10.0 | 219.5 |
| Survival 6 | survival-extras | 183 | diag | 39.3 / 55.9 | 15.5 | 73.0 | 10.0 | 219.5 |
| Survival 7 | survival-extras | 183 | diag | 38.8 / 55.9 | 15.5 | 73.0 | 10.0 | 219.5 |
| Survival 8 | survival-extras | 183 | diag | 38.2 / 55.9 | 15.5 | 73.0 | 10.0 | 219.5 |
| Survival 9 | survival-extras | 192 | diag | 34.1 / 42.0 | 15.5 | 73.0 | 10.0 | 219.5 |

### Visual & combat shader checks (PC vs Vita3K)

Three dedicated Vita3K screenshot runs (`RADICAL_FIXED_DT=60`, `RADICAL_RENDER_SHOT`, `0` shader misses, `0` `drawn with no Cg program` warnings) verified visual parity against PC Radical U2:
- **Multi-scene sweep** (`Menu`, `Tutorial`, `Level 6-2`, `Level 5-2`, `Level 4-3`, `Level 8-5`, `Survival 4`, `Survival 6`; `160` precompiled GXPs): mean absolute per-channel difference `3.76–9.63 / 255` (including `1280x720 -> 960x544` scaling, DXT compression, and Vita D-pad prompts on the `Tutorial` sepia billboard).
- **Delirium / Berserk effects** (`Level 2-2`, 18 s game time, shots at frames `500, 650, 800, 950`; `139` precompiled GXPs, peak CDRAM `81.6 MiB`, `0.0 MiB` spill): exercises `Hidden/SunShaftsComposite` (passes 0–4), `Hidden/SimpleClear`, `Hidden/GlitchShader`, `Hidden/Colorful/LensDistortionBlur`, `Hidden/Colorful/RGB Split`, `Hidden/Color Correction Effect`, and `Hidden/Colorful/Wiggle`; frame `800` matches PC within `7.56 / 255`.
- **Active Survival combat** (`Survival 0`, 20 s game time, shots at frames `600, 1000`; `114` precompiled GXPs, `0` exceptions, `max_x=32.9` matching PC exactly at frame `1465`): exercises `Hidden/BlurEffectConeTap` hit/kill blur and active combat particle/sprite shaders; frame `1000` matches PC within `9.81 / 255`.

### Vita save persistence across restart

Verified across two consecutive Vita3K runs on the same instance (`ux0:data/radical/Mother Russia Bleeds/Savegame.nekro`):
1. **Write run (`--clear-saves`, `Level 1-3` -> `Level 2-1`):** cleared prior saves, booted with default `103`-byte save (`unlocked_levels=[0 1]`), completed `Level 1-3` -> `Level 2-1` (`RESULT exit 0`, `0` exceptions), and wrote a `147`-byte `MRBR` format-1 save unlocking Chapter 2 (`unlocked_levels=[0, 1, 2]`, `unlocked_arena=[0, 1]`, SHA-256 `7eaeb60c...`).
2. **Restart read run (no `--clear-saves`, `120` frames, `-mrb-play -mrb-no-press`):** booted cleanly (`RESULT exit 0`, `0` exceptions, `0` errors), loaded the exact same `147`-byte save (`SHA-256 7eaeb60c...`), and logged `MRB_PLAY save in_persistent_data_path=True exists=True size=147 unlocked_levels=[0 1 2]`.

### Phase 2 caveats

- **`Custom/Distortion` (rain GrabPass):** GXM does not support mid-frame framebuffer grabs (`Device::grabs() == false`), so pass 1 is mapped to a `blend=Zero:One` no-op; lit rain sprites and reflections still render cleanly in `Level 6-1`, `Level 6-2`, and `Survival 6`.
- **`Hidden/Colorful/Glitch` and `Hidden/Colorful/Analog TV`:** kept as passthrough blits (`blit.frag.cg`) since MRB's main delirium/berserk tearing runs through `Hidden/GlitchShader`, `LensDistortionBlur`, `RGB Split`, `Wiggle`, and `SunShaftsComposite`.
- **`SunshaftEffect.DrawBorder`:** calls `GL.LoadOrtho` / `GL.TexCoord3` / `GL.Vertex3` (stubbed in Radical) to paint a 1 px black border around the sun-shaft buffer; harmless in gameplay.
- **Standalone `Level 2-2` start:** launching directly into `Level 2-2` triggers the same `Enemy.Update` NRE at frame 225 seen on PC (chained `story-1` runs `Level 2-2` with `0` exceptions).

PS Vita pad test (`900` frames, `RADICAL_FIXED_DT=60`, input script connecting `joystick1 "PS Vita"` and pressing Start `button 7`, `-mrb-play -mrb-no-press -mrb-input-log`):
- **Exit:** `RESULT exit 0`, `0` exceptions, `0` errors.
- **Rewired detection:** `MRB_PLAY input controllers p1: Keyboard:Keyboard Joystick:Xbox One Controller joysticks=1`.
- **Menu navigation:** Start presses advanced cleanly from `PRESS START` -> `Modes` -> `LevelSelection` -> `PlayerSelection` (`SELECT YOUR FIGHTER`).

## Verified real-console results

Real PS Vita hardware (`MRBR00001`, `--screen off`, `1200` frames, `RADICAL_FIXED_DT=60`, `RADICAL_RENDER_SHOT=580,1180`, `-mrb-diag -mrb-out ux0:data/radical-game/MRBR00001/mrb-diag -mrb-route "Menu@600;Level 1-1@650"`):
- **Staging:** `147` slim data files (`748.8 MiB`) + `6000.3.23f1` schema (`0.5 MiB`), hashed on console with `0` differences.
- **Exit:** `RESULT exit 0`, `1200` frames completed; `0` exceptions, `0` errors, `0` shader/render warnings.
- **Frame pacing (frames 10–1199):** `frame_ms` p50 **`16.68 ms`**, p99 **`16.92 ms`** (60 fps across Menu and lit Level 1-1; only the Level 1-1 scene load spikes).
- **Shaders:** `90` precompiled GXP loaded from `app0:shader-cache.bin`, `0` runtime compilations (`libshacccg.suprx` not loaded).
- **Texture substitution:** `438` textures served from pack (`16.0 MiB` read, `58.4 MiB` texels), `0` failed.
- **Audio:** `3` Vorbis clips played (`1,910` grains, `0` underruns, `0.0 ms` silence), `0.87 MiB` RAM.
- **Memory (at end of Level 1-1):**
  - C heap: `24.9 MiB` used / `33.4 MiB` taken (of `128 MiB`)
  - GC heap: `15.6 MiB` (`12.6 MiB` used)
  - GXM CDRAM: `56.8 MiB` peak (`26.0 MiB` free CDRAM)
  - GXM LPDDR: `10.0 MiB` (`0.0 MiB` texture spill), `177.0 MiB` free kernel user RAM
- **Screenshots:** `shot-580-backbuffer.png` (`PRESS START` title) and `shot-1180-backbuffer.png` (lit Level 1-1 prison cell with Sergei and dialogue) match Vita3K cleanly.
