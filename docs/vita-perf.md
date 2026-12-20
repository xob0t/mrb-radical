# Mother Russia Bleeds — PS Vita 60 fps Performance Baseline & Optimization Plan

Phase 3 baseline of Mother Russia Bleeds (`MRBR00001`, U2 Unity 6000.3.23f1 player `d004612a4235`) measured on **real PS Vita hardware** across 14 representative and worst-case active-combat scenes, establishing exact CPU vs GPU splits, per-subsystem `RADICAL_PROFILE=1` breakdowns, memory and load-time budgets, and a ranked 60 fps optimization backlog.

Build & bring-up instructions: [vita.md](vita.md). Full PC gameplay & boss routes: [playable.md](playable.md).

---

## 1. Executive Summary

- **6 of 14 scenes already run at ~60 fps p50 out of the box** (`Menu` 60.0, `Level 1-1` 60.0, `Level 4-3` 60.0, `Level 5-3` 60.0, `Level 8-1` 59.9, `Level 6-1` 59.8) — including two scenes that severely bottlenecked the old Unity 5.3 Vita port:
  - **`Level 4-3` (uGUI + trains):** `10.4 fps` in old Unity Build 8 vs **`60.0 fps`** in Radical out of the box. Radical's Canvas pipeline takes only **`2.75 ms/f`** (`prepare_canvases` 1.39 + `scene_canvases` 1.36) vs `25 ms/f` in Unity 5.3.
  - **`Level 5-3` (Delirium FX: Wiggle + Grayscale + BCG):** **`60.0 fps`** p50 out of the box (total GPU < 11 ms even with 4,147 GXM scenes over 1,200 frames).
- **7 of the 8 sub-60 fps scenes are overwhelmingly SGX543 GPU-bound by `Sprites/Diffuse#1` ForwardAdd lighting** (`85.7%–98.2%` of total fragment cost):
  - Purely GPU-bound (CPU already `< 16.7 ms` at 444 MHz): **`Level 5-2`** (`6.7 fps`, `gpu_wait` 135.2 ms vs CPU 14.3 ms) and **`Survival 6`** (`20.0 fps`, `gpu_wait` 35.5 ms vs CPU 12.0 ms).
  - Dual-bound (GPU primary, CPU `17–25 ms` secondary): **`Level 7-3`** (`7.5 fps`), **`Level 8-5`** (`15.0 fps`), **`Level 3-2`** (`15.0 fps`), **`Level 2-2`** (`20.0 fps`), and **`Level 5-5`** (`20.0 fps`, spotlight + 33-character arena).
  - Without ForwardAdd passes, the base lit scene (`Sprites/Diffuse#0` + UI + post-processing) costs only **`1.9–4.7 ms`** of estimated SGX543 time across all 14 scenes.
- **Only 1 scene is purely CPU-bound:** **`Level 8-3`** (`50.1 fps`, `frame_ms` 19.95, `gpu_wait_ms` **0.03 ms**, CPU 19.68 ms) — where **`3.98 ms/f`** is a single linear `all_objects()` scan in `GameObject.FindGameObjectsWithTag` (`runtime/player/player.cpp:1570`). Indexing tags alone puts `Level 8-3` at **60 fps**.
- **Two lossless post-FX / GXM wins apply to every gameplay level:** `RADICAL_GPU_PROFILE=gpu` shows neutral `Colorful.BrightnessContrastGamma` (`Hidden/BlitCopy#0` passthrough) costs **`2.20–2.26 ms/f`** hardware SGX543 time + `3.98 MiB` CDRAM on every level, and GXM's `keep_on_stencil_use` (`ds=-S`) wastes **`+0.68 ms/scene`** (`~1.36 ms/f`) storing `4.0 MiB/frame` of D24S8 to CDRAM despite `0` scenes ever loading it across splits.
- **1% lows on every 60 fps gameplay level (`10.6–21.9 fps`) are caused by `RADICAL_AUDIO_PRELOAD=0` synchronous main-thread clip reads** (12–41 hitches of `10–126.6 ms` per level) plus rare mid-play lazy texture uploads (`406.9 ms` in `Level 5-3` f338, `265.9 ms` in `Level 6-1` f427) — NOT by GC (`0–1` incremental collections in steady combat, `0.22–2.06 KiB/f` alloc).
- **Memory headroom is healthy across every scene:** `57.2–67.0 MiB` peak CDRAM (`26.0 MiB` free), **`0.0 MiB` LPDDR texture spill**, `26.3–39.6 MiB` peak C heap used (dynamic heap, `128 MiB` soft speculative budget), `15.6 MiB` GC heap, and **`175–176 MiB` free kernel user RAM**.
- **Scene load times (`8.0–11.5 s`) are dominated by prewarming unused textures:** `77%–88%` of prewarmed textures (`35.2–43.3 MiB` CDRAM per level) are never drawn, while `texture-subst` spends `5.9–8.1 s` doing small random seeks (`~2.1–2.7 MiB/s`) + `1.0–1.27 s` in per-texture SHA-256 + `0.57–0.66 s` LZ4 decoding.

---

## 2. Build & Measurement Methodology

| Parameter | Value |
|---|---|
| Radical engine commit | `8b7e6eac` (`main`, includes `#589` Vorbis decode-once, `#597` SystemInfo caps, `#598` built-in lit Cg + `run.txt` `arg` + audio mem flags, `#599` EOF before Present, `#601` multicam particle cache, `#602` dn2cpp dead box elision) |
| MRB port commit | `60033d4` (`main`, includes `#20` Vita VPK/Cg/texture pack/stager and `#21` boss routes + `Animators.cs`) |
| Game data | U2 Unity 6000.3.23f1 player (`d004612a4235`), slim staged data `748.8 MiB` (`ux0:radical-data/mrb/Data`), texture substitution pack SHA-256 `8415b994...` (`4,023` textures, `192.1 MiB` LZ4 -> `798.8 MiB` texels) |
| ARMv7 VPK (`MRBR00001`) | `11.31 MiB` (`eboot.bin` `11.44 MiB`: `.text` `10.37 MiB`, `.rodata` `13.85 MiB`, `.data+.bss` `1.14 MiB`), `159` precompiled GXP blobs in `app0:shader-cache.bin` (`0.13 MiB`, `0` compile failures, `0` runtime shader misses, `libshacccg.suprx` not loaded) |
| Clocks & display | Default Vita host max clocks (CPU 444 MHz, GPU 222 MHz, crossbar 166 MHz, bus 222 MHz), `960x544` fixed display, `vSyncCount=1`, `--screen off` agent default (identical timing to screen-on), sandboxed saves (`--clear-saves`) |
| Workload | Active gameplay via `-mrb-play -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986 -mrb-story "<Scene>" -mrb-play-out ux0:data/radical-game/MRBR00001/mrb-play` so enemies spawn, move, and fight (not an idle camera) |
| Stepping | Primary baseline & profiling use `RADICAL_FIXED_DT=60` (deterministic frame-matched combat across runs and PC comparison); real-time catch-up (`no RADICAL_FIXED_DT`) is separately verified on dual-bound scenes in Section 3.4 |
| Steady windows | Exclude boot and initial scene load; `Level 5-5` is measured in its arena crowd + spotlight phase (frames `1600–2199` in baseline, `1800–2090` in profile/A/B); `Level 8-5` in active Nekro combat (`900–1399` / `1000–1240`). |

All 14 baseline runs exited cleanly with `RESULT exit 0`, `0` shader-cache misses, `0.0 MiB` LPDDR spill, and `0` exceptions in 13/14 scenes (standalone `Level 2-2` logs 1 benign `Enemy.Update` NRE on frame 225, matching PC). `Level 1-1`, `Survival 6`, and `Level 6-1` logged `drawn with no Cg program` only for unused optional FX shaders (`SunShaftsComposite`, `BlurEffectConeTap`, `FisheyeShader`, `Custom/Distortion`) on the `60033d4` VPK (subsequently covered in `#22`).

---

## 3. Real PS Vita Hardware Baseline (14 Scenes)

### 3.1 Main Frame-Time Table (vs. Old Unity 5.3.6p5 Vita Port)

Effective fps is `1000 / frame_ms_p50`; 1% low is `1000 / frame_ms_p99`. `Est CPU p50` is `median(max(0, work_ms - gpu_wait_ms))` from `frames.tsv`. Old Unity 5.3 Vita port reference numbers are published facts only (Build 8 = unoptimized 333/222 MHz; Final = after all 27 optimizations; `*` denotes Build 8 with fewer per-pixel lights or Final after scene-specific cuts).

| Scene | Category | Vita fps (p50) | 1% low | `frame_ms` p50 / p90 / p99 | `work_ms` p50 / p90 / p99 | `gpu_wait_ms` p50 / p90 / p99 | Est CPU p50 | Draws p50 | PC GPU est p50 | Unity B8 / Final |
|---|---|---:|---:|---|---|---|---:|---:|---:|---|
| Menu | Reference | **60.0** | 59.5 | 16.68 / 16.72 / 16.76 | 16.49 / 16.52 / 16.56 | 10.52 / 10.96 / 11.21 | 5.95 | 9 | 1.29 | 27.0 / 54.5 |
| Level 1-1 | Reference | **60.0** | 19.6 | 16.68 / 16.77 / 29.95 | 16.45 / 16.55 / 29.75 | 7.29 / 9.01 / 9.80 | 9.03 | 40 | 3.07 | 19.7 / 59.9 |
| Level 5-2 | Light-heavy | **6.7** | 5.4 | 150.15 / 166.85 / 183.53 | 149.93 / 166.64 / 183.32 | 135.20 / 154.68 / 170.64 | 14.25 | 175 | 138.36 | 20.8* / 59.9 |
| Level 2-2 | Light + crowd | **20.0** | 9.5 | 50.05 / 66.75 / 68.05 | 49.83 / 66.52 / 67.81 | 32.48 / 46.47 / 51.97 | 18.76 | 157 | 35.53 | - / 49.0 |
| Level 7-3 | Light + boss | **7.5** | 6.7 | 133.47 / 150.15 / 150.20 | 133.25 / 149.93 / 149.98 | 117.48 / 133.23 / 135.66 | 16.76 | 390 | 94.62 | - / ~44 |
| Level 8-1 | Light + rain | **59.9** | 18.5 | 16.69 / 33.36 / 45.84 | 16.48 / 33.15 / 45.61 | 3.96 / 14.32 / 23.00 | 12.58 | 87 | 11.06 | - / ~44 |
| Level 8-5 | Light + boss | **15.0** | 12.0 | 66.77 / 83.44 / 83.50 | 66.55 / 83.22 / 83.28 | 50.78 / 65.80 / 67.17 | 17.89 | 464 | 52.66 | - / 50* |
| Level 5-5 | Crowd + boss | **20.0** | 11.6 | 50.04 / 50.09 / 66.74 | 49.82 / 49.87 / 66.53 | 23.40 / 33.68 / 40.15 | 25.31 | 151 | 32.57 | - / 38.0 |
| Level 8-3 | Crowd | **50.1** | 13.4 | 19.95 / 23.99 / 53.18 | 19.71 / 23.75 / 52.96 | 0.03 / 6.09 / 9.23 | 19.68 | 62 | 3.00 | - / 40.0 |
| Survival 6 | Crowd + lights | **20.0** | 11.0 | 50.03 / 50.10 / 66.80 | 49.81 / 49.89 / 66.58 | 35.46 / 40.09 / 53.03 | 11.97 | 108 | 26.45 | - / 39.0 |
| Level 4-3 | uGUI + trains | **60.0** | 21.9 | 16.67 / 17.60 / 28.79 | 16.45 / 17.38 / 28.59 | 1.74 / 7.49 / 9.46 | 14.07 | 41 | 4.27 | 10.4 / ~60 |
| Level 3-2 | Snow + lights | **15.0** | 15.0 | 66.71 / 66.76 / 66.79 | 66.47 / 66.53 / 66.57 | 45.37 / 47.71 / 48.87 | 19.75 | 110 | 39.03 | 10.6 / ~60 |
| Level 5-3 | Delirium FX | **60.0** | 10.6 | 16.68 / 16.81 / 37.21 | 16.44 / 16.57 / 36.95 | 4.31 / 6.03 / 8.44 | 11.89 | 46 | 10.62 | - / 60* |
| Level 6-1 | Overdraw + assets | **59.8** | 12.3 | 16.72 / 33.39 / 41.25 | 16.50 / 33.18 / 41.05 | 8.92 / 25.49 / 26.69 | 8.87 | 41 | 13.45 | - / - |

*Notes:*
- `gpu_wait_ms` on 60 fps scenes includes VSync idle wait (`16.67 ms - CPU`), which is why `Menu` shows `10.52 ms` `gpu_wait_ms` when true GPU work is ~1–2 ms. On sub-60 fps scenes, `gpu_wait_ms` directly exposes how long the CPU blocks waiting for the SGX543 queue to drain.
- `Level 5-5` transitions through three distinct regimes during the run: corridor entry (frames `250–1399`, ~60 fps), early crowd before spotlights (`1400–1799`, pure CPU `21.9 ms`, `gpu_wait` `0.03 ms`), and full 33-character crowd + arena spotlights (`1800–2199`, dual-bound CPU `25.3 ms` + `gpu_wait` `23.4–40.2 ms`, `151` draws).
- `Level 8-1` and `Level 6-1` run at `~60 fps` median (`p50`), but `tools/spikes.py` shows `81` and `278` `gpu-wait` spikes (`> 25 ms`, frames dipping to `33.4 ms`) during outdoor light overlap (`8-1`) and smoke/rain/spotlight overdraw (`6-1`), plus `20–27` `io` audio hitches; P0 + P1 + P8 + P9 eliminate both.

### 3.2 CPU vs GPU Split: 222 MHz vs 166 MHz GPU-Clock A/B

Same VPK (`MRBR00001`), CPU pinned at 444 MHz, GPU toggled between `RADICAL_VITA_GPU_MHZ=222` and `166` (theoretical pure-GPU scaling: `222 / 166 = 1.337x`).

| Scene | Window | 222 MHz `frame_ms` p50 | 166 MHz `frame_ms` p50 | `frame_ms` ratio | 222 MHz `gpu_wait` p50 | 166 MHz `gpu_wait` p50 | `gpu_wait` delta | 222 MHz CPU est | 166 MHz CPU est | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Level 5-2 | 500–740 | 150.14 | 200.16 | **1.333x** | 133.51 | 181.23 | +47.72 ms | 14.62 | 14.50 | **Pure GPU-bound** (CPU < 16.7 ms) |
| Level 7-3 | 400–690 | 133.47 | 183.51 | **1.375x** | 115.75 | 162.51 | +46.76 ms | 17.56 | 17.71 | **GPU primary** (+0.9 ms CPU overhang) |
| Level 8-5 | 1000–1240 | 66.75 | 100.10 | **1.500x** | 49.41 | 81.36 | +31.95 ms | 17.71 | 17.76 | **GPU primary** (+1.0 ms CPU overhang) |
| Level 3-2 | 350–790 | 66.69 | 83.40 | **1.251x** | 42.78 | 62.08 | +19.30 ms | 20.32 | 20.30 | **Dual-bound** (GPU primary, snow CPU secondary) |
| Level 5-5 | 1800–2090 | 50.05 | 66.73 | **1.333x** | 24.13 | 40.47 | +16.34 ms | 25.62 | 25.88 | **Dual-bound** (GPU primary in spotlight arena, crowd CPU secondary) |
| Level 8-3 | 600–1040 | 21.12 | 21.42 | **1.014x** | 0.03 | 0.03 | +0.00 ms | 20.87 | 21.17 | **Pure CPU-bound** (control) |

*Note:* Ratios on GPU-bound scenes quantize to integer 16.67 ms VSync multiples around `222 / 166 = 1.337x` (`12/9 = 1.333x` on `5-2`, `11/8 = 1.375x` on `7-3`, `6/4 = 1.500x` on `8-5`, `5/4 = 1.250x` on `3-2`, `4/3 = 1.333x` on `5-5`), while CPU stays flat within `0.3 ms` on every scene. `Level 8-3` confirms zero GPU clock sensitivity (`1.014x`, `gpu_wait` `0.03 -> 0.03 ms`). Hardware clock readback confirmed `CPU 444 MHz; GPU 222 vs 166 MHz; crossbar 166 MHz; bus 222 MHz`.

### 3.3 Hardware SGX543 Per-Pass Timing (`RADICAL_GPU_PROFILE=gpu`) & Post-FX Cost

Measured across 50 hardware-synced frames per scene (`RADICAL_GPU_PROFILE=gpu`, `sceGxmFinish` after each scene) to isolate exact SGX543 render-pass times, true triangle counts, `BrightnessContrastGamma` / Delirium post-processing cost, and GXM CPU submit cost (`us/draw`):

