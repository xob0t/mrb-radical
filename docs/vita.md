# Mother Russia Bleeds on the PS Vita (Radical)

Mother Russia Bleeds (`MRBR00001`, dn2cpp ARMv7, from U2's Unity 6000.3.23f1 player) builds, stages, boots, and renders `Menu` and lit `Level 1-1` on Vita3K with precompiled Cg shaders (`app0:shader-cache.bin`), whole-texture substitution, and native Vita pad mapping through Rewired.

## Repeat it

Point `MRB_PLAYER` at U2's Unity 6000.3.23f1 player (or leave it unset to use `work/build/player`) and `RADICAL_ROOT` at a Radical checkout:

```
# 1. Build the texture substitution pack into work/textures/pack
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I tools/textures/build_pack.py

# 2. Stage slim data and the 6000.3.23f1 schema to the Vita host (Vita3K)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I scripts/vita/stage_data.py \
    --schemas <radical>/work/typetrees

# 3. Build the ARMv7 VPK (the wrapper defaults --vita-heap-mb 128 for armv7)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection --precompile-shaders

# 4. Run Menu + Level 1-1 on Vita3K (holding the staged Data and typetrees versions)
RADICAL_ROOT=<radical> python -I scripts/vita/run.py --frames 1200 --seconds 420 \
    --env RADICAL_FIXED_DT=60 --env RADICAL_RENDER_SHOT=580,1180 --clear-saves \
    --arg=-mrb-diag --arg=-mrb-route --arg="Menu@600;Level 1-1@650"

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
- `title_id`: `MRBR00001` (`title`: `"Mother Russia Bleeds"`, `short_title`: `"MRB"`)
- `data`: `ux0:radical-data/mrb/Data`
- `platform`: `WindowsPlayer` (matches U2's player data and Rewired's Windows fallback hardware definitions)
- `cg_programs`: `cg/cg-programs.txt`
- `gc_time_slice_ms`: `3`
- `env`: `RADICAL_AUDIO_PRELOAD=0`, `RADICAL_AUDIO_KEEP_COMPRESSED=1` (defers clip decoding to first play and keeps decoded clips compressed in memory so MRB's audio bank fits comfortably in the 128 MiB C heap)

## Textures

`tools/textures/build_pack.py` and `tools/textures/rules.py` (adapted from `rubinite-radical`, MIT) build a Radical texture substitution pack (`docs/texture-subst.md` in Radical) so MRB's uncompressed pixel-art sheets (~501 MiB in `Menu` alone) fit in Vita CDRAM:

- **Point-filtered sprites:** capped at `2048` px on the longer side (`4096` only for very wide/tall sheets `>= 3200` px without emitting `4096x4096`), compressed to DXT1 / DXT1A (1-bit binary alpha) / DXT5 by measured alpha; tiny pixel-art sprites `<= 64x64` px and sub-block textures (`< 4` px on either side) stay RGBA8.
- **Bilinear textures:** capped at `1024` px, DXT1/DXT1A/DXT5 (smooth gradients/fades downscaled by `smooth_factor`).
- **U2 pack result:** `4,023` textures (`2,723.7 MiB` source texels) -> `798.8 MiB` packed texels (`DXT5` `409.6 MiB` / 1,167; `DXT1A` `259.0 MiB` / 1,998; `DXT1` `128.3 MiB` / 630; `RGBA8` `1.8 MiB` / 227; `A8` 1), stored in `textures.bin` at `192.1 MiB` (LZ4).
- **Slim staging (`scripts/vita/stage_data.py`):** drops `Managed/`, `Plugins/`, and 48 `.resS` stream files whose textures are all served from the pack, shrinking staged data from `3,279.6 MiB` to `748.8 MiB` and writing `radical-textures.required` to bind the data to the pack's SHA-256. Supports both Vita3K host staging and `--console <host>` (under Radical's per-console lock).

## Shaders

Built-in Vita Cg programs in Radical (`runtime/render/builtin_cg.cpp`) cover Unity's standard shaders MRB draws:
- `Sprites/Default`, `UI/Default`
- `Sprites/Diffuse` (ForwardBase pass 0 with/without `PIXELSNAP_ON`; ForwardAdd pass 1 for `POINT`, `SPOT`, `DIRECTIONAL`, and cookie variants)
- `Legacy Shaders/Diffuse` (ForwardBase pass 0 `DIRECTIONAL` and ForwardAdd pass 1)
- `Particles/Additive (Soft)`

MRB's own shaders live in `radical/cg/cg-programs.txt` (23 entries, 18 fresh `.cg` files):
- `Sprites/Pixel-Tint - Diffuse` (pass 0 ForwardBase + pass 1 ForwardAdd with `_PixelTint` palette swap and lighting)
- `Sprites/Shadow`, `Sprites/Greyscale`, `Sprites/Stencil Mask Clear`
- `Hidden/BlitCopy`, `Hidden/Internal-Colored` (binding `glstate_matrix_mvp` as in MRB's Unity 5.3-origin shaders)
- Colorful camera image effects (`Brightness Contrast Gamma`, `Grayscale`, `RGB Split`, `Levels`, `LensDistortionBlur`, `Wiggle`, plus passthroughs for `Glitch` and `Analog TV`)

All `159` Vita Cg variants precompile cleanly into `app0:shader-cache.bin` (`0.13 MiB`, `0` compile failures) so `libshacccg.suprx` is not loaded at run time (`0` runtime shader misses).

## Input

Radical's Vita input backend exposes the built-in pad as joystick 1 named `"PS Vita"` with Unity's standard button/axis indices. Because MRB runs as `WindowsPlayer`, Rewired uses its `fallback_Windows` hardware definitions, which do not include `"PS Vita"`.

`radical/passes/Platform.cs` redirects `UnityEngine.Input.GetJoystickNames()` calls inside `Rewired_Core` to `MrbRadical.MrbVitaInput.GetJoystickNames()` (`radical/compat/MrbVitaInput.cs`), which maps `"PS Vita"` to `"Controller (Xbox One For Windows)"` so every physical Vita control routes through Rewired's Xbox One Gamepad template (and stays testable on PC with input scripts).

## Verified Vita3K results

Build: `work/radical/recovered-build/armv7-dn2cpp/vpk/radical_vita_game.vpk` (`11.3 MiB`, `eboot.bin` `11.4 MiB`, `.text` `10.3 MiB`, `.rodata` `13.8 MiB`, `.data+.bss` `1.1 MiB`, 159 precompiled GXP blobs).

`Menu` + `Level 1-1` (`1200` frames, `RADICAL_FIXED_DT=60`, `RADICAL_RENDER_SHOT=580,1180`, `-mrb-diag -mrb-route "Menu@600;Level 1-1@650"`):
- **Exit:** `RESULT exit 0`, `1200` frames completed; `0` exceptions, `0` errors, `0` shader/render warnings.
- **Shaders:** `90` precompiled GXP loaded from `app0:shader-cache.bin`, `0` runtime compilations (`libshacccg.suprx` not loaded).
- **Texture substitution:** `502` textures served from pack (`19.1 MiB` read, `74.3 MiB` texels), `0` failed.
- **Memory (at end of Level 1-1):**
  - C heap: `24.9 MiB` used / `33.6 MiB` taken (of `128 MiB`)
  - GC heap: `15.5 MiB` (`12.6 MiB` used)
  - GXM CDRAM: `72.7 MiB` peak (`26.0 MiB` free CDRAM)
  - GXM LPDDR: `10.0 MiB` (`0.0 MiB` texture spill), `219.5 MiB` free kernel user RAM
  - Audio: `0.87 MiB`
- **Screenshots:** `shot-580-backbuffer.png` renders the `MOTHER RUSSIA BLEEDS — PRESS START` title screen; `shot-1180-backbuffer.png` renders lit `Level 1-1` (prison cell, overhead fluorescent lighting, pixel-tinted Sergei and inmates, dialogue box).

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