| Scene | Window (50f) | Avg Hardware GPU (ms/f) | `Main Camera` (`RT 960x540`, `ds`) | `PostProcess` (`backbuffer 960x544`, BCG/Blit) | Extra FX Passes (`RT 960x540`, `ds=--`) | GXM CPU Submit | PC `est_ms` (bias) |
|---|---|---:|---|---|---|---|---|
| Menu | 60–109 | 4.44* (9.89 w/ VSync) | 2.92 ms (8 dr, 34 tris, `ds=--`) | 1.52 ms* (6.97 w/ VSync, `ds=--`) | — | 11.8 us/draw | 1.29 ms |
| Level 1-1 | 344–393 | **7.58** | 5.28 ms (40 dr, 834 tris, `ds=-S`) | **2.21 ms** p50 / 2.30 mean (`ds=-S`) | — | 14.0 us/draw | 3.09 ms (-4.49) |
| Level 5-2 | 540–589 | **147.01** | 144.81 ms (180 dr, 7,685 tris, `ds=-S`) | **2.20 ms** (`ds=-S`) | — | 11.6 us/draw | 121.82 ms (-25.20) |
| Level 7-3 | 440–489 | **132.90** | 130.69 ms (357 dr, 4,631 tris, `ds=-S`) | **2.21 ms** (`ds=-S`) | — | 11.4 us/draw | 91.56 ms (-41.34) |
| Level 8-5 | 1040–1089 | **73.60** | 71.38 ms (468 dr, 16,896 tris, `ds=-S`) | **2.22 ms** (`ds=-S`) | — | 10.9 us/draw | 48.01 ms (-25.59) |
| Level 3-2 | 600–649 | **63.68** | 61.47 ms (109 dr, **28,763 tris**, `ds=-S`) | **2.21 ms** (`ds=-S`) | — | 13.7 us/draw | 39.09 ms (-24.59) |
| Level 2-2 | 550–599 | **56.20** | 52.42 ms (158 dr, 6,003 tris, `ds=-S`) | **2.23 ms** (`ds=-S`) | 1.55 ms (1 dr, LensDistortion) | 15.2 us/draw | 36.06 ms (-20.14) |
| Level 5-5 | 1840–1889 | **50.63** | 48.41 ms (153 dr, 3,841 tris, `ds=-S`) | **2.22 ms** (`ds=-S`) | — | 12.3 us/draw | 32.40 ms (-18.22) |
| Level 5-3 | 390–439 | **17.03** | 6.79 ms (42 dr, 1,032 tris, `ds=-S`) | **2.26 ms** (`ds=-S`) | **7.97 ms** (2 passes: Grayscale ~1.5 + Wiggle ~6.5) | 15.3 us/draw | 10.55 ms (-6.48) |

*Key hardware insights from `RADICAL_GPU_PROFILE=gpu`:*
- **Exact neutral `BrightnessContrastGamma` cost:** **`2.20–2.26 ms/f`** hardware SGX543 time on every gameplay level (`1.52 ms` on `Menu` without `ds=-S`), plus `0.20–0.28 ms` CPU submit and `3.98 MiB` CDRAM for the `960x540` RGBA8+DS offscreen RT — solely to run a neutral `Hidden/BlitCopy#0` passthrough!
- **Exact GXM `ds=-S` (`ForceStore`) waste:** `Level 2-2` runs two identical 1-draw, 2-triangle full-screen `PostProcess` passes on the exact same frames: `RT 960x540 RGBA8 | ds=--` takes **`1.55 ms`**, whereas `backbuffer 960x544+DS | ds=-S` takes **`2.23 ms`** (**`+0.68 ms/scene`** = **`~1.36 ms/frame`** wasted writing `2 x 2.0 MiB` D24S8 to CDRAM across all 13 levels despite `0 loading` across all 2,096–4,125 scenes!).
- **`Level 5-3` Delirium:** Total hardware GPU is **`17.03 ms/f`** (`6.79` scene + `7.97` Grayscale+Wiggle + `2.26` neutral BCG). Disabling neutral BCG + `ds=-S` (P9) alone drops `5-3` to `~14.0 ms` (locked 60 fps margin without altering Wiggle).
- **GXM driver efficiency:** CPU submit is a lean **`10.9–15.3 us/draw`** (`0` fallback uniforms, 100% `direct_f32`), so `render: scene_sprites` CPU spikes (`7.39–7.90 ms/f` in `7-3`/`8-5`) are purely proportional to unbatched ForwardAdd draw count (`357–468` draws/f). (`Menu` `*` shows frame 61 without VSync wait; VSync-paced frames wait `6.97 ms` on swapchain flip.)

### 3.4 Real-Time Stepping Check (No `RADICAL_FIXED_DT`)

MRB configures `TimeManager.fixedDeltaTime = 0.02 s` (50 Hz) and `maximumDeltaTime = 0.333 s` (up to **16 `FixedUpdate` catch-up steps per slow frame**). Under `RADICAL_FIXED_DT=60`, each frame executes at most `0.83` physics steps on average; without `RADICAL_FIXED_DT` (what real players experience), slow crowd frames trigger a FixedUpdate catch-up spiral:

| Scene | Mode | Steady Window | fps (p50) | `frame_ms` p50 / p90 / p99 | `gpu_wait_ms` p50 | Est CPU p50 | `fixed_steps` mean / max | Impact |
|---|---|---|---:|---|---:|---:|---:|---|
| Level 5-5 | `FIXED_DT=60` | 1600–2199 | 20.0 | 50.04 / 50.09 / 66.74 | 23.40 | 25.31 | 0.83 / 1 | GPU-limited (`50.6 ms` GPU) |
| **Level 5-5** | **Real-time** | 1435–2099 | **14.0** | **71.47 / 112.89 / 194.62** | **0.03** | **71.10** | **3.95 / 15** | **Full FixedUpdate spiral** (CPU 2.8x, overtakes GPU!) |
| Level 2-2 | `FIXED_DT=60` | 400–1199 | 20.0 | 50.05 / 66.75 / 68.05 | 32.48 | 18.76 | 0.83 / 1 | GPU-limited (`56.2 ms` GPU) |
| **Level 2-2** | **Real-time** | 250–897 | **20.0** | **50.05 / 66.74 / 91.77** | **10.43** | **35.63** | **2.56 / 8** | CPU 1.9x (masked by GPU at p50; p99 +24 ms) |
| Level 8-3 | `FIXED_DT=60` | 500–1199 | 50.1 | 19.95 / 23.99 / 53.18 | 0.03 | 19.68 | 0.83 / 1 | Pure CPU-bound |
| **Level 8-3** | **Real-time** | 411–1049 | **52.0** | **19.23 / 28.51 / 80.56** | **0.03** | **18.96** | **1.09 / 9** | Steady at ~50 fps; p99 +27 ms after audio hitches |

**Takeaway:** Once a crowd scene drops below ~25 fps in real time (`Level 5-5`), 50 Hz physics catch-up multiplies `Physics2D` + `Enemy.FixedUpdate` by **4x–15x** (`25.3 -> 71.1 ms` CPU, `12–14 fps` real). Achieving locked 60 fps requires fixing BOTH GPU ForwardAdd (Tier 1) AND crowd CPU (Tier 2), plus capping `Time.maximumDeltaTime` at `0.06 s` (P7d) so rare hitches never cascade.

### 3.5 Per-Shader Fragment Cost & PC `RADICAL_GPU_COST=1` Correlation

PC `RADICAL_GPU_COST=1` (with `app0:shader-cache.bin` GXP instruction and sampler counts) correlates at **Pearson `r = 0.9715`** across the 7 GPU-bound scenes (**`r = 0.9806`** across all 14 scenes) and cleanly separates every 60 fps scene (`PC est <= 13.45 ms`) from every GPU-bound scene (`PC est >= 26.45 ms`). Frame-for-frame `tools/gpu_cost_fit.py check` against all 8 non-VSync-skewed hardware `gpu-profile.tsv` runs (`n = 400` frames) shows default Rubinite-fitted weights systematically underestimate MRB by `17%–39%` (`-4.5` to `-41.3 ms`, mainly because they omit MRB's `2.2 ms` `PostProcess`+`ds=-S` overhead and unweighted `16.9k–28.8k` tris / `357–468` draws), so **aim for `<= 10 ms` PC `RADICAL_GPU_COST=1` to safely stay under `16.67 ms` on Vita**. Fitting `tools/gpu_cost_fit.py fit` to MRB's 400 hardware frames achieves **`R^2 = 0.996` (`3%` median relative error, `2.25 ms` MAE)** driven by four physical SGX543 terms: **dependent texture reads (`mpx_dep = 1.82 ms/Mpx`)**, **render passes (`2.03 ms/pass`)**, **vertices (`kvert = 0.086 ms/kvert`, `~7.4 ms` in `Level 3-2` snow)**, and **draws (`0.041 ms/draw`, `~19 ms` in `Level 8-5`)**.

Per-program PC GPU breakdown (steady combat frame, Vita `960x544` scaled pixels, GXP fragment instructions / samplers):

| Scene | Total Draws / Tris | Total PC est | `Sprites/Diffuse#1` SPOT (43i/3s) | `Sprites/Diffuse#1` POINT (25i/2s) | `Pixel-Tint#1` (52–71i/2–3s) | ForwardAdd % of GPU | Base Pass (`#0`) | Post-FX / UI / Other |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Level 5-2 | 167 / 7,395 | 121.66 ms | 61.59 ms (65 dr, 5.12 Mpx) | 57.89 ms (69 dr, 8.27 Mpx) | — | **98.2%** | 1.94 ms (1.6%) | 0.24 ms (0.2%) |
| Level 7-3 | 423 / 9,879 | 96.00 ms | 74.06 ms (264 dr, 6.15 Mpx) | 15.30 ms (80 dr, 2.19 Mpx) | 3.50 ms (18 dr) | **96.7%** | 2.81 ms (2.9%) | 0.33 ms (0.3%) |
| Level 8-5 | 454 / 13,393 | 50.86 ms | — | 47.16 ms (368 dr, 6.74 Mpx) | — | **92.7%** | 3.32 ms (6.5%) | 0.38 ms (0.7%) |
| Level 3-2 | 110 / 28,692 | 39.18 ms | 34.80 ms (61 dr, 2.89 Mpx, 22.6k tris) | — | 1.03 ms (6 dr) | **91.4%** | 3.11 ms (7.9%) | 0.24 ms (0.6%) |
| Level 5-5 | 151 / 2,460 | 32.28 ms | 29.45 ms (90 dr, 2.45 Mpx) | — | — | **91.2%** | 2.57 ms (8.0%) | 0.26 ms (0.8%) |
| Level 2-2 | 179 / 5,630 | 35.64 ms | 11.67 ms (24 dr, 0.97 Mpx) | 18.81 ms (70 dr, 2.69 Mpx) | 1.02 ms (8 dr) | **88.4%** | 3.73 ms (10.5%) | 0.41 ms (1.2%) |
| Survival 6 | 90 / 3,400 | 27.15 ms | 23.15 ms (35 dr, 1.92 Mpx) | — | 0.11 ms (1 dr) | **85.7%** | 3.30 ms (12.1%) | 0.59 ms (2.2%) |
| Level 6-1 | 42 / 4,459 | 13.51 ms | 6.46 ms (2 dr, 0.54 Mpx) | — | — | 47.8% | 4.99 ms (36.9%) | 2.06 ms (15.2%) |
| Level 5-3 | 44 / 817 | 10.53 ms | — | — | — | 0.0% | 4.01 ms (38.1%) | 6.52 ms (Wiggle 5.56 + Grayscale 0.73) |

**Key takeaway:** Every single GPU-bound scene spends **85.7%–98.2%** of its fragment budget in ForwardAdd (`Sprites/Diffuse#1` and `Pixel-Tint#1`), with large (`>= 100k` Vita px) background quads alone accounting for **`49.8%–93.9%`** of total non-post-FX GPU time (`93.9%` in `5-2` from just two quads drawn 24–25x, `81.7%` in `Survival 6`, `60.3%` in `3-2`, `58.1%` in `5-5`, `55.3%` in `2-2`, `53.9%` in `8-5`, `49.8%` in `7-3`). Clipping each ForwardAdd draw to its light's projected screen-space AABB with `GxmDevice::set_scissor` (`sceGxmSetRegionClip`) and moving `unity_WorldToLight * world_pos` to the vertex shader directly attacks that bottleneck with zero visual change.

---

## 4. `RADICAL_PROFILE=1` Real-Hardware CPU Breakdown

Measured on real PS Vita hardware (`RADICAL_PROFILE=1 RADICAL_PROFILE_ICALLS=0`, steady combat windows, self-time in ms/frame; `CPU excl. present = Work - render: present`). Includes all 8 sub-60 fps scenes plus `Level 4-3` (uGUI reference) and `Level 1-1` (baseline reference).

| Scene | Work (ms/f) | Present (ms/f) | CPU excl. present | Sprites | Particles | Physics2D | Enemy C# | Canvases | Animators | Other C# | I/O + Upload |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Level 5-2 | 144.79 | 128.90 | **15.90** | 3.76 | 0.46 | 0.94 | 0.42 | 2.54 | 0.66 | 4.44 | 0.98 |
| Level 7-3 | 134.48 | 114.74 | **19.74** | 7.39 | 0.05 | 0.67 | 0.10 | 2.60 | 0.51 | 4.95 | 1.74 |
| Level 3-2 | 58.51 | 36.83 | **21.68** | 2.54 | **9.67** | 0.72 | 0.83 | 2.45 | 0.57 | 2.18 | 0.39 |
| Level 8-5 | 67.70 | 48.40 | **19.30** | **7.90** | 0.87 | 0.90 | 0.46 | 3.28 | 0.53 | 2.35 | 0.95 |
| Level 5-5 | 49.84 | 21.93 | **27.91** | 3.76 | 0.13 | **6.21** | **8.28** | 2.27 | 1.26 | 2.21 | 1.62 |
| Level 2-2 | 51.60 | 30.88 | **20.72** | 4.53 | 0.46 | 2.38 | 2.76 | 2.57 | 0.86 | 2.74 | 1.80 |
| Survival 6 | 43.93 | 30.92 | **13.01** | 1.99 | 1.22 | 1.01 | 0.66 | 2.36 | 0.63 | 2.13 | 1.33 |
| Level 8-3 | 22.02 | 0.13 | **21.88** | 2.07 | 0.29 | 4.04 | 2.92 | 2.83 | 0.88 | **6.10** | 0.93 |
| Level 4-3 | 16.76 | 3.49 | **13.27** | 1.54 | 0.16 | 0.94 | 0.74 | 2.75 | 0.60 | 4.07 | 0.77 |
| Level 1-1 | 16.55 | 5.23 | **11.32** | 0.84 | 0.04 | 0.91 | 0.35 | 2.43 | 0.58 | 3.79 | 0.70 |

- **Why real-hardware profiling mattered:** Comparing PC `RADICAL_PROFILE=1` to real PS Vita Cortex-A9 (444 MHz, 32 KiB L1 / 512 KiB L2) shows pointer-chasing and heap-allocating loops scale **29x–105x** slower on Vita (`SpawnCheckpoint.Update` 51x–105x, `particles: update` 49x, `physics2d: sync` 32x–36x, `Enemy.LateUpdate` 29x), whereas GXM sprite submission scales only **9x–17x**. Items that look invisible on PC (`0.015–0.071 ms/f`) become `1.6–4.2 ms/f` blockers on console.

### Exact CPU Bottlenecks Identified by Scene

1. **`render: scene_sprites` (`7.90 ms/f` in `8-5`, `7.39 ms/f` in `7-3`, `4.53 ms/f` in `2-2`, `3.76 ms/f` in `5-2`/`5-5`):**
   - Multi-pass ForwardAdd submits `151–464` unbatched draws/frame (`batches 1.0–2.0 of 3–5 draws` out of 151–464 total), re-running per-renderer light assignment, material uniform upload, and GXM draw setup on every light pass (`runtime/render/sprite.cpp:2999`, `lighting.cpp:625`). Collapsing ForwardAdd passes cuts CPU sprite submission in lockstep with GPU time.
2. **Snow particles without per-particle frustum culling (`Level 3-2`: `9.67 ms/f` CPU = `7.13 ms/f` `render: scene_particles` + `2.54 ms/f` `particles: update`):**
   - `runtime/particles/render.cpp:740` (`append_quads_impl`) builds quads for all off-screen flakes in large world-space snow systems (`28,692` triangles/frame total, `22,619` of which are re-drawn in ForwardAdd!). Per-particle frustum culling + reducing off-screen snow cuts both `7.13 ms/f` CPU and ~50%+ of `Level 3-2`'s GPU vertex/fragment cost.
3. **`GameObject.FindGameObjectsWithTag` linear scan (`Level 8-3`: `3.98 ms/f` across `3.2` calls/f, `Level 4-3`: `1.89 ms/f`, `Level 7-3`: `1.82 ms/f` coroutines + `0.57 ms/f`, `Level 5-2`: `1.60 ms/f`):**
   - `runtime/player/player.cpp:1566-1576` (`game_objects_with_tag`) iterates every `Object*` in `all_objects()` (`11,309–15,292` live objects per level, `~1.24 ms` per call on Cortex-A9) even though `g_find` already maintains a name index. `SpawnCheckpoint.Update` -> `GameManager.ForceCheckEnemies()` calls `FindGameObjectsWithTag("Enemy")` and `FindGameObjectsWithTag("Berserk")` every frame. Indexing by `tag_id` makes this `O(matching_enemies)` (`~0.02 ms/f`), immediately bringing `Level 8-3` under 16.7 ms.
4. **`Physics2D` query sync storm (`Level 5-5`: `6.21 ms/f` total — `3.27 ms/f` in sync alone; `Level 8-3`: `4.04 ms/f` — `1.99 ms/f` in sync; `Level 2-2`: `2.38 ms/f` — `1.33 ms/f` in sync):**
   - PC icall profiling confirms `Level 5-5` calls `PhysicsScene2D::LinecastArray_Internal_Injected` **`85.1 times/frame`** (`28.9/f` in `8-3`, `26.4/f` in `2-2`). Every query calls `physics2d::sync(true)` (`runtime/physics2d/world.cpp:1624`):
     - `sync (structural)` (`2.32 ms/f` in `5-5`, `0.92 ms/f` in `8-3`) walks `sync_joints()` (`world.cpp:1327`) across all joints whenever `transform_change_generation()` ticks.
     - `sync (pose)` (`0.95 ms/f` in `5-5`, `1.07 ms/f` in `8-3`) walks every live `Rigidbody2D` and `Collider2D` because the global `transform_change_generation()` is dirtied by any non-physics UI/camera/sprite Transform change between queries!
   - Actual `b2World::Step` is only **`0.85 ms/f`** in `Level 5-5` (`0.47 ms/f` in `8-3`) — query sync costs **3.85x more than the physics solver itself**.
5. **Crowd scripts + Animator/LayerMask string-hash heap allocations (`Level 5-5`: `8.28 ms/f` Enemy C# = `4.21 ms/f` `Enemy.LateUpdate` + `2.66 ms/f` `Enemy.FixedUpdate` + `1.41 ms/f` `Enemy.Update`; `Level 8-3`: `2.92 ms/f`; `Level 2-2`: `2.76 ms/f`):**
   - `runtime/bindings/animation.cpp:27` (`hash_of`) and `runtime/bindings/core.cpp:436` (`LayerMask::NameToLayer_Injected`) call `managed::to_utf8(name)`, allocating and freeing a heap `std::string` on every call. In `Level 5-5`, PC icall profiling counts **`1,508.6` string-hash/name-lookup icalls per frame** (`625.1` `Animator.SetBool(string)`, `253.8` `Animator.StringToHash`, `242.7` `SetFloat(string)`, `241.6` `SetInteger(string)`, `145.4` `LayerMask.NameToLayer`).
   - Direct UTF-16 hashing/comparison without heap allocation eliminates all 1,509 allocations/frame generically in Radical; caching Animator parameter hashes + skipping idle `ParticleCheck.LateUpdate` / off-screen crowd ticks in MRB's port attacks the remaining managed overhead.
6. **Canvases (`2.27–3.28 ms/f` across every level):**
   - Radical is already ~9x faster than old Unity 5.3 (`2.75 ms/f` vs `25 ms/f` in `Level 4-3`). `Level 8-5` is highest (`3.28 ms/f`) due to `219` `Canvas` / `1,152` `CanvasRenderer` objects. Not a primary blocker, though skipping inactive/unchanged canvases is a clean ~1 ms win.
7. **Other steady CPU items:**
   - `Rewired.InputManager.Update`: `0.59–0.68 ms/f` consistently across all levels (already cheaper than Unity's `1.0 ms/f`).
   - `SpriteManager.Update`: `0.44–0.88 ms/f` (`GetComponentsForListInternal_Injected` `78–99` calls/f).
   - `anim: animators`: `0.51–0.88 ms/f` (`1.26 ms/f` in 33-character `Level 5-5`) — already lean.
   - `io: read` + `render: texture first upload`: `0.39–1.80 ms/f` amortized across the profiling window, concentrated in sharp `18–126.6 ms` main-thread hitches (Section 5.2).

---

## 5. Memory, Load Times, Audio Hitches & GC

### 5.1 Memory, Load Times & Prewarm Waste (14 Scenes)

| Scene | Load (s) | C heap peak (used / taken MiB) | GC heap (MiB) | CDRAM peak (MiB) | LPDDR / spill (MiB) | Min free RAM (MiB) | Prewarm drawn / never (unused MiB) | `texture-subst` read / SHA / dec (ms) | Audio hitches (>5 ms, max) |
|---|---:|---|---:|---:|---|---:|---|---|---|
| Menu | 9.64 | 26.3 / 27.4 | 15.6 | 27.3 | 10.0 / 0.0 | 176.0 | 8 / 131 (20.5) | 3099 / 542 / 263 (8.2 MiB) | 0 (0.1 ms) |
| Level 1-1 | 10.27 | 27.8 / 32.4 | 15.6 | 63.1 | 10.0 / 0.0 | 175.0 | 45 / 307 (42.6) | 8066 / 1106 / 601 (16.8 MiB) | 24 (51.8 ms) |
| Level 5-2 | 11.52 | 29.1 / 32.5 | 15.6 | 58.7 | 10.0 / 0.0 | 176.0 | 45 / 320 (42.8) | 7762 / 1086 / 595 (16.4 MiB) | 17 (55.2 ms) |
| Level 2-2 | 10.32 | 39.6 / 41.6 | 15.6 | 67.0 | 10.0 / 0.0 | 175.0 | 58 / 253 (41.1) | 7602 / 1270 / 659 (19.2 MiB) | 31 (126.6 ms) |
| Level 7-3 | 9.01 | 34.7 / 35.9 | 15.6 | 59.3 | 10.0 / 0.0 | 176.0 | 53 / 199 (41.9) | 6230 / 1115 / 606 (16.8 MiB) | 25 (57.8 ms) |
| Level 8-1 | 11.42 | 33.3 / 35.5 | 15.6 | 59.5 | 10.0 / 0.0 | 176.0 | 53 / 320 (38.7) | 7897 / 1074 / 597 (16.3 MiB) | 35 (47.9 ms) |
| Level 8-5 | 8.61 | 35.3 / 37.0 | 15.6 | 59.9 | 10.0 / 0.0 | 176.0 | 46 / 197 (38.4) | 6144 / 1043 / 587 (15.8 MiB) | 15 (33.7 ms) |
| Level 5-5 | 8.11 | 33.4 / 39.6 | 15.6 | 65.5 | 10.0 / 0.0 | 176.0 | 43 / 192 (39.3) | 6554 / 1207 / 660 (18.2 MiB) | 20 (46.1 ms) |
| Level 8-3 | 8.63 | 34.0 / 35.6 | 15.6 | 60.9 | 10.0 / 0.0 | 176.0 | 45 / 200 (41.9) | 6038 / 1132 / 606 (17.1 MiB) | 23 (43.0 ms) |
| Survival 6 | 8.80 | 36.0 / 43.9 | 15.6 | 63.7 | 10.0 / 0.0 | 175.0 | 47 / 197 (40.7) | 5882 / 1079 / 602 (16.4 MiB) | 21 (47.6 ms) |
| Level 4-3 | 9.12 | 33.7 / 35.3 | 15.6 | 58.7 | 10.0 / 0.0 | 176.0 | 46 / 244 (41.5) | 6582 / 1015 / 584 (15.4 MiB) | 17 (76.9 ms) |
| Level 3-2 | 8.70 | 26.3 / 32.6 | 15.6 | 57.2 | 10.0 / 0.0 | 176.0 | 60 / 202 (35.2) | 6138 / 1006 / 568 (15.3 MiB) | 12 (18.3 ms) |
| Level 5-3 | 7.99 | 31.4 / 33.4 | 15.6 | 64.6 | 10.0 / 0.0 | 175.0 | 40 / 222 (41.4) | 6447 / 1096 / 612 (16.6 MiB) | 41 (36.2 ms) |
| Level 6-1 | 10.32 | 30.7 / 35.0 | 15.6 | 58.6 | 10.0 / 0.0 | 176.0 | 39 / 270 (43.3) | 7106 / 1084 / 592 (16.4 MiB) | 26 (57.0 ms) |

### 5.2 Root Causes of Mid-Play Hitches & Slow Loads

- **Audio hitches (`RADICAL_AUDIO_PRELOAD=0` in `radical/pack.json`):** Every gameplay level suffers **12–41 synchronous main-thread clip reads** of `10–126.6 ms` (`au_main_ms`) on first SFX play (`Level 2-2` f523: `126.6 ms`, `Level 4-3` f815: `76.9 ms`, `Level 7-3`: `57.8 ms`, `Level 6-1`: `57.0 ms`, `Level 5-2`: `55.2 ms`, `Level 1-1`: `51.8 ms`). These single-handedly pull 60 fps scenes (`1-1`, `4-3`, `5-3`, `6-1`, `8-1`) down to `10.6–21.9 fps` 1% lows. Verified on PC: turning `RADICAL_AUDIO_PRELOAD=1` (with `RADICAL_AUDIO_KEEP_COMPRESSED=1`) drops first-play delay to `0.0 ms` but preloads MRB's entire 1,100-clip global soundbank (`53.8 MiB` compressed into the 128 MiB C heap, adding ~5–8 s to boot), whereas any single level actually plays only `20–72` clips (`1.1–7.4 MiB` compressed + `0.5–1.0 MiB` read-ahead + `0.10–2.51 MiB` decoded-once via `#589`). The clean generic fix is **offloading lazy `RADICAL_AUDIO_PRELOAD=0` clip reads to the audio worker thread** in Radical (`runtime/audio/`) — zero main-thread hitches, zero boot-time penalty, and `1.1–7.4 MiB` RAM.
- **Mid-play lazy texture uploads:** `Level 5-3` f338 spikes **`406.9 ms`** (`cdram 62.39 -> 64.01 MiB`, Delirium effect textures + temporary RTs), `Level 6-1` f427 spikes **`265.9 ms`**, and `Survival 6` f976 spikes **`195.7 ms`** (`cdram 59.34 -> 63.51 MiB`, wave spawn textures). Generating an MRB `first-use` list (Radical's `docs/first-use.md`) prewarms/prefetches active gameplay & FX textures ahead of use.
- **Scene load time (`8.0–11.5 s`):** `texture-subst` accounts for `7.6–9.8 s` (`~85%` of total load time) reading `336–455` textures (`15.3–19.2 MiB`) via individual random-offset seeks (`~2.1–2.7 MiB/s` vs `7–11 MiB/s` sequential on Vita storage), plus `1.0–1.27 s` in per-texture SHA-256 and `0.57–0.66 s` LZ4 decode — yet **`77%–88%` (`35.2–43.3 MiB` CDRAM)** of those prewarmed textures are never drawn during the run (mostly the 3 unselected fighters, inactive cutscenes, and later checkpoints).

### 5.3 What Radical Already Solves vs. Old Unity 5.3 Vita Port

| Subsystem | Old Unity 5.3 Vita Port | Radical (`8b7e6eac`) on Real Vita Hardware |
|---|---|---|
| Clocks | 333 MHz default until patched | 444 MHz CPU / 222 MHz GPU out of the box |
| GC pauses in play | 120–150 ms full Boehm stops | Incremental 3 ms slice: **0 collections** in 12/14 scenes, 1 incremental collection in `1-1`/`2-2` (`8–11 ms` total across 5–6 stops, **max `2.1 ms` world stop**); `0.22–2.06 KiB/f` alloc |
| uGUI (`Level 4-3`) | 25 ms/f CPU (`10.4 fps`) | **`2.75 ms/f`** CPU (`60.0 fps`) |
| Audio mixer thread | ~90% of one core, crackled | `0.48–2.02 ms` mean mixer call (`< 10%` of a core); 0 dry grains in 12/14 scenes (1 dry grain in `4-3`/`8-3`) |
| Vorbis decode-once | Re-decoded / 186 MB PCM | `#589` active: 2–18 clips cached (`0.10–2.51 MiB`) |
| Shader compilation | Runtime stalls / missing lit | `159` precompiled GXP blobs, **`0` runtime misses** |
| CDRAM / Texture memory | CDRAM full (142–204 MB assets) | `57.2–67.0 MiB` peak CDRAM (`26 MiB` free), **`0.0 MiB` LPDDR spill**, `175–176 MiB` free user RAM |
| Delirium FX (`Level 5-3`) | 30 fps (20 ms Wiggle GPU) | **`60.0 fps`** p50 out of the box |

---

## 6. Ranked Phase 3 60 fps Optimization Plan

Ordered by measured real-hardware impact (`ms/frame` saved and number of scenes unblocked), cleanly split between **Generic Radical Engine PRs (`xob0t/radical`)** and **MRB Port PRs (`xob0t/mrb-radical`)**.

### Tier 1 — Unlocks 60 fps Across All 7 GPU-Bound Scenes (ForwardAdd Lighting)

| Priority | Repo | Optimization & Target | Affected Scenes | Est. Savings | Risk / Visual Tradeoff |
|---:|---|---|---|---|---|
| **P0** | `radical` | **Screen-space light scissor rect + tight spot-cone AABB culling:** Compute each point/spot light's projected screen-space AABB and clip ForwardAdd draws with `GxmDevice::set_scissor` (`runtime/gfx/gxm/device_gxm.cpp:2987`, `sceGxmSetRegionClip` already implemented!). Add proper cone-vs-AABB test in `runtime/render/lighting.cpp:637` (currently only tests the half-space behind the spot plane). | `5-2`, `7-3`, `2-2`, `3-2`, `5-5`, `Survival 6`, `8-1` | **35–75 ms GPU** in `5-2`/`7-3`; **10–25 ms GPU** in `2-2`/`3-2`/`5-5`/`S6` | **Zero visual change** (100% lossless!) |
| **P1** | `radical` | **Eliminate SGX543 dependent texture reads (`_LightTexture0`/`_LightTextureB0`), move `unity_WorldToLight * world_pos` to VS, and add single-pass multi-light sprite ForwardBase (top 4 lights in 1 pass + batching):** NNLS regression (`R^2 = 0.995`) proves dependent texture reads (`mpx_dep`, `1.82 ms/Mpx`) dominate SGX543 time. Moving affine `unity_WorldToLight` to VS (`runtime/render/builtin_cg.cpp:653-670`) and replacing distance/spot LUT fetches with analytic half-precision falloff eliminates 100% of dependent reads and cuts `Sprites/Diffuse#1` from 43i/3s to ~15i/1s. Adding a single-pass 4-light `Sprites/Diffuse` ForwardBase variant (folding overflow into vertex/SH) then enables lit sprite batching (`runtime/render/sprite.cpp:2999`). | All 7 GPU-bound scenes (`5-2`, `7-3`, `8-5`, `3-2`, `2-2`, `5-5`, `S6`) | **35–70 ms GPU + 3–6 ms CPU** (`scene_sprites` draws collapse 390–464 -> ~50–70) | VS math + analytic falloff: **imperceptible visual diff**. 4-light cap: negligible in `< 5`-light rooms; minor softening in 20+-light rooms (preserves floor pools, unlike folding all lights into SH per `lighting.h:203`) |
| **P2** | `mrb-radical` | **Optimize `pixel-tint-add.frag.cg` (VS light coords + early alpha discard) & `Level 8-5` wide fire-light policy:** Move `unity_WorldToLight * world_pos` to `pixel-tint-add.vert.cg`, early-`discard` `t.a == 0` before 4-slot palette matching + light fetches (cuts 71i/3s -> ~25i and skips ~60% transparent quad padding). For `Level 8-5`'s 4 range-100 full-room fire lights (`47.2 ms` GPU / `368` draws), evaluate them per-vertex (`ForceVertex`) or via the P1 single-pass shader. | `8-5`, `7-3`, `2-2`, `3-2` | **35–42 ms GPU + 5 ms CPU** in `8-5`; **1–3 ms GPU** in `7-3`/`2-2`/`3-2` | Slight smoothing on `8-5` ambient fire glow (matches old port's verified `8-5` cut) |

### Tier 2 — Unlocks 60 fps on CPU-Bound & Dual-Bound Crowd/Snow Scenes

| Priority | Repo | Optimization & Target | Affected Scenes | Est. Savings | Risk / Visual Tradeoff |
|---:|---|---|---|---|---|
| **P3** | `radical` | **Index `GameObject`s by `tag_id` in `g_find`:** Replace the linear `all_objects()` (`11.3k–15.3k` objects) scan in `player::game_objects_with_tag` (`runtime/player/player.cpp:1566-1576`) with a per-`tag_id` vector maintained on spawn/destroy/tag-change. | `8-3`, `4-3`, `7-3`, `5-2` | **`3.98 ms/f` in `8-3`** (instant 60 fps!), **`1.89 ms/f` in `4-3`**, **`1.82–2.39 ms/f` in `7-3`**, **`1.60 ms/f` in `5-2`** | **Zero visual/gameplay change** |
| **P4** | `radical` | **Eliminate `Physics2D` query sync storm (`world.cpp:1327, 1510, 1624`):** Separate a physics-transform generation counter from the global UI/camera/sprite `transform_change_generation()` (only bump when a Transform with a `Rigidbody2D`/`Collider2D`/`Joint2D` moves!), and skip `sync_joints()` inside read-only `Linecast`/`Overlap` queries (joints only affect `b2World::Step`, never spatial queries). | `5-5`, `8-3`, `2-2`, `7-3`, `4-3` | **`2.8–3.2 ms/f` in `5-5`**, **`1.6–1.9 ms/f` in `8-3`**, **`1.0–1.3 ms/f` in `2-2`** | **Zero visual/gameplay change** (full Unity conformance) |
| **P5** | `radical` | **Per-particle frustum culling in `append_quads_impl` (`runtime/particles/render.cpp:740`):** Cull individual particles outside the active camera's expanded frustum/ortho rect before sorting & building vertex quads. | `3-2`, `8-1`, `8-5`, `S6` | **`4–6 ms/f` CPU + `10–18 ms` GPU** in `3-2` (snow) | **Zero visual change** |
| **P6** | `radical` | **Zero-allocation UTF-16 string hashing & lookup (`animation.cpp:27`, `core.cpp:436`):** Hash `ManagedSpanWrapper` UTF-16 directly into CRC32 in `Animator::hash_of` (`SetBool`/`SetFloat`/`SetInteger`/`StringToHash`) and compare directly in `LayerMask::NameToLayer_Injected`, eliminating **1,509 heap `std::string` allocations/frame** in `Level 5-5`. | `5-5`, `8-3`, `2-2` | **`1.5–2.5 ms/f` CPU** in `5-5`, **`0.5–1.0 ms/f`** in `8-3`/`2-2` | **Zero visual/gameplay change** |
| **P7** | `mrb-radical` | **MRB crowd script micro-cuts & `maximumDeltaTime` safety cap (Cecil pass on `MRB.Game`):** (a) Pre-hash constant Animator parameter strings in `Character.Animate` / `Enemy.LateUpdate`; (b) early-return `ParticleCheck.LateUpdate` when `particleCount == 0`; (c) cache `Renderer` in `SpriteManager.Update` (`0.44–0.88 ms/f`); (d) cap `Time.maximumDeltaTime` at `0.06 s` (max 3 physics steps/frame instead of 16) so rare hitches cannot trigger a real-time FixedUpdate death spiral (Section 3.4); (e) throttle idle off-screen crowd AI/linecasts in `Level 5-5` if CPU still exceeds `16.0 ms` after P3–P6. | `5-5`, `8-3`, `2-2`, `1-1` | **`2.0–4.0 ms/f` CPU** in `5-5`, **`0.8–1.5 ms/f`** in `8-3`/`2-2`; prevents 3–15x FixedUpdate spirals | (a)-(c): **zero gameplay change**; (d) only slows clock below 17 fps; (e) Vita-only if needed |

### Tier 3 — Eliminates 1% Low Hitches, Post-FX Overhead & Cuts Load Times ~2–3x

| Priority | Repo | Optimization & Target | Affected Scenes | Est. Savings | Risk / Visual Tradeoff |
|---:|---|---|---|---|---|
| **P8** | `radical` | **Async worker reads for lazy `RADICAL_AUDIO_PRELOAD=0` clips (`runtime/audio/`):** When `AudioSource.Play()` hits an unloaded clip under `RADICAL_AUDIO_PRELOAD=0`, queue the compressed file read onto the existing audio worker thread instead of blocking the main game thread for `10–126.6 ms`. (Eagerly setting `RADICAL_AUDIO_PRELOAD=1` preloads all 1,100 global clips = `53.8 MiB` compressed at boot; async lazy reads keep RAM at `1.1–7.4 MiB` and boot fast.) | All 13 gameplay levels | **1% low jumps `10.6–21.9 fps` -> `55–60 fps`** on all 60 fps levels; removes `0.4–1.4 ms/f` amortized `io: read` | First play of a brand-new SFX starts 1–2 mixer grains later (~20–40 ms), imperceptible vs 50–127 ms visual freeze |
| **P9** | `mrb-radical` + `radical` | **Disable neutral `Colorful.BrightnessContrastGamma` (`CameraFollowing.bcg`) + fix unnecessary GXM D24S8 `ForceStore` (`gxm_surface_keep.h:51`):** Currently `effects > 0` (`renderer.cpp:1193`) forces a `960x540` offscreen RGBA8+DS RT (`3.98 MiB` CDRAM) and a second GXM `PostProcess` scene (`Hidden/BlitCopy#0`) costing **`2.20–2.23 ms` hardware GPU** on every single level. Furthermore, `keep_on_stencil_use` (`runtime/gfx/gxm/gxm_surface_keep.h:51`) permanently latches `ForceStore` (`ds=-S`) on both targets after a single stencil draw even though **0 of 2,096–4,125 scenes ever load depth/stencil across splits** (`0 loading` in all 13 levels); `Level 2-2` directly proves `+0.68 ms/scene` (`2.23 ms` `ds=-S` vs `1.55 ms` `ds=--` on identical 1-draw blits, `~1.36 ms/frame` wasted across both scenes). | All 14 scenes | **`~2.9–3.6 ms` GPU** (`2.2 ms` from skipping neutral BCG + `~0.68–1.36 ms` from avoiding `ds=-S` D24S8 stores) + **`0.3 ms` CPU** + **`4.0 MiB` CDRAM** | **Zero visual change** |
| **P10** | `mrb-radical` + `radical` | **MRB `radical-first-use.txt` (`tools/first_use.py make`) + sorted/coalesced `scene_prewarm.cpp` reads:** Ship `<data>/radical-first-use.txt` from `RADICAL_FIRST_USE_TRACE` routes so active gameplay & FX textures prefetch on background threads during scene load (eliminating `Level 5-3` f338 `406.9 ms` and `Level 6-1` f427 `265.9 ms` hitches) instead of greedily prewarming `77%–88%` (`35–43 MiB` CDRAM) of never-drawn prefab textures via `scene_prewarm.cpp:430`. Sort `to_upload` (`scene_prewarm.cpp:468`) by `textures.bin` container offset and skip per-texture SHA-256 once the pack is verified/bound (`1.0–1.27 s`). | All 14 scenes | **Load times `8.0–11.5 s` -> `~2.5–4.0 s`**; **`-35 to -43 MiB` CDRAM**; removes `266–407 ms` mid-play upload hitches | **Zero visual change** |
| **P11** | `radical` | **Canvas dirty-skip for static/inactive HUD (`runtime/render/ui.cpp:3879`, `prepare_canvases` / `scene_canvases`):** Skip rebuilding unchanged HUD canvases (`2.27–3.28 ms/f` steady overhead across `817–1,152` `CanvasRenderer` objects per level). | All 14 scenes (especially `8-5`, `8-3`, `4-3`) | **`~1.0–1.5 ms/f` CPU** | **Zero visual change** |

### Projected Post-Phase-3 Budget on Hardest Scenes

- **`Level 5-2`:** GPU `135 ms` -> `~12–15 ms` (P0 + P1 + P9); CPU `14.3 ms` -> `~9.5 ms` (P1 + P3) => **60 fps**.
- **`Level 7-3`:** GPU `117 ms` -> `~12–15 ms` (P0 + P1 + P2 + P9); CPU `16.8 ms` -> `~10.5 ms` (P1 + P3) => **60 fps**.
- **`Level 8-5`:** GPU `51 ms` -> `~8–11 ms` (P1 + P2 + P9); CPU `17.9 ms` -> `~11.0 ms` (P1 + P2 + P11) => **60 fps**.
- **`Level 3-2`:** GPU `45 ms` -> `~10–14 ms` (P0 + P1 + P5 + P9); CPU `19.8 ms` -> `~12.0 ms` (P5 + P1) => **60 fps**.
- **`Level 5-5`:** GPU `23 ms` -> `~7–10 ms` (P0 + P1 + P9); CPU `25.3 ms` -> `~13.5–15.5 ms` (P4 + P6 + P7 + P1) => **60 fps**.
- **`Level 2-2`:** GPU `32 ms` -> `~9–12 ms` (P0 + P1 + P9); CPU `18.8 ms` -> `~12.5 ms` (P1 + P4 + P6 + P7) => **60 fps**.
- **`Survival 6`:** GPU `35 ms` -> `~9–12 ms` (P0 + P1 + P9); CPU `12.0 ms` -> `~9.5 ms` (P1 + P8) => **60 fps**.
- **`Level 8-3`:** GPU `< 4 ms`; CPU `19.7 ms` -> `~12.5 ms` (P3 + P4 + P6) => **60 fps**.

---

## 7. Phase 3 Port Optimizations (P2, P7, P9-BCG, P10)

Port-side Phase 3 optimizations implemented in `xob0t/mrb-radical` (`radical/compat/MrbPerf.cs`, `radical/passes/Perf.cs`, `radical/cg/pixel-tint-add-light.vert.cg`, `radical/cg/pixel-tint-add.frag.cg`, `radical/cg/cg-programs.txt`, `tools/first_use_list.py`, `radical/vita/radical-first-use.txt`, `scripts/vita/stage_data.py`), built against Radical `6bdbcc42` (`192` precompiled GXP blobs in `app0:shader-cache.bin`, `0.15 MiB`, `0` compile failures, `0` runtime shader misses, `0` exceptions across all verified scenes) and measured on **real PS Vita hardware** (`MRBR00001`, 444/222 MHz, `--screen off`, `--clear-saves`):

- **P9-BCG (Skip neutral `Colorful.BrightnessContrastGamma`):** `Perf.cs` hooks `CameraZoom.Awake`, `CameraZoom.UpdateGamma`, and `Colorful.BaseEffect.Start` into `MrbPerf.SyncBcg`, disabling `BrightnessContrastGamma` whenever `Brightness == 0 && Contrast == 0 && Gamma == 1` (and re-enabling automatically if non-neutral values are set). Eliminates the `960x540` offscreen RT and full-screen `Hidden/BlitCopy` pass on every frame of every level (every non-Delirium level drops from 2 GXM scenes/f to 1 scene/f straight to `backbuffer 960x544+DS`; `Level 5-3` drops from 4 to 3 scenes/f). Pixel-identical on PC (`check` 20/20 shots `max_mae = 0.0007`, `story-warp` 66/66 shots match).
- **P2 (`pixel-tint-add` Cg shader + Vita `Level 8-5` wide fire-light policy):**
  - `pixel-tint-add-light.vert.cg` moves `unity_WorldToLight * w` to the vertex shader via Radical GXM's cross-stage uniform (`TEXCOORD3`); `pixel-tint-add.frag.cg` adds early `if (t.a < half(0.004)) discard;` before 4-slot palette matching + lighting and replaces `_LightTexture0`/`_LightTextureB0` dependent LUT fetches with half-precision analytic Unity falloff (`1 / (1 + 25*d^2)` faded over `[0.64, 1.0]` + analytic spot cone), cutting `Sprites/Pixel-Tint - Diffuse#1` from `2–3` samplers to **`1` sampler** (`0` dependent reads).
  - On Vita only (`Radical.Runtime.Target() == "vita"`, PC unchanged), `MrbPerf.ApplyScenePolicies` sets `Level 8-5`'s 4 wide point fire lights (`range > 20`) to `LightRenderMode.ForceVertex`.
- **P7 (Crowd script micro-cuts & Vita `Time.maximumDeltaTime` cap):**
  - `Perf.cs` (verified with `PlatformStubs.CheckStacks`) rewrites `99` `Animator.Set*(string)` and `118` `Animator.Get/Trigger(string)` calls to compile-time CRC-32 `int` overloads, `360` `AnimatorStateInfo.IsName(string)` calls to zero-icall `MrbPerf.StateIsHash`, and `123` `LayerMask.NameToLayer(string)` calls (`13` unique layers) to O(1) `MrbPerf.CachedNameToLayer`; adds a `particleCount == 0` early return to `ParticleCheck.LateUpdate`; and caches `GetComponent<Renderer>()` in `SpriteManager.Update`/`CheckSprites` (cleared on `SceneManager.sceneUnloaded`). On PC `Level 5-5`, string-hash icalls drop from ~`1,509/f` to `0` (`SetBoolString`/`SetIntegerString` = `0`, `SetFloatString` = `5` total, `StringToHash` = `99` total, `NameToLayer` = `8` total).
  - On Vita only, `MrbPerf.Boot` caps `Time.maximumDeltaTime = 0.06f` (max 3 physics steps/frame at 50 Hz instead of 16), eliminating real-time FixedUpdate catch-up spirals.
- **P10 (MRB `radical-first-use.txt`):** `tools/first_use_list.py` (adapted from `rubinite-radical`, MIT) records `RADICAL_FIRST_USE_TRACE` across 8 deterministic routes (`check`, `story-warp`, `survival-extras`, `survival-6`, `level-5-3`, `level-5-5`, `level-6-1`, `level-8-5`) to generate `radical/vita/radical-first-use.txt` (`9,403` entries across `48` scenes, `597.3 KiB`), automatically staged into `Data/radical-first-use.txt` by `scripts/vita/stage_data.py`.

### 7.1 Real PS Vita Hardware Before vs. After

| Scene (Window) | Mode | fps p50 (Before -> After) | 1% low (Before -> After) | `frame_ms` p50 / p90 / p99 (After) | Est CPU p50 (Before -> After) | Load (Before -> After) | Key Hardware Win |
|---|---|---:|---:|---|---:|---:|---|
| Level 1-1 (300–999) | `FIXED_DT=60` | 60.0 -> **60.0** | 19.6 -> **32.1** | 16.68 / 16.75 / 31.15 | 9.03 -> **8.64** | 10.27 -> **6.59 s** (`-35.8%`) | Same-VPK P10 A/B: load `9.53 -> 6.59 s` (`-2.94 s`), main-thread `texture-subst` `9,836 -> 1,542 ms` (`6.4x` cut); 1 GXM scene/f |
| Level 4-3 (300–999) | `FIXED_DT=60` | 60.0 -> **60.0** | 21.9 -> **23.1** | 16.68 / 17.59 / 43.25 | 14.07 -> **10.06** (`-4.01`) | 9.12 -> **6.03 s** (`-33.9%`) | `-4.01 ms/f` CPU; 1 GXM scene/f (neutral BCG skipped) |
| Level 5-3 (250–1199) | `FIXED_DT=60` | 60.0 -> **60.0** | 10.6 -> **28.1** (`2.65x`) | 16.68 / 16.82 / 35.54 | 11.89 -> **11.20** (`-0.69`) | 7.99 -> **5.21 s** (`-34.8%`) | **f338 hitch `406.9 -> 54.0 ms` (`7.5x` cut)**; HW GPU `17.03 -> 14.91 ms/f` (`-2.12 ms`, 3 scenes/f, under `16.67 ms`) |
| Level 6-1 (300–999) | `FIXED_DT=60` | 59.8 -> **59.9** | 12.3 -> **28.0** (`2.28x`) | 16.69 / 33.38 / 35.74 | 8.87 -> **7.65** (`-1.22`) | 10.32 -> **7.53 s** (`-27.0%`) | **f427 hitch `265.9 -> 91.3 ms` (`2.9x` cut)**; 1 GXM scene/f |
| **Level 8-5** (900–1399) | `FIXED_DT=60` | **15.0 -> 30.0** (`2.0x`) | **12.0 -> 20.0** | **33.37 / 33.45 / 50.10** | **17.89 -> 14.18** (`-3.71`) | 8.61 -> **6.73 s** (`-21.8%`) | **HW GPU `73.60 -> 33.71 ms/f` (`-39.89 ms` / `-54.2%`)**; draws `468 -> 230`, tris `16,896 -> 8,466`, `gpu_wait 50.78 -> 18.87 ms`, CPU `< 16.7 ms` |
| **Level 8-3** (500–1199) | `FIXED_DT=60` | **50.1 -> 54.5** | **13.4 -> 20.6** | 18.36 / 22.97 / 48.53 | **19.68 -> 18.11** (`-1.57`) | 8.63 -> **7.53 s** (`-12.7%`) | Pure CPU-bound crowd cut `-1.57 ms/f` (P3 tag index in Radical unlocks 60 fps) |
| **Level 5-5** (1600–2199) | `FIXED_DT=60` | 20.0 -> 20.0 | **11.6 -> 18.2** | 50.03 / 50.08 / 54.84 | **25.31 -> 22.67** (`-2.64`) | 8.11 -> **5.73 s** (`-29.3%`) | `-2.64 ms/f` CPU (`-2.72 ms/f` in `1800–2090`); `p99 -11.9 ms`; still GPU-bound by `Sprites/Diffuse#1` until Radical P0/P1 |
| **Level 5-5** (1435–2099) | **Real-time** | **14.0 -> 16.4** | **5.1 -> 10.0** (`1.96x`) | **60.87 / 72.05 / 99.66** | **71.10 -> 60.57** (`-10.53`) | 8.11 -> **5.72 s** (`-29.5%`) | **`fixed_steps` `3.95 / 15` -> `2.55 / 3`** (P7d eliminates 15-step FixedUpdate spiral; `p90 -40.8 ms`, `p99 -95.0 ms`) |
| Level 7-3 (350–749) | `FIXED_DT=60` | 7.5 -> 7.5 | 6.7 -> 6.7 | 133.46 / **133.51** / 150.16 | 16.76 -> **16.39** (`-0.37`) | 9.01 -> **7.36 s** (`-18.3%`) | `p90 -16.64 ms` (1 VSync bucket); `Pixel-Tint#1` `0` dep reads (`1` sampler); still GPU-bound by `Sprites/Diffuse#1` until Radical P0/P1 |

### 7.2 Hardware SGX543 Per-Pass Verification (`RADICAL_GPU_PROFILE=gpu`)

| Scene (Window) | Before Hardware GPU (`ms/f`) | After Hardware GPU (`ms/f`) | Delta | After Pass Breakdown |
|---|---:|---:|---:|---|
| **Level 8-5** (1040–1089) | **73.60** (`71.38` scene + `2.22` BCG; `468` dr, `16,896` tris) | **33.71** (`p50 33.81`, `p99 34.69`; `229.8` dr, `8,466` tris) | **-39.89 ms/f (-54.2%)** | 1 scene: `33.71 ms` `Main Camera` straight to `backbuffer 960x544+DS` (`postfx 0.000 ms`, `rt_switches 1.0`) |
| **Level 5-3** (390–439) | **17.03** (`6.79` scene + `7.97` Grayscale/Wiggle + `2.26` BCG; 4 scenes/f) | **14.91** (`p50 14.87`, `p99 15.28`; `44.1` dr, 3 scenes/f) | **-2.12 ms/f (-12.4%)** | 3 scenes: `6.87 ms` `Main Camera` (`RT 960x540`) + `1.60 ms` Grayscale (`RT 960x540`) + `6.44 ms` Wiggle (`backbuffer 960x544+DS`), zero neutral BCG pass |

All 9 Phase 3 real-hardware runs exited cleanly with `RESULT exit 0`, `0` managed exceptions, `0` shader-cache misses, `0` `drawn with no Cg program` warnings, `0.0 MiB` LPDDR texture spill, and `58.6–69.1 MiB` peak CDRAM. Real-hardware `RADICAL_RENDER_SHOT` before/after comparison on `Level 8-5` (frame `1100`) matches within **`mae = 1.76 / 255`** (visually indistinguishable while doubling FPS `15.0 -> 30.0` and cutting hardware GPU `-54.2%`). PC gameplay & determinism verified unchanged across `check` (`0` exc, 20/20 shots match), `story-warp` (34 levels, 66/66 shots match), `pad-tutorial`, `boss-1-3` (`87.5 s`), `boss-5-5` (`253.0 s`), `boss-8-4` (`98.7 s`), and `boss-8-5` (`768.8 s` + `Level 8-6` `36.1 s`, all `0` restarts, `0` exc).

---

## 8. Phase 3 Combined Real-Hardware Verification (`radical 2e3f9cb4` + `mrb-radical 39f362e`)

Combined end-to-end verification on **real PS Vita hardware** (`MRBR00001`, 444/222 MHz, `--screen off`, `--clear-saves`) bringing together all 11 Phase 3 Radical engine PRs (`#608`–`#616`, `#619`, `#620`, plus `#603`, `#605`–`#607`, `#617`, `#618` at `xob0t/radical` `2e3f9cb4`) and all MRB port Phase 3 optimizations (`#24` at `xob0t/mrb-radical` `39f362e`: P9-BCG, P2 `pixel-tint-add` + `Level 8-5` wide fire lights, P7 crowd micro-cuts + `maximumDeltaTime = 0.06f`, and P10 `radical-first-use.txt`).

### 8.1 Combined Build & Staging Summary

| Parameter | Baseline (`8b7e6eac` + `60033d4`) | Combined Phase 3 (`2e3f9cb4` + `39f362e`) |
|---|---|---|
| ARMv7 VPK (`MRBR00001`) | `11.31 MiB` (`eboot.bin` `11.44 MiB`) | **`11.33 MiB`** (`eboot.bin` `11.42 MiB`: `.text` `10.49 MiB`, `.rodata` `13.46 MiB`, `.data+.bss` `1.06 MiB`) |
| `app0:shader-cache.bin` | `159` GXP blobs (`0.13 MiB`, `0` fail) | **`297` GXP blobs (`0.24 MiB`, `0` compile failures, `0` runtime misses)** |
| Staged slim data | `748.8 MiB`, pack `8415b994...` | Same pack `8415b994...` + `Data/radical-first-use.txt` (`9,403` entries / `48` scenes, `597.3 KiB`, SHA-256 `1d9428f0...`) |
| Run health (14 scenes) | `RESULT exit 0`, `0` misses, `0.0 MiB` spill | **`RESULT exit 0`, `0` shader misses, `0` shader warnings, `0.0 MiB` LPDDR spill, `0` audio hitches >5 ms** |

### 8.2 Full 14-Scene Before vs. After (`RADICAL_FIXED_DT=60`)

Exact same steady windows and `-mrb-play -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986 -mrb-story "<Scene>"` arguments as Section 3.1. **9 of 14 scenes are now completely locked at 60 fps (`frame_ms` p50 <= 16.71 ms, p90 <= 18.76 ms)** and **11 of 14 reach ~60 fps p50 (`59.8–60.0 fps`)**, up from 6/14 at baseline.

| Scene | fps p50 (B -> A) | 1% low (B -> A) | `frame_ms` p50 / p90 / p99 | `work_ms` p50 / p90 / p99 | `gpu_wait_ms` p50 / p90 / p99 | Est CPU (B -> A) | Draws (B -> A) | Load (B -> A) | CDRAM / Heap / Free / Spill | Spikes >33 ms (io / gw / cpu / oth) |
|---|---:|---:|---|---|---|---:|---:|---:|---|---|
| Menu | 60.0 -> **60.0** | 59.5 -> **59.5** | 16.68 / 16.72 / 16.74 | 16.50 / 16.54 / 16.57 | 12.17 / 12.55 / 12.71 | 5.95 -> **4.32** | 9 -> **8** | 9.64 -> **7.17 s** | 25.4 / 27.4 / 181 / 0.0 | 0 (0 / 0 / 0 / 0) |
| Level 1-1 | 60.0 -> **60.0** | 19.6 -> 11.4* | 16.68 / 16.74 / 26.16 | 16.49 / 16.55 / 25.95 | 9.06 / 10.09 / 10.67 | 9.03 -> **7.40** | 40 -> **38** | 10.27 -> **8.59 s** | 68.5 / 28.5 / 175 / 0.0 | 9 (0 / 0 / 9 / 0) |
| Level 5-2 | 6.7 -> **59.8** (`8.9x`) | 5.4 -> **23.2** | 16.71 / 33.39 / 33.44 | 16.51 / 33.19 / 33.24 | 8.29 / 24.66 / 26.07 | 14.25 -> **9.17** | 175 -> **57** | 11.52 -> **8.14 s** | 62.7 / 30.0 / 177 / 0.0 | 268 (0 / 260 / 8 / 0) |
| Level 2-2 | 20.0 -> **56.0** (`2.8x`) | 9.5 -> **9.6** | 17.87 / 33.31 / 47.88 | 17.67 / 33.10 / 47.65 | 0.90 / 14.99 / 20.23 | 18.76 -> **16.25** | 157 -> **90** | 10.32 -> **8.23 s** | 73.8 / 40.5 / 175 / 0.0 | 191 (0 / 140 / 51 / 0) |
| Level 7-3 | 7.5 -> **20.0** (`2.7x`) | 6.7 -> **14.6** | 50.05 / 50.16 / 66.78 | 49.85 / 49.95 / 66.58 | 40.16 / 41.85 / 57.92 | 16.76 -> **9.80** | 390 -> **107** | 9.01 -> **7.41 s** | 64.0 / 35.2 / 177 / 0.0 | 599 (0 / 596 / 2 / 1) |
| Level 8-1 | 59.9 -> **60.0** | 18.5 -> **20.8** | 16.68 / **16.78** / 35.79 | 16.48 / 16.58 / 35.58 | 5.64 / 7.54 / 8.71 | 12.58 -> **10.69** | 87 -> **66** | 11.42 -> **8.65 s** | 67.1 / 34.1 / 177 / 0.0 | 10 (0 / 0 / 9 / 1) |
| Level 8-5 | 15.0 -> **60.0** (`4.0x`) | 12.0 -> **29.9** | 16.68 / **17.90** / **33.40** | 16.48 / 17.67 / 33.20 | 4.11 / 5.82 / 21.39 | 17.89 -> **12.48** | 464 -> **119** | 8.61 -> 8.95 s | 68.2 / 36.6 / 175 / 0.0 | 40 (0 / 40 / 0 / 0) |
| Level 5-5 | 20.0 -> **47.2** (`2.4x`) | 11.6 -> **18.4** | 21.20 / 33.36 / 36.05 | 21.00 / 33.14 / 35.85 | 1.06 / 13.18 / 18.99 | 25.31 -> **19.33** | 151 -> **75** | 8.11 -> 8.30 s | 72.5 / 34.6 / 173 / 0.0 | 176 (0 / 166 / 10 / 0) |
| Level 8-3 | 50.1 -> **60.0** | 13.4 -> **17.0** | 16.68 / **16.80** / 34.21 | 16.48 / 16.60 / 33.98 | 3.27 / 8.25 / 10.66 | 19.68 -> **12.88** | 62 -> **61** | 8.63 -> **7.02 s** | 64.5 / 35.3 / 176 / 0.0 | 12 (0 / 0 / 11 / 1) |
| Survival 6 | 20.0 -> **59.9** (`3.0x`) | 11.0 -> **11.3** | 16.69 / 33.37 / 37.74 | 16.50 / 33.17 / 37.47 | 6.89 / 21.80 / 24.65 | 11.97 -> **10.32** | 108 -> **74** | 8.80 -> **8.60 s** | 69.1 / 37.5 / 175 / 0.0 | 118 (0 / 105 / 13 / 0) |
| Level 4-3 | 60.0 -> **60.0** | 21.9 -> **41.5** | 16.68 / 16.79 / **18.29** | 16.47 / 16.58 / 18.07 | 8.15 / 9.46 / 10.85 | 14.07 -> **8.33** | 41 -> **40** | 9.12 -> **8.29 s** | 64.0 / 34.5 / 177 / 0.0 | 1 (0 / 0 / 0 / 1) |
| Level 3-2 | 15.0 -> **59.8** (`4.0x`) | 15.0 -> 14.3* | 16.71 / **18.76** / 39.03 | 16.52 / 18.53 / 38.84 | 0.08 / 1.45 / 8.25 | 19.75 -> **16.13** | 110 -> **68** | 8.70 -> **7.00 s** | 69.5 / 27.0 / 177 / 0.0 | 41 (0 / 17 / 24 / 0) |
| Level 5-3 | 60.0 -> **60.0** | 10.6 -> **22.8** | 16.68 / 16.75 / **18.14** | 16.49 / 16.56 / 17.95 | 8.86 / 10.30 / 12.08 | 11.89 -> **7.60** | 46 -> **45** | 7.99 -> **7.32 s** | 69.8 / 31.8 / 171 / 0.0 | 3 (0 / 0 / 3 / 0) |
| Level 6-1 | 59.8 -> **60.0** | 12.3 -> **30.0** | 16.68 / **16.74** / **18.59** | 16.49 / 16.55 / 18.40 | 9.13 / 10.76 / 11.13 | 8.87 -> **7.32** | 41 -> **38** | 10.32 -> **9.85 s** | 62.0 / 31.3 / 176 / 0.0 | 2 (0 / 0 / 2 / 0) |

*Highlights & footnotes:*
- **Headline 60 fps unlocks:** `Level 8-5` (`15.0 -> 60.0 fps`, `p90 83.44 -> 17.90 ms`, worst frame in 500f boss fight `33.5 ms`!), `Level 3-2` (`15.0 -> 59.8 fps`, `p90 66.76 -> 18.76 ms`, locked `60.0 fps` across all 600 frames `f604–1199`), `Level 8-3` (`50.1 -> 60.0 fps`, `p90 23.99 -> 16.80 ms`, CPU `-6.80 ms/f`), `Level 8-1` (`p90 33.36 -> 16.78 ms`, `0` gpu-wait spikes >33 ms), `Level 6-1` (`p90 33.39 -> 16.74 ms`, all `278` baseline gpu-wait spikes eliminated), and `Level 4-3` (`1% low 21.9 -> 41.5 fps`, only `1` frame > `20.5 ms` in 700 frames).
- **100% of audio hitches eliminated (`#610`):** Across all 14 scenes, main-thread `au_main_ms` hitches >5 ms dropped from `12–41` per level (up to `126.6 ms`) to **`0` (`max 0.0–1.3 ms`)**. `20–72` first-play clips per level (`1.1–7.4 MiB` RAM) decoded on the worker thread with `21.3 ms` p50 start delay (`0` dry grains in 10/14 scenes, `1` dry grain of `0.3 ms` in 4/14).
- **GXM `ds=-S` ForceStore waste eliminated (`#608`) + neutral BCG skipped (`#24`):** Every non-Delirium level now submits `1` GXM scene/frame straight to `backbuffer 960x544+DS` (`1–2` scenes keeping depth/stencil vs `771–2,006` dropping it, `0` draws testing what was dropped).
- **`texture-subst` SHA-256 & read time (`#611`):** Main-thread SHA-256 dropped from `1,006–1,270 ms` to **`0–1 ms`** across all 14 scenes, and main-thread reading dropped `3.2–4.2x` (`5,882–8,066 ms -> 1,515–2,490 ms`).
- **`*` Remaining rare 1% low spikes on 60 fps scenes:** `frames.py` computes `1% low` as `1000 / mean(worst 1% frames)`. With audio hitches gone, every remaining rare hitch (`Level 1-1` `f1049` `Fiole1` `325.5 ms` + `Level1_Lab3` `52.3 ms` even though `p99` improved `29.95 -> 26.16 ms`; `Level 3-2` `f419` `VoitureReflets` `76.5 ms` + `f432` `Level3_TERRAIN_06/03` `59.6 ms`) is a first-time sprite/environment upload that missed `scene prewarm` because `scene prewarm` filled its `64 MiB` CDRAM cap with `220–235` unselected-fighter/unused textures (`47.5–49.4 MiB` `prewarm_NEVER_drawn`). That also accounts for the `+3.4–12.3 MiB` peak CDRAM vs baseline (`62.0–73.8 MiB`, still `0.0 MiB` LPDDR spill and `171–181 MiB` free user RAM).

### 8.3 Real-Time Stepping Verification (No `RADICAL_FIXED_DT`)

Re-run without `RADICAL_FIXED_DT` matching Section 3.4. Together, `#612`–`#616`/`#619`–`#620` and `#24`'s `Time.maximumDeltaTime = 0.06f` completely break the FixedUpdate catch-up spiral:

| Scene | Window | fps p50 (B -> A) | 1% low | `frame_ms` p50 / p90 / p99 | `gpu_wait_ms` p50 | Est CPU (B -> A) | `fixed_steps` mean / max (B -> A) | Audio >5 ms |
|---|---|---:|---:|---|---:|---:|---:|---:|
| Level 5-5 | 1435–2099 (Sec 3.4) | 14.0 -> **47.4** (`3.4x`) | 8.1 | 21.08 / 33.27 / 53.94 | 0.03 | 71.10 -> **19.82** | 3.95 / 15 -> **1.19 / 3** | 0 (max 0.6 ms) |
| Level 5-5 | 1600–2199 (arena) | — -> **41.5** | 8.1 | 24.10 / 33.85 / 56.08 | 0.03 | — -> **20.59** | — -> **1.30 / 3** | 0 (max 0.6 ms) |
| Level 2-2 | 250–897 (Sec 3.4) | 20.0 -> **53.8** (`2.7x`) | 9.7 | 18.58 / 32.13 / 49.97 | 0.03 | 35.63 -> **17.33** | 2.56 / 8 -> **1.07 / 3** | 0 (max 1.8 ms) |
| Level 2-2 | 400–1199 (steady) | — -> **50.8** | 9.8 | 19.69 / 31.88 / 49.97 | 0.03 | — -> **18.71** | — -> **1.10 / 3** | 0 (max 1.8 ms) |
| Level 8-3 | 411–1049 (Sec 3.4) | 52.0 -> **59.8** | 13.1 | 16.73 / 25.59 / 52.17 | 0.04 | 18.96 -> **15.27** | 1.09 / 9 -> **0.95 / 3** | 0 (max 0.7 ms) |
| Level 8-3 | 500–1199 (steady) | — -> **59.8** | 13.7 | 16.72 / 25.59 / 47.24 | 0.03 | — -> **15.34** | — -> **0.95 / 3** | 0 (max 0.7 ms) |
| Level 3-2 | 304–1199 (steady) | (15.0*) -> **59.9** | 14.9 | **16.69 / 18.24 / 26.15** | 0.53 | (19.75*) -> **15.73** | — -> **0.87 / 3** | 0 (max 0.3 ms) |

*(For `Level 3-2`, `*` denotes the `FIXED_DT=60` baseline since it was not run in Section 3.4.)*

### 8.4 Deep Profiling of Every Remaining Sub-60 fps Scene

Five of the 14 scenes still exceed the locked-60 threshold (`frame_ms` p50 > `17.5 ms` or p90 > `22.0 ms`): **`Level 7-3`**, **`Level 5-5`**, **`Level 2-2`**, **`Level 5-2`**, and **`Survival 6`**. Each was profiled on real hardware with `RADICAL_PROFILE=1 RADICAL_PROFILE_ICALLS=0`, `RADICAL_GPU_PROFILE=gpu` (50 synced frames in the exact Section 3.3 window), and `RADICAL_VITA_GPU_MHZ=222` vs `166` (CPU pinned at `444 MHz`, crossbar `166 MHz`, bus `222 MHz`).

#### `Level 7-3` Deep Profile (100% Pure GPU-Bound)
- **CPU (`RADICAL_PROFILE=1`, f400–980):** `19.74 -> 11.29 ms/f` (`-8.45 ms/f`, `-42.8%`; `render: scene_sprites` `7.39 -> 4.16`, `Canvases` `2.60 -> 1.82`, `Other C#` `4.95 -> 1.67`, `I/O + Upload` `1.74 -> 0.71`). **`+5.38 ms/f` of 60 fps CPU headroom.**
- **Hardware SGX543 (`RADICAL_GPU_PROFILE=gpu`, f440–489):** **`132.90 -> 52.50 ms/f`** (`p50 52.47`, `p90 52.84`, `max 53.09 ms`; `-80.40 ms/f` / `-60.5%`, `2.53x` faster). Single pass straight to `backbuffer 960x544+DS | ds=--`, `101.0` draws (`357 -> 101`), `1,890.7` tris (`4,631 -> 1,891`), `0.00 ms` PostProcess.
- **GPU Clock A/B (f400–690, 222 vs 166 MHz):** `frame_ms` mean `51.48 -> 68.51 ms` (**`1.331x`**, matching theoretical `222/166 = 1.337x`), `p50 50.05 -> 66.74 ms`, `gpu_wait p50 40.83 -> 57.36 ms`, Est CPU flat (`9.15 -> 9.17 ms`).
- **Budget gap to 16.67 ms:** **`+35.83 ms` GPU / `0 ms` CPU.** Cause: `#620` intentionally keeps localized spotlights/point lights on large (`> 5x5`) background quads in scissored ForwardAdd (`kOnePassSmallExtent = 2.5f`), and `Level 7-3`'s underground pit boss arena casts dozens of overlapping medium-range overhead/perimeter lights across the large floor and wall quads (`~60–70` large ForwardAdd passes/frame).

#### `Level 5-5` Deep Profile (Dual-Bound: GPU Primary in Arena + Crowd CPU Secondary)
- **CPU (`RADICAL_PROFILE=1`, f1600–2180):** `27.91 -> 19.84 ms/f` (`-8.07 ms/f`, `-28.9%`; `Physics2D` `6.21 -> 4.07` with `sync (structural)` cut `2.32 -> 0.44 ms/f`, `Enemy C#` `8.28 -> 6.25` across `32.7` enemies/f, `render: scene_sprites` `3.76 -> 2.92`, `Canvases` `2.27 -> 1.72`, `Other C#` `2.21 -> 1.56`, `I/O + Upload` `1.62 -> 0.45`).
- **Hardware SGX543 (`RADICAL_GPU_PROFILE=gpu`, f1840–1889):** **`50.63 -> 25.77 ms/f`** (`p50 25.39`, `p90 27.48`, `max 27.61 ms`; `-24.86 ms/f` / `-49.1%`). Single pass straight to `backbuffer 960x544+DS | ds=--`, `77.9` draws (`153 -> 78`), `1,681.1` tris (`3,841 -> 1,681`), `0.00 ms` PostProcess.
- **GPU Clock A/B (f1800–2090, 222 vs 166 MHz):** `frame_ms` mean `25.68 -> 33.94 ms` (**`1.322x`**), `p50 26.67 -> 33.37 ms`, `gpu_wait p50 4.15 -> 13.31 ms` (`+9.16 ms`), Est CPU flat (`19.92 -> 19.84 ms`).
- **Budget gap to 16.67 ms:** **`+9.10 ms` GPU + `+3.17 ms` CPU** (arena phase `f1800–2199`; corridor + early crowd `f1400–1699` is already `60.0 fps`). Causes: (1) arena spotlights sweeping over the large (`> 5x5`) arena floor/crowd backdrop quads in ForwardAdd (`+9.1 ms` GPU); (2) `32.7` active `Enemy` ticks (`6.25 ms/f`) + `88.1` `Linecast` queries/f driving `Physics2D` (`4.07 ms/f`, incl. `1.11 ms` `dispatch` + `1.26 ms` query `sync` overhead) — P7e (idle/off-screen crowd throttling) has not yet been applied.

#### `Level 2-2` Deep Profile (Dual-Bound: Stacked Delirium Post-FX GPU + Crowd CPU)
- **CPU (`RADICAL_PROFILE=1`, f400–1180):** `20.72 -> 18.60 ms/f` (`-2.12 ms/f`; `render: scene_sprites` `4.53 -> 4.31`, `Enemy C#` `2.76 -> 2.45` across `10.9` enemies/f, `Physics2D` `2.38 -> 2.41` with `29.7` queries/f, `Canvases` `2.57 -> 2.30`, `Other C#` `2.74 -> 2.24`, `render: image_effects` `0.68`, `I/O + Upload` `1.80 -> 0.85`). Peaks at `19.30 ms/f` Est CPU in `f800–1090`.
- **Hardware SGX543 (`RADICAL_GPU_PROFILE=gpu`, f550–599):** **`56.20 -> 23.29 ms/f`** (`p50 23.23`, `p90 23.83`, `max 24.25 ms`; `-32.91 ms/f` / `-58.6%`). Crucially, the lit **`Main Camera` pass dropped `52.42 -> 12.23 ms/f` (`-40.19 ms/f`, `4.29x` faster!)** (`89.8` dr, `3,710` tris, `ds=--`, well under `16.67 ms`!). The remaining **`11.07 ms/f`** is three stacked full-resolution `960x544` Delirium post-FX passes (`2 x 2.83 ms` on `RT 960x540 RGBA8` + `5.41 ms` to `backbuffer 960x544+DS`, all `ds=--`; now active since `#22` implemented MRB's full Delirium shaders).
- **GPU Clock A/B (222 vs 166 MHz):** Overall `f400–1090`: mean `22.14 -> 27.41 ms` (`1.238x`), CPU flat (`15.74 -> 15.71 ms`). In the Delirium+lights window `f500–799`, CPU is under budget (`14.87 ms`) while `frame_ms` scales `16.74 -> 33.33 ms` p50 (`23.13 -> 29.20 ms` mean, `1.262x`). In the late crowd window `f800–1090`, CPU takes over at 222 MHz (`19.30 ms`, `gpu_wait 0.03 ms`) before GPU overtakes again at 166 MHz (`gpu_wait 11.15 ms`, `22.99 -> 29.24 ms` mean, `1.272x`).
- **Budget gap to 16.67 ms:** **`+6.62 ms` GPU during stacked Delirium post-FX (`0 ms` for `Main Camera` alone at `12.23 ms`) + `+1.93 ms` CPU avg (`+2.63 ms` in `f800–1090`).**

#### `Level 5-2` Deep Profile (100% Pure GPU-Bound — Down 6.1x, Borderline 60 fps)
- **CPU (`RADICAL_PROFILE=1`, f500–1180):** `15.90 -> 10.23 ms/f` (`-5.67 ms/f`; `Sprites` `3.76 -> 2.38`, `Canvases` `2.54 -> 2.01`, `Other C#` `4.44 -> 2.36`, `I/O + Upload` `0.98 -> 0.44`). **`+6.44 ms/f` of 60 fps CPU headroom.**
- **Hardware SGX543 (`RADICAL_GPU_PROFILE=gpu`, f540–589):** **`147.01 -> 23.98 ms/f`** (`p50 22.12`, `p90 26.42`, `max 26.53 ms`; **`-123.03 ms/f` / `-83.7%`, `6.13x` faster GPU!**). Single pass straight to `backbuffer 960x544+DS | ds=--`, `58.0` draws (`180 -> 58`), `774.1` tris (`7,685 -> 774`), `0.00 ms` PostProcess.
- **GPU Clock A/B (f500–740, 222 vs 166 MHz):** `frame_ms` mean `22.57 -> 29.91 ms` (**`1.325x`**), `p50 16.70 -> 33.36 ms`, `gpu_wait p50 7.65 -> 23.45 ms`, Est CPU flat (`9.35 -> 9.42 ms`).
- **Budget gap to 16.67 ms:** **`+7.31 ms` GPU mean (`+5.45 ms` p50) / `0 ms` CPU.** Triple-buffering lets `~60%` of frames pace at `16.70 ms` (`59.8 fps` p50) while `~40%` spill into the `33.39 ms` bucket. Cause: `24` `RotatingSpot` lights sweeping across the large (`> 5x5`) nightclub background quads in scissored ForwardAdd.

#### `Survival 6` Deep Profile (100% Pure GPU-Bound — Borderline 60 fps)
- **CPU (`RADICAL_PROFILE=1`, f600–1180):** `13.01 -> 12.43 ms/f` (`-0.58 ms/f`; `Sprites` `1.99 -> 2.06`, `Particles` `1.22 -> 1.72`, `Canvases` `2.36 -> 2.06`, `I/O + Upload` `1.33 -> 0.70`). **`+4.24 ms/f` of 60 fps CPU headroom.**
- **Hardware SGX543 (`RADICAL_GPU_PROFILE=gpu`, f640–689):** **`21.09 ms/f`** (`p50 22.73`, `p90 23.09`, `max 32.99 ms`). Single pass straight to `backbuffer 960x544+DS | ds=--`, `70.3` draws (`108 -> 70`), `2,836.5` tris (`3,400 -> 2,837`), `0.00 ms` PostProcess.
- **GPU Clock A/B (f600–890, 222 vs 166 MHz):** `frame_ms` mean `19.89 -> 26.14 ms` (**`1.314x`**), `p50 16.69 -> 33.30 ms`, `gpu_wait p50 7.36 -> 15.92 ms`, Est CPU flat (`9.28 -> 9.26 ms`).
- **Budget gap to 16.67 ms:** **`+4.42 ms` GPU mean (`+6.06 ms` p50) / `0 ms` CPU.** Cause: outdoor arena spotlights over large (`> 5x5`) floor/wall quads in scissored ForwardAdd plus rain/smoke particle overdraw (`2,837` tris).

#### Summary Tables for All 5 Remaining Sub-60 Scenes

**CPU Subsystem Breakdown (`RADICAL_PROFILE=1 RADICAL_PROFILE_ICALLS=0`, self-time ms/f):**

| Scene | Work | Present | CPU excl. present (B -> A) | Sprites | Particles | Physics2D | Enemy C# | Canvases | Animators | Other C# | I/O + Upload |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Level 7-3 | 51.30 | 40.01 | 19.74 -> **11.29** (`-8.45`) | 4.16 | 0.06 | 0.82 | 0.20 | 1.82 | 0.50 | 1.67 | 0.71 |
| Level 5-5 | 23.63 | 3.79 | 27.91 -> **19.84** (`-8.07`) | 2.92 | 0.08 | 4.07 | 6.25 | 1.72 | 1.22 | 1.56 | 0.45 |
| Level 2-2 | 21.73 | 3.14 | 20.72 -> **18.60** (`-2.12`) | 4.31 | 0.41 | 2.41 | 2.45 | 2.30 | 0.93 | 2.24 | 0.85 |
| Level 5-2 | 23.02 | 12.79 | 15.90 -> **10.23** (`-5.67`) | 2.38 | 0.23 | 0.73 | 0.25 | 2.01 | 0.59 | 2.36 | 0.44 |
| Survival 6 | 20.43 | 8.00 | 13.01 -> **12.43** (`-0.58`) | 2.06 | 1.72 | 1.13 | 0.57 | 2.06 | 0.65 | 1.98 | 0.70 |

**Hardware SGX543 Per-Pass Timing (`RADICAL_GPU_PROFILE=gpu`, 50f) & 222 vs. 166 MHz GPU Clock A/B:**

| Scene | HW GPU Before -> After (`ms/f`) | Pass Breakdown (`ds=--` everywhere) | 222 vs 166 mean (`ratio`) | Gap to `16.67 ms` (GPU / CPU) | Primary Remaining Bottleneck |
|---|---:|---|---:|---|---|
| **Level 7-3** | 132.90 -> **52.50** (`-60.5%`) | 1 sc: `52.50` Main (`101` dr, `1,891` tris) | 51.48 -> 68.51 (**1.331x**) | **`+35.83 ms` GPU** / `0 ms` CPU | Pure GPU: overlapping medium-range lights on large (`>5x5`) arena quads in ForwardAdd |
| **Level 5-5** | 50.63 -> **25.77** (`-49.1%`) | 1 sc: `25.77` Main (`78` dr, `1,681` tris) | 25.68 -> 33.94 (**1.322x**) | **`+9.10 ms` GPU + `+3.17 ms` CPU** | Dual-bound: arena spotlights on large floor quads + `32.7` enemies (`6.25 ms` C# + `4.07 ms` Physics2D) |
| **Level 2-2** | 56.20 -> **23.29** (`-58.6%`) | 4 sc: **`12.23` Main** (`90` dr, `3,710` tris) + **`11.07` PostProcess** (3 full-res passes) | 22.14 -> 27.41 (**1.238x**) | **`+6.62 ms` GPU + `+1.93 ms` CPU** | Dual-bound: stacked full-res `960x544` Delirium post-FX (`11.07 ms`) + late-room crowd CPU (`19.30 ms` in `f800–1090`) |
| **Level 5-2** | 147.01 -> **23.98** (`-83.7%`) | 1 sc: `23.98` Main (`58` dr, `774` tris) | 22.57 -> 29.91 (**1.325x**) | **`+7.31 ms` GPU** / `0 ms` CPU | Pure GPU (borderline 60): `24` rotating spotlights on large nightclub quads in ForwardAdd |
| **Survival 6** | (27.15 PC) -> **21.09** | 1 sc: `21.09` Main (`70` dr, `2,837` tris) | 19.89 -> 26.14 (**1.314x**) | **`+4.42 ms` GPU** / `0 ms` CPU | Pure GPU (borderline 60): arena spotlights on large quads in ForwardAdd + rain/smoke overdraw |

### 8.5 Visual Parity Spot-Checks & Follow-Ups

Eight real-hardware `RADICAL_RENDER_SHOT` frames were captured on the combined build across key lit, combat, and post-FX scenes and visually inspected:
- **7 of 8 scenes render with crisp visual parity and zero lighting, particle, HUD, or post-FX regressions:**
  - `Level 5-2` (f600): rotating purple/magenta nightclub spotlights, chandelier glow, neon sign, blood/particles, HUD — zero scissor seams despite the `6.13x` GPU cut.
  - `Level 2-2` (f600): alarm lighting, fire/smoke particles, Delirium lens distortion/chromatic blur, crowd combat, HUD — zero artifacts despite the `4.29x` `Main Camera` GPU cut.
  - `Level 7-3` (f500): underground pit boss arena, warm arena lighting, red banners, gallery crowd, HUD — zero lighting seams.
  - `Level 8-5` (f1100): Nekro throne, blue floor spotlight pool, rain, blood/combat, HUD — clean at locked `60.0 fps` (`4.0x` speedup).
  - `Level 5-5` (f1900): dark-blue arena, magenta rim highlights, boss chain swing, 12+ hooded crowd, HUD — zero palette/tint artifacts.
  - `Level 3-2` (f600): sunlit yard, chain-link fencing, puddles/snow, punks, HUD — clean at locked `59.8 fps` (`4.0x` speedup).
  - `Survival 6` (f700): Moscow riverfront night scene, lit cherry-blossom and leafy trees, CCCP blimp, streetlamps, rain, muzzle flash, wet asphalt, HUD — clean at `59.9 fps` p50.
- **Pre-existing `#20` shader bug spotted on `Level 5-3` (f450):** `radical/cg/colorful-wiggle.frag.cg` (unchanged since `60033d4`) swaps `_Params.xyz` — Unity's `Hidden/Colorful/Wiggle` passes `(frequency, amplitude, timer)` in `_Params.xyz`, whereas `colorful-wiggle.frag.cg` treats `_Params.x` as timer, `_Params.y` as frequency, and `_Params.z` (timer) as amplitude, causing a growing clamped UV border shift during `Level 5-3`'s Delirium wiggle. Scene rendering, grayscale, sprites, and HUD inside the viewport are otherwise clean at locked `60.0 fps`.

**Follow-ups:**
1. Fix `_Params` component mapping (`frequency = _Params.x`, `amplitude = _Params.y`, `timer = _Params.z`) in `radical/cg/colorful-wiggle.frag.cg` (pre-existing `#20` bug caught on `Level 5-3`).
2. Bump `texture_subst` API `2 -> 3` in `scripts/locate.py` so `scripts/vita/stage_data.py` runs directly against `xob0t/radical` `main` (`#618`).
3. Close the remaining 5 sub-60 scenes from Section 8.4: large-quad ForwardAdd GPU cost (`Level 7-3` `+35.83 ms`, `Level 5-5` `+9.10 ms`, `Level 5-2` `+7.31 ms`, `Survival 6` `+4.42 ms`), stacked full-res Delirium post-FX (`Level 2-2` `11.07 ms` across 3 passes), and crowd CPU (`Level 5-5` `+3.17 ms`, `Level 2-2` `+1.93–2.63 ms`, P7e).
4. Optional remaining boss spot-checks (`Level 1-3`, `Level 2-3`, `Level 3-4`, `Level 4-4`, `Level 6-3`, `Level 8-4`, `Survival 0`) were deferred from this sweep to keep shared console hardware free and can run in the next verification pass.

---

## 9. Reproducing These Measurements

Run on a real PS Vita console under Radical's per-console lock (`--screen off` default, sandboxed saves, no `vitacompanion screenshot`):

```sh
# 1. Build fresh ARMv7 VPK with precompiled GXP shaders
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection --precompile-shaders

# 2. Unprofiled active-play baseline for one scene (replace <Scene> and <Frames>)
python -I <radical>/tools/vita-console/run.py --host <host> game \
    --vpk <vpk> --out work/vita/perf --frames <Frames> --seconds 360 --deploy auto --clear-saves \
    --env RADICAL_FIXED_DT=60 \
    --arg=-mrb-play --arg=-mrb-play-out --arg=ux0:data/radical-game/MRBR00001/mrb-play \
    --arg=-mrb-bot --arg=-mrb-god --arg=-mrb-skip --arg=-mrb-seed --arg=1986 \
    --arg=-mrb-story "--arg=<Scene>"

# 3. CPU subsystem breakdown (add RADICAL_PROFILE=1, disable per-icall overhead)
#    --env RADICAL_PROFILE=1 --env RADICAL_PROFILE_ICALLS=0 --env RADICAL_PROFILE_WINDOW=<lo>-<hi>

# 4. GPU-clock A/B (run back-to-back with --deploy none)
#    --env RADICAL_VITA_GPU_MHZ=222   vs   --env RADICAL_VITA_GPU_MHZ=166

# 5. Hardware SGX543 per-pass timing (50 steady frames)
#    --env RADICAL_GPU_PROFILE=gpu --env RADICAL_GPU_PROFILE_WINDOW=<lo>-<hi>

# 6. Summarize frames.tsv
python -I <radical>/tools/frames.py work/vita/perf/<run>/frames.tsv <lo>-<hi>

# 7. Capture the Vita supplements below to regenerate the base list. Then apply section 12.
# Add --reuse if the eight PC traces already match this player and these routes.
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I tools/first_use_list.py --out work/base.txt --device-traces work/vita-level-2-2/first-use-trace.tsv \
    work/vita-level-7-3/first-use-trace.tsv \
    work/vita-level-5-2/first-use-trace.tsv \
    work/vita-level-5-5/first-use-trace.tsv \
    work/vita-level-1-1/first-use-trace.tsv \
    work/vita-survival-6/first-use-trace.tsv \
    work/vita-level-3-2/first-use-trace.tsv \
    work/vita-level-8-3/first-use-trace.tsv
```

### Vita first-use supplements

The PC routes alone miss the first Berserk blit and mark some textures as already uploaded during scene load. The Vita defers those uploads under its memory budget. Merging a device trace lets the loader retain the bytes that gameplay will need.

For each capture start with the original eight-route list from `05b18d5` (9,403 entries). An updated list can mask first uses. Capture a separate Vita `RADICAL_FIRST_USE_TRACE` for each scene with `RADICAL_FIXED_DT=60` and `-mrb-play -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986 -mrb-story "<scene>"`.

| Scene | Frames | What the route exercises |
|---|---:|---|
| Level 2-2 | 1200 | First Berserk blit |
| Level 7-3 | 1000 | Arena attacks and blood effects |
| Level 5-2 | 1200 | Ground punches and reflections |
| Level 5-5 | 2200 | Crowd and boss attacks |
| Level 1-1 | 1200 | HUD and first fight |
| Survival 6 | 1200 | Explosion and spawned effects |
| Level 3-2 | 1200 | HUD, scrolling scenery and reflections |
| Level 8-3 | 1200 | HUD and enemy sprites |

The original captures after Level 2-2 used a test build of Radical at `c0d9d49a` with a local raw readback patch and `RADICAL_SPRITE_SPOT_SCISSOR=1`. Regeneration needs neither the patch nor the switch. The list contains no switch-specific shader variants.

Preserve the two trace headers and only the rows with phase `run` and the exact scene name. Keep every column, the original row order and the directory names shown above. Leave raw data under `work/`. The merge clears the load-only flag only for textures used after loading.

Measure load time, free memory and gameplay stalls without tracing or taking screenshots. Texture reads can overlap the upload timer. The trace's `ms` already includes `io_ms`. For these gameplay uploads the trace frame number is one ahead of the timing log. For example, frame 531 in the trace corresponds to row 530 of `frames.tsv`.

## 10. Vita sprite spotlight clipping

The MRB Vita pack sets `RADICAL_SPRITE_SPOT_SCISSOR=1`. On eligible sprites the renderer limits the expensive spotlight color pass to a conservative rectangle around the cone. The implementation measured here still adds texture alpha across the original light footprint, even where the spotlight contributes no color. This costs extra draws. Section 11 covers the current defaults. Leave the normal light scissor enabled. Use `--env RADICAL_SPRITE_SPOT_SCISSOR=0` on a console or Vita3K run to restore the previous path. The PC player is unchanged.

The table compares off / on in one stock VPK built from Radical `894bb8af` and MRB `c854244`, before adding the pack setting. The first arm omitted the switch and the second set it in the run configuration. Both used the same 9,703-entry first-use list and 300-entry precompiled shader cache. The list supplied separately for the test matched `radical/vita/radical-first-use.txt` at `c854244` byte for byte.

| Level and inclusive frames | GPU ms | Frame ms | CPU ms excluding GPU wait | GPU wait ms | Missed refreshes in window |
| --- | ---: | ---: | ---: | ---: | ---: |
| 7-3, 400-980 | 52.79 / 38.36 | 51.53 / 37.04 | 10.09 / 10.29 | 41.22 / 26.54 | 1213.5 / 709 |
| 5-2, 500-1180 | 23.94 / 18.97 | 23.16 / 18.19 | 9.23 / 9.20 | 13.71 / 8.78 | 264.5 / 61.5 |
| 6-2, 304-1199 | 32.28 / 23.00 | 31.52 / 22.40 | 11.68 / 11.62 | 19.62 / 10.55 | 797 / 307 |
| 5-5, 1600-2180 | 21.53 / 21.53 | 23.62 / 23.60 | 16.75 / 16.75 | 6.66 / 6.64 | 241.5 / 241 |

On one Vita at 444 MHz CPU and 222 MHz GPU, use separate processes with the screen off, sandboxed saves, `RADICAL_FIXED_DT=60` and `-mrb-play -mrb-play-out ux0:data/radical-game/MRBR00001/mrb-play -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986 -mrb-story "Level 7-3"`. Substitute the level and run 1,000, 1,200, 1,200 and 2,200 frames respectively. Collect `RADICAL_GPU_PROFILE=gpu` with `RADICAL_GPU_PROFILE_WINDOW` set to the range in the table. For the other columns use unprofiled off/on/on/off runs without captures. Average the two runs per mode, using `work_ms - gpu_wait_ms` for CPU work.

At frame 520 in 7-3 the draw count rose from 101 to 114, including 16 alpha replays and 13 clipped RGB draws. The scene remains GPU-limited. In 5-5 no replay was active and draw counts matched throughout. The last off run included a 74.82 ms frame at 2019 with a 54.9 ms first texture upload. Minimum free user memory was unchanged in each pair (175, 173, 177 and 169 MiB). There were no mixer underruns. In the unprofiled runs, one on run in 6-2 logged a 0.52 ms audio output gap at frame 574 and one off run in 5-5 logged 0.24 ms at frame 1085.

For parity, repeat each level with `RADICAL_PHYSICS2D_EVENT_HASH=1` and `RADICAL_RENDER_SHOT` set to a comma-separated list of frames. Compare backbuffer RGB, `physics2d-hash` and `physics2d-delivered` in order. Check the replay log and draw counts as well. A switch that never activates can still pass the image comparison.

Separate checks matched all 29 RGB captures and 6,556 physics hash and delivery records across the four routes. Both modes logged the same existing `Enemy.Update` exception at frame 254 in 6-2. Stock backbuffer PNGs force opaque alpha. These measurements cover sampled gameplay on one device.

### Wider checks and raw hash differences

The first Vita comparisons also covered 2-2, 2-3, 3-1, 3-2, 4-1, 4-4, 6-3, the transition from 7-2 into 7-3 and Survival 2, 6, 7 and 8. Including the four timed starts, all 99 RGB pairs matched across 16 starts. The 20,000 frames matched on fixed steps, objects loaded, instantiations and audio play counts. No shader missed the cache. Both 2-2 runs logged the existing `Enemy.Update` exception at frame 225.

A PC model of the Vita clipping thresholds predicted the draw-count change on 19,999 of those frames. In Survival 7 at frame 1161 the device recorded 58 / 61 draws versus a predicted increase of two. A repeat recorded 58 / 60 and matched RGB at frames 1159-1163 and all 1,076 physics records. Absolute counts can also differ across platforms. In 6-2 the PC had one extra draw in both modes on 31 of 896 measured frames. Restricting the comparison to the other 865 gave 32.27 / 23.01 ms GPU time.

Per-step event and callback counts matched, but 660 of 20,777 raw physics and delivery log records differed. These hashes include object IDs. The three affected starts were checked separately.

- In the 7-2 transition, 99 of 1,019 records differed from step 953, including the final hashes. Repeats reproduced each setting. With `RADICAL_AUDIO_LOG=1` and `RADICAL_AUDIO_STARTS=1`, all 47 logged `Play` calls matched by clip and order. Four source choices differed. With clipping off, 17 mixer blocks separated the last Walk from Stab at frame 1100 and Stab reused Walk's source. With clipping on, 12 blocks separated them and Stab used a new source. The runs ended with 72 and 73 audio sources.
- In Survival 6, 423 of 1,124 records differed from step 769. Shot at frame 695 reused a source after 56 blocks off and needed a new one after 52 blocks on. Final counts were 55 and 56.
- In 2-2, 138 of 1,791 records differed on the first pair. The first differing step was 389, before the first draw-count change at frame 543. The repeated off run matched both on runs. In a PC control, shifting two mixer blocks across Walk at frame 311 reproduced the source choices for that request and for PunchWiff at frame 365. The extra allocation shifted subsequent IDs until the other run caught up at frame 523. After that adjustment all 24,758 PC records matched, including three shifted IDs in the hashes and one in the unhashed queue data. A shared piecewise ID mapping reproduced all 2,685 logged hashes and three final hashes per Vita run.

For the transition and Survival 6, paired PC controls held rendering and gameplay fixed and advanced the PC null audio mixer using the faster Vita run's recorded frame durations in the relevant window. Moving one 1,024-sample mixer block across the play request changed whether a source was allocated. Accounting for that one allocation matched all 5,585 transition and 8,037 Survival 6 PC pair, queued event and delivery records, including contact data. Constant offsets for persistent and runtime IDs reproduced every logged step hash and all three final hashes per Vita run. The transition control reused PunchWiff's source. A separate test using frame durations from both runs predicted the observed Walk reuse. The clock changes test sensitivity to allocation timing. They do not measure mixer latency, capture Vita contact data directly or establish identical mixing.

## 11. Vita sprite light grid and texture uploads

The Vita defaults use Radical [#649](https://github.com/xob0t/radical/pull/649) to skip redundant spotlight alpha passes on opaque targets, [#650](https://github.com/xob0t/radical/pull/650) to sample lighting on a 24-pixel grid for eligible large sprites, [#652](https://github.com/xob0t/radical/pull/652) to compute samples with NEON and [#648](https://github.com/xob0t/radical/pull/648) to reuse validated texture headers. The grid trades CPU time and some highlight detail for fewer GPU passes. [Vita settings and overrides](vita.md#repeat-it) describe how to disable each part. PC defaults, game code, textures and the first-use list are unchanged.

### Grid alone on physical hardware

Both arms had the two scissors and opaque optimization enabled. The table compares per-light rendering with the 24-pixel grid in a single test build before NEON and header reuse. Use the fixed-step setup and bot arguments in section 10, with 1,000 frames for 7-3, 2,200 for 5-5 and 1,200 for each other level. Set `RADICAL_GRID_NEON=0`, `RADICAL_TEXTURE_SUBST_REUSE_HEADER=0` and vary `RADICAL_SPRITE_LIGHT_GRID` between `0` and `24`. The test build's wide eligibility is part of the merged grid. Use fresh unprofiled processes without screenshots, traces or GPU profiling. CPU is work minus GPU wait. Each column shows the two-run mean off / on, with misses counted over the entire inclusive window.

| Level and frames | Frame ms | CPU ms | Wait ms | Missed refreshes |
| --- | ---: | ---: | ---: | ---: |
| 7-3, 400-980 | 33.77 / 16.74 | 10.12 / 12.49 | 23.44 / 4.04 | 595 / 2 |
| 7-2, 570-1180 | 33.11 / 16.96 | 9.08 / 11.16 | 23.80 / 5.57 | 601.5 / 10 |
| 5-2, 500-1180 | 17.60 / 16.70 | 9.25 / 11.06 | 8.14 / 5.42 | 37.5 / 0.5 |
| 5-5, 1600-2180 | 23.21 / 19.04 | 16.81 / 18.16 | 6.18 / 0.67 | 227 / 80.5 |
| 6-2, 304-1199 | 20.20 / 17.07 | 11.53 / 12.25 | 8.45 / 4.60 | 189 / 21 |

Four levels used off/on/on/off. On 7-3 the off controls came from off/16/16/off, followed by 24/16/24. In that last sequence CPU time was 12.50 / 15.44 / 12.48 ms. The coarser spacing leaves more CPU time for gameplay. The grid still leaves 5-5 CPU-limited. The 6-2 exception at frame 254 persisted in both modes. No mixer underruns occurred in these runs. Some voices still started over 500 ms late. The second 7-3 run at 24 had a 2.42 ms output gap.

### Image and gameplay checks

Separate captures matched all 6,800 path-keyed state rows, per-step counts and 71 full 960x544 alpha planes. Mean absolute RGB error in the five starts was below 0.70 on a 0-255 scale for every sampled frame. Two additional checks show why the mean alone is insufficient. In 2-3 frame 845 a red lamp brightened from 107 to 255 in the red channel at (284, 33). In 6-3 frame 612 a bright edge dimmed from 245 to 165 at (955, 213). Both starts matched all 2,400 state rows combined and both alpha planes. Use `--env RADICAL_SPRITE_LIGHT_GRID=0` to preserve per-light highlights.

Raw physics and delivery logs differed on 631 of 1,126 lines in 7-3 and 147 of 1,378 in 6-3. The other five starts matched directly. For each affected level a single PC contact and event stream with piecewise instance-ID offsets reproduced every logged Vita step and cumulative hash in both modes. The offsets are consistent with timing-dependent audio source allocation. These checks do not directly capture Vita contact payloads or establish identical audio.

### Separate component checks

- On 7-3, skipping redundant alpha passes reduced draws at frame 520 from 114 to 98 and mean frame time at 400-980 from 37.04 to 33.78 ms. Four starts matched 39 full RGBA pairs, 5,600 states and 6,556 physical physics records.
- On 5-5 at 1740-2150, enabling NEON alone with the grid at 24 reduced CPU from 19.87 to 18.86 ms, frame time from 20.13 to 19.12 ms and misses from 85 to 60. All ten sampled frames matched exactly. Rounding of lighting samples can still vary by a channel unit.
- On the bound texture pack, header reuse cut reads taking at least 5 ms from 62 to 2 across four traced starts. Separate unprofiled trials reduced Survival 6 frame 444 from 113.47 to 36.04 ms and 3-2 frame 206 from 93.84 to 40.62 ms. All 44 RGBA pairs matched. The first Survival 6 pair differed on 423 of 1,124 physics lines with 55 versus 57 audio sources. A PC replay with two additional allocations reproduced the logged hashes. Both repeat arms matched the original off hashes.

The measurements used per-run overrides in separate test packages. They do not measure the combined defaults in a newly built VPK. Offline packaging on Radical `3386b3ee` verified 301 precompiled shaders, including the existing 300 and the grid fragment. The generated ARM code and shader cache match the corresponding test inputs. No extra CDRAM reservation or audio priming is enabled by this change.

## 12. Keeping first-use textures ready in Level 6-2

A texture can be read during scene prewarm and still be needed for the first visible draw in play. In 6-2 the original list marked seven such textures `LP`. The loader discarded their staged data at the end of the load. All seven uploads then coincided with missed refreshes. A PC capture without prewarm or a first-use list matched all 62 texture keys and first-draw frames in a separate Vita trace. The first-use trace numbers the draw one frame after the upload row in `frames.tsv`.

The supplement promotes 41 existing texture rows from `LP` to `L` and adds 15 packed textures (447,825 stored bytes). It skips any texture whose object appears in the scene's run-phase object trace. The broader variant changed object construction order and 499 of 2,004 raw PC physics records despite matching states. The conservative set covers the seven stalls and eight of ten textures first drawn at trace frame 207. It leaves the other two objects to be constructed during play.

The second pass lists eight HUD object reads (8,444 bytes) with flag `S`, including nested objects. This reads the serialized bytes ahead of use and leaves construction to the normal load.

### Reproduction

Run the [base list generator](#9-reproducing-these-measurements) with the previous traces as above, writing to `work/base.txt` with `--out`. Alternatively extract the LF list at MRB `0040110` (SHA-256 prefix `28240f39`). Use the same U2 player, PC assembly, texture manifest and locally staged slim data as the Vita build. Use separate empty work directories. As in section 10, start `Level 6-2` with the bot, god mode, skip and seed 1986 for 1,200 frames.

1. On the full PC data use `RADICAL_WINDOW=hidden`, `RADICAL_AUDIO=null`, `RADICAL_AUDIO_CLOCK=frames`, `RADICAL_FIXED_DT=60`, `RADICAL_FIXED_DISPLAY=960x544`, `RADICAL_SPRITE_ONEPASS_LIGHTS=1`, `RADICAL_MRB_WALL_CAST=1`, `RADICAL_FIRST_USE=none` and `RADICAL_SCENE_PREWARM=0`. Set `RADICAL_FIRST_USE_TRACE` to the absolute path of `work/draw.tsv`.
2. Run the first command below. For the second trace use normal prewarm on the locally staged data with its required texture pack. Keep the fixed simulation, use section 11's Vita lighting and header settings, point `RADICAL_FIRST_USE` at the absolute path of `work/tex.txt` and capture `work/objects.tsv`.
3. Run the second command. The tool keys textures and objects separately by file and path ID. It preserves existing ordering and appends the new entries within the selected scene. Repeating the same supplement gives identical output.

```sh
python -I tools/supplement_first_use.py --scene "Level 6-2" --manifest work/textures/pack/manifest.bin \
    --base work/base.txt --draws work/draw.tsv --out work/tex.txt
python -I tools/supplement_first_use.py --scene "Level 6-2" --manifest work/textures/pack/manifest.bin \
    --base work/base.txt --draws work/draw.tsv --objects work/objects.tsv --out radical/vita/radical-first-use.txt
```

### Measurements

In one test VPK, the original and texture-only lists ran in off/on/on/off order with the 24-pixel grid, NEON, extended geometry coverage, header reuse and block reservation enabled. The extra geometry and reservation switches were experimental. The list was the only input changed between arms. All timing runs used separate processes without captures or profiling. CPU excludes GPU wait.

| 6-2 frames | Original | Texture supplement |
| --- | ---: | ---: |
| Load at 123 | 7,855 ms | 7,508 ms |
| Total 123-1199 | 26,223 ms | 25,562 ms |
| Missed refreshes 130-1199 | 23 | 7 |
| Frame 206 | 199.36 ms | 85.48 ms |
| Mean frame 304-1199 | 16.83 ms | 16.68 ms |
| Mean CPU / wait 304-1199 | 12.93 / 3.67 ms | 12.60 / 3.86 ms |
| Missed refreshes 304-1199 | 8 | 0 |

Each of the seven uploads at 449, 499, 585, 643, 679, 721 and 825 fell from 43-66 ms to 16-19 ms on average. Reservation moved one CDRAM block allocation to load on the supplemented list only. Two later texture-only runs with reservation disabled still had zero missed refreshes from 304, though frame 585 took 39.2 ms. Load times varied. Minimum free user memory fell from 177 to 173 MiB and recovered to 177 by the end. The second original run had one 1.05 ms audio output gap at frame 810.

In a separate comparison with reservation disabled, adding the eight `S` rows reduced the total at 204-210 from 172.09 / 173.69 ms to 150.28 / 150.19 ms and missed refreshes from three to two in both runs. Frame 206 still took 68.49 / 58.75 ms. Both arms missed zero refreshes from 304. Load-inclusive totals at 123-1199 averaged 25.73 / 25.54 s. These runs were sequential, so the load-time difference is inconclusive. Minimum free user memory was 171 / 173 MiB with the object rows, ending at 173 / 177 MiB. Peak CDRAM and LPDDR usage stayed at 67.09 and 8 MiB respectively. No mixer underruns, runtime shader misses or texture spill occurred across the list trials.

Both hardware comparisons matched 22 full RGBA pairs, all 1,200 path states, 1,797 raw physics and delivery records and the per-frame workload, including object loads. The revised list read eight objects ahead and constructed none early. Both variants against the original on PC matched all 1,200 states, 2,004 physics records and 15 images per pair, with zero measured file I/O for those eight objects in the final trace. The existing `Enemy.Update` exception at frame 254 persists. PC also retained the same two unsupported Vorbis clip errors. The final list has 9,726 entries across 48 scenes (633,330 bytes LF, SHA-256 prefix `bbdf0b25`). Only Level 6-2 changes.

---

## 13. Full-Game Real-Hardware Benchmark (All 46 Playable Scenes, Real-Time Stepping)

The earlier 14-scene Phase 3 suite left 32 playable scenes unmeasured on real PS Vita hardware (including `Level 3-1`, `3-3`, `3-4`, `4-1`, `6-3`, `8-2`, and 9 of 10 Survival arenas) and used short 1,200-frame windows that could miss late-room dips. `scripts/vita/bench_full.py` runs all **46 playable scenes** (`Menu`, Prologue, Chapters 1–8 end-to-end via `-mrb-bot` / `-mrb-pilot`, and `Survival 0–9` for 3,600 frames each) across one or more PS Vita consoles under per-console locks (`--screen off`, sandboxed saves, **real-time stepping** without `RADICAL_FIXED_DT`).

To prevent localized drops from hiding behind a 60 fps level median, the analyzer computes a sliding **5-second wall-time worst window** (`worst_5s`) and splits sustained sub-60 gameplay (`p50 > 18 ms` or `>= 30%` frames > 18 ms inside the worst 5s window, or `mean < 56 fps`) from isolated single-frame upload/GC hitches.

### Reproduction

```sh
python -I scripts/vita/bench_full.py --hosts <host1>,<host2> --vpk <path/to/radical_vita_game.vpk> \
    --out work/vita-full-bench --resume
python -I scripts/vita/bench_full.py --out work/vita-full-bench --analyze-only
```

### Summary (`mrb-radical` `87c6062`, 444/222 MHz, Real-Time Stepping)

- **46 / 46 scenes completed** cleanly (`RESULT exit 0`, `0` shader misses, `0.0 MiB` LPDDR texture spill, max peak CDRAM `89.9 MiB`, min free kernel RAM `179.0 MiB`).
- **34 / 46 scenes sustain 60 fps** (`58.8–59.9 fps` mean, `60.0 fps` p50), including all 10 Survival arenas, Menu, Prologue, Chapter 1, `2-1`, `2-3`, `3-3`, `3-4`, `4-2`, `4-3`, `4-4`, `5-1..5-4`, `6-1`, `7-1`, `7-2`, `7-4`, `8-4`, and `8-6`.
- **11 genuine sustained sub-60 scenes** (plus `Level 3-2` steady at ~54.6 fps and a god-mode pilot-stall artifact in `Level 8-5` Stage 1):

| Scene | Group | Mode | Worst 5s FPS (frames) | Bound | Worst CPU / GPUw / Dr / Steps | Mean FPS | p50 / p90 / 1% low | `%>18ms` | End (t / max_x) |
|---|---|---|---:|---|---|---:|---|---:|---|
| Level 3-1 | Ch3 Squat | bot | **27.3** (f2454–2590) | CPU | 36.3 / 0.0 / 66 / 1.80 | **37.2** | 39.2 / 30.3 / 24.2 | 98.1% | natural (147s, x=91.8) |
| Level 4-1 | Ch4 | bot | **30.6** (f3642–3795) | GPU | 9.2 / 23.2 / 60 / 1.63 | **38.1** | 30.0 / 29.9 / 29.9 | 57.1% | natural (187s, x=19.8) |
| Level 7-3 | Ch7 Boss | pilot | **36.0** (f14746–14925) | CPU | 27.5 / 0.0 / 164 / 1.39 | **50.9** | 53.5 / 42.0 / 32.3 | 54.1% | natural (433s, x=27.1) |
| Level 6-3 | Ch6 Boss | pilot | **36.4** (f9708–9889) | CPU | 27.2 / 0.0 / 128 / 1.37 | 57.5 | 59.9 / 54.2 / 39.0 | 13.9% | forced (424s, x=25.1) |
| Level 8-3 | Ch8 | bot | **38.5** (f2709–2901) | CPU | 25.7 / 0.0 / 114 / 1.30 | 57.4 | 59.9 / 53.9 / 29.8 | 11.2% | natural (102s, x=48.8) |
| Level 6-2 | Ch6 | bot | **44.0** (f23322–23542) | CPU | 22.4 / 0.0 / 80 / 1.08 | 57.8 | 59.9 / 52.3 / 36.3 | 15.8% | natural (450s, x=164.2) |
| Level 2-2 | Ch2 | bot | **46.4** (f3812–4044) | CPU | 21.3 / 0.0 / 71 / 1.08 | 59.1 | 60.0 / 59.2 / 41.0 | 6.0% | natural (283s, x=169.8) |
| Level 8-2 | Ch8 | bot | **47.4** (f5271–5507) | CPU | 20.6 / 0.2 / 102 / 1.05 | 59.7 | 60.0 / 59.7 / 50.9 | 1.5% | natural (572s, x=142.4) |
| Level 8-1 | Ch8 | bot | **47.8** (f25953–26192) | CPU/Dual | 17.3 / 3.4 / 109 / 1.05 | 59.1 | 60.0 / 59.6 / 38.0 | 3.2% | forced (482s, x=207.2) |
| Level 3-2 | Ch3 Squat | pilot | **51.9** (f3582–3841) | CPU/Dual | 16.7 / 2.3 / 61 / 0.92 | **54.6** | 59.9 / 51.3 / 29.9 | 16.9% | forced (302s, x=29.3) |
| Level 5-5 | Ch5 Boss | pilot | **52.5** (f1541–1803) | CPU | 17.6 / 1.3 / 62 / 0.92 | 58.4 | 60.0 / 59.5 / 45.4 | 4.2% | natural (220s, x=24.4) |
| Level 8-5* | Ch8 Boss | pilot | **12.6** (f21970–22032) | CPU | 79.4 / 0.0 / 151 / 3.00 | 39.0 | 53.5 / 23.1 / 13.1 | 54.4% | forced (545s, Stage 1 stall) |

*\*In `Level 8-5`, real-time `-mrb-pilot` in god mode remained pinned by `BossWallRight` (`ctl=False grounded=False`) in Stage 1 for 9 minutes while Stage 1 kept spawning entities until CPU reached `79.4 ms` (`fixed_steps = 3.00`).*

### Key Bottleneck Findings

1. **`Level 3-1` (The Squat — #1 real gameplay bottleneck):** `37.2` mean / `39.2` p50 / `27.3` worst 5s (`98.1%` frames > 18 ms), 100% pure CPU-bound (`25.2 ms` p50 / `36.3 ms` worst 5s, `0.03 ms` GPU wait). Never included in the Phase 3 14-scene suite; carries 4 snow `ParticleSystem`s (`6,000` `maxParticles`, 50% more than `Level 3-2`).
2. **`Level 4-1` (#1 GPU bottleneck):** `38.1` mean / `30.0` p50 / `30.6` worst 5s (`57.1%` frames > 18 ms), 100% GPU-bound (`23.2 ms` GPU wait, `9.2 ms` CPU). Never included in the Phase 3 suite; has two `ForcePixel` spotlights (`range = 60`) and two particle systems with no Vita scene policy.
3. **`Level 3-2` (The Squat part 2):** Steady `53.6–55.2 fps` across every 1,000-frame bucket (`54.6` mean, `16.9%` > 18 ms, `15.6–17.3 ms` CPU + `1.2–2.5 ms` GPU wait); also impacted by `#55` re-enabling `RADICAL_SPRITE_RECT_MESH_OVER=64` after `#43` reverted it for `Level 3-2`/`4-4` fillrate regressions.
4. **Remaining late-game dips (`7-3`, `6-3`, `8-3`, `6-2`, `2-2`, `8-2`, `5-5`):** All pure CPU-bound (`0.0–1.3 ms` GPU wait) during peak crowd/boss waves.

---

## 14. Full-Game Post-Optimization Real-Hardware Verification (`radical f2512e80` + `mrb-radical b972cd5`)

Following the Section 13 baseline, two waves of generic Radical engine optimizations (`xob0t/radical` `#852`, `#854`, `#855`, `#870`, `#871`) and companion MRB port changes (`xob0t/mrb-radical` `#62`, `#63`, `#64`, `#65`) eliminated every sustained sub-60 scene except a single brief peak in `Level 7-3`:

- **Chapter 3 (The Squat) & particle CPU (`radical#855`, `#870`; `mrb-radical#63`):** Added `ParticleSystemRenderer::compute_world_bounds()`, extended `fast_ballistic` and zero-span `kTwoConstants` force/rotation fast paths, added ortho XY billboard culling (including local-space translation emitters) and Vita `fast_sincos()`, and removed the leftover `RADICAL_SPRITE_RECT_MESH_OVER=64` fillrate regression on `Level 3-2`.
- **`Level 4-1` & `Level 6-1` GPU (`radical#852`; `mrb-radical#62`, `#65`):** Lowered `RADICAL_GRID_TWO` viewport coverage from 3/4 to 1/8 honoring `RADICAL_GRID_COMPLEX`, added opt-in `RADICAL_GRID_SPOT=1` for wide single-spotlight sprites, and set `RADICAL_SPRITE_RECT_MESH_OVER=1024` (matching `ComplexGrid = 1024`) to simplify `Level 6-1`'s `1,266`-tri sprite without adding alpha overdraw to `Level 3-2` or `Level 4-4`.
- **Shared lighting, Physics2D & crowd CPU (`radical#854`, `#870`, `#871`; `mrb-radical#64`):** Viewport- and plane-Z-culled shared `SpriteLightGrid` caching with cost-gated dynamic expansion (fixing `Level 5-2`'s rotating-spotlight regression), `FrameLights`/`ObjectLights` reuse, GXM versioned grid-texture & CB fast paths, planar `Matrix4::inverse()`, cached unrotated `Rigidbody2D` basis in `sync_body_pose()` (skipping redundant child-collider and joint-anchor rebuilds on rigid translation), and lossless idle skips in `MRB.Game` (`MRB_PERF_FDZ_IDLE`, `MRB_PERF_HINT_IDLE`, `MRB_PERF_CORPSE_IDLE`, `MRB_PERF_WEAPON_IDLE` — 100% byte-identical PC `state.tsv` across 9,063 frames and 32/32 PNGs).

### Combined 46-Scene Real-Hardware Summary (444/222 MHz, Real-Time Stepping, `--screen off`)

Combined across the Wave-1 44-scene sweep (`radical ad7e66e4` + `mrb-radical a4d71f9`) and the final combined U2 VPK verification (`radical f2512e80` + `mrb-radical b972cd5`, `12.52 MiB`, `335` precompiled GXP blobs) covering all 9 targeted/regressed scenes plus `Survival 8` and `Survival 9`:

- **46 / 46 playable scenes completed cleanly** (`RESULT exit 0`, **`0` runtime shader misses**, **`0.0 MiB` LPDDR texture spill**, max peak CDRAM **`89.9 MiB`**, min free kernel RAM **`182.0 MiB`**).
- **46 / 46 scenes reach `59.8–60.0 fps` median (`p50`)** (`59.92–59.95 fps` across all 45 non-stall scenes; `59.77 fps` on `Level 8-5` prior to the god-mode pilot wall-stall artifact, with all 3 stages of `Level 8-5` separately verified at `59.9–60.0 fps` in `#60`).
- **44 / 45 real-gameplay scenes sustain 60 fps throughout** (`56.9–60.0 fps` mean, `>= 59.0 fps` mean on `41 / 45` scenes, zero sustained sub-60 windows — only brief single-frame upload/GC hitches).
- **10 of the 11 originally sustained sub-60 scenes** (`Level 3-1`, `3-2`, `4-1`, `6-3`, `8-3`, `6-2`, `2-2`, `8-2`, `8-1`, `5-5`) are now 60 fps throughout with zero sustained drops. Only **`Level 7-3`** retains a brief ~`50 fps` CPU peak during its heaviest 154-draw boss crowd wave (`58.5` mean / `59.9` p50 / `50.4` worst 5s, down from `54.1%` to `8.5%` frames > 18 ms).

### Before vs. After on All Previously Sub-60 & Regressed Scenes

| Scene | Build | Mean FPS (B -> A) | p50 / p90 / 1% low (After) | Worst 5s FPS (B -> A) | Worst CPU ms (B -> A) | `%>18ms` (B -> A) |
|---|---|---:|---|---:|---:|---:|
| **Level 3-1** (The Squat) | Final | 37.2 -> **59.3** (`+22.1`) | 60.0 / 59.7 / 43.4 | 27.3 (CPU) -> **55.3** (Hitch) | 36.3 -> **13.5** | 98.1% -> **3.3%** |
| **Level 4-1** | Final | 38.1 -> **59.8** (`+21.7`) | 60.0 / 59.7 / 58.9 | 30.6 (GPU) -> **57.2** (Hitch) | 9.2 -> **7.4** | 57.1% -> **0.4%** |
| **Level 7-3** (Ch7 Boss) | Final | 50.9 -> **58.5** (`+7.6`) | 59.9 / 56.3 / 44.6 | 36.0 (CPU) -> **50.4** (CPU) | 27.5 -> **19.6** | 54.1% -> **8.5%** |
| **Level 6-3** (Ch6 Boss) | Final | 57.5 -> **59.0** (`+1.5`) | 60.0 / 59.7 / 53.1 | 36.4 (CPU) -> **49.6** (Hitch) | 27.2 -> **16.2** | 13.9% -> **1.3%** |
| **Level 8-3** | Wave 1 | 57.4 -> **59.6** (`+2.2`) | 60.0 / 59.6 / 47.1 | 38.5 (CPU) -> **51.8** (Hitch) | 25.7 -> **16.1** | 11.2% -> **3.3%** |
| **Level 6-2** | Final | 57.8 -> **59.6** (`+1.8`) | 60.0 / 59.6 / 47.1 | 44.0 (CPU) -> **53.1** (Hitch) | 22.4 -> **14.9** | 15.8% -> **3.3%** |
| **Level 2-2** | Final | 59.1 -> **59.6** (`+0.5`) | 60.0 / 59.7 / 51.7 | 46.4 (CPU) -> **56.1** (Hitch) | 21.3 -> **15.4** | 6.0% -> **1.7%** |
| **Level 8-2** | Wave 1 | 59.7 -> **59.9** (`+0.2`) | 60.0 / 59.7 / 56.8 | 47.4 (CPU) -> **56.7** (Hitch) | 20.6 -> **12.1** | 1.5% -> **0.9%** |
| **Level 8-1** | Wave 1 | 59.1 -> **59.3** (`+0.2`) | 60.0 / 59.7 / 41.6 | 47.8 (CPU) -> **48.7** (Hitch) | 17.3 -> **13.9** | 3.2% -> **1.6%** |
| **Level 3-2** (The Squat) | Final | 54.6 -> **59.4** (`+4.8`) | 60.0 / 59.8 / 59.6 | 51.9 (CPU/Dual) -> **55.1** (Hitch) | 16.7 -> **10.0** | 16.9% -> **0.3%** |
| **Level 5-5** (Ch5 Boss) | Wave 1 | 58.4 -> **58.7** (`+0.3`) | 60.0 / 59.7 / 48.6 | 52.5 (CPU) -> **55.0** (Hitch) | 17.6 -> **11.6** | 4.2% -> **2.8%** |
| **Level 5-2** (regression check) | Final | 59.9 -> **59.9** | 60.0 / 59.8 / 59.5 | 59.4 (60fps) -> **58.1** (60fps) | 9.6 -> 11.4 | 0.8% -> **0.3%** |
| **Level 6-1** (regression check) | Final | 59.7 -> **59.9** | 60.0 / 59.7 / 59.1 | 52.7 (Hitch) -> **57.2** (Hitch) | 7.8 -> **6.0** | 0.7% -> **0.2%** |
