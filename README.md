# mrb-radical

[Mother Russia Bleeds](https://store.steampowered.com/app/361300/) on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita.

> **Play on PS Vita — [Open the Browser VPK Builder](https://xob0t.github.io/mrb-radical/)**
>
> Build a self-contained `MotherRussiaBleeds.vpk` directly in your browser from your own Steam PC copy — no compiler, no Unity editor, and no uploads.

Mother Russia Bleeds shipped on **Unity 5.3.6p5 (Mono)**. Radical runs Unity 6 data, so this port upgrades your own copy of the game to **Unity 6000.3.23f1** — either through **U2**, a direct 5.3 → 6000.3 data and assembly converter that needs no Unity editor ([docs/converter.md](docs/converter.md)), or through **U0**, the Unity 6 editor reference pipeline ([docs/upgrade.md](docs/upgrade.md)). Radical then compiles the game's Mono assemblies to C++17 with its clean-room zero-Unity `dn2cpp` AOT backend and open `vitasdk` — **no Unity `libil2cpp`, no Sony SDK, and no game files** are in this repository.

## Browser VPK Builder (PS Vita)

**[https://xob0t.github.io/mrb-radical/](https://xob0t.github.io/mrb-radical/)**

Build a self-contained `MotherRussiaBleeds.vpk` directly in desktop Chrome, Edge, or another Chromium browser from your own Steam PC copy (Steam build `1390163`, app `361300`) — no compiler, no Unity editor, and no uploads:

- Everything runs locally in your browser via Pyodide Web Workers, `WORKERFS`, and the File System Access API. **Nothing leaves your computer.**
- Game-derived base files (`eboot.bin`, `shader-cache.bin`, and U2 metadata) are served encrypted and decrypted locally with a key derived from your shipped Steam `Managed/*.dll` files (`radical/steam-builds.json`).
- Converts Unity 5.3 data to 6000.3, repacks the 2.7 GiB of textures into a Vita texture substitution pack, streams audio directly from disk, composes LiveArea art and `TROPHY.TRP`, and writes `MotherRussiaBleeds.vpk`.
- Copy `MotherRussiaBleeds.vpk` to `ux0:VPK/` over USB or FTP and install it in VitaShell (~1.6 GB free while installing, ~770 MB installed).

GitHub Pages fetches and SHA-256/manifest-verifies `mrb-web-base.tar.gz` from [GitHub Releases](https://github.com/xob0t/mrb-radical/releases) at deploy time (pinned by `web/base-release.txt`). See [docs/web-builder.md](docs/web-builder.md) to stage a local site (`python -I scripts/vita/stage_web.py --serve`) or produce a release base bundle (`--bundle`).

## Status

- **Playable end to end** on PC and PS Vita (`MRBR00001`, all 49 scenes: 34 story levels, `Level 8-6`, all 10 Survival arenas, menus, and credits; see [docs/playable.md](docs/playable.md)).
- **PS Vita features:**
  - Persistent saves under `ux0:data/radical/`.
  - Single-player PS Vita menus and localized Vita controls screen.
  - Native Vita controls: left/right front touch for Heal/Berserk, configurable rear-touch Taunt (with deadzone option in Settings) plus `SELECT` fallback, and Vita-native in-game prompt icons.
  - Auto-generated LiveArea artwork (`tools/mrb_livearea.py`) and 34 native PS Vita trophies (`MRBR00001_00`: 1 Platinum, 5 Gold, 9 Silver, 19 Bronze; see [docs/trophies.md](docs/trophies.md)).
- **PS Vita requirements:** HENkaku or Ensō and VitaShell. Precompiled Cg shaders ship inside the VPK (`shader-cache.bin`), so **`libshacccg.suprx`, `kubridge`, and `FdFix` are not required**. On retail firmware, install **NoTrpDrm** under `*main` in `ur0:tai/config.txt` if you want native PS Vita trophy popups (without it, gameplay continues unaffected).
- **PS Vita performance:** Runs at **60 fps across the full game** on real PS Vita hardware (444/222 MHz, real-time stepping across all 46 playable scenes: `59.9–60.0 fps` median across all scenes, `44 / 45` real-gameplay scenes sustaining 60 fps throughout with `0` shader misses and `0.0 MiB` texture spill; only `Level 7-3`'s heaviest boss crowd wave briefly dips to ~`50 fps`). See [docs/vita-perf.md](docs/vita-perf.md) for full 46-scene hardware measurements and optimization notes.

## Building from source

If you only want to play on PS Vita, use the **[Browser VPK Builder](https://xob0t.github.io/mrb-radical/)** above — you do not need to build anything from source.

There are no game files in this repository. You bring your own copy of Mother Russia Bleeds, and the pipeline only reads it. You need a built checkout of [xob0t/radical](https://github.com/xob0t/radical) next to this repo (`../radical`) or pointed to by `RADICAL_ROOT`.

```sh
# U2 (no Unity editor required; see docs/converter.md and docs/vita.md)
python -I tools/upgrade/convert/runtime.py work/unity-runtime              # fetch Unity 6000.3 player runtime files once
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2   # convert 5.3 game -> work/u2/player
MRB_PLAYER=work/u2/player python -I radical/build.py                       # build PC GameAssembly.dll (or --arch armv7 --dn2cpp-trim-reflection --precompile-shaders for PS Vita VPK)
MRB_PLAYER=work/u2/player python -I tools/textures/build_pack.py           # build the PS Vita texture substitution pack
MRB_PLAYER=work/u2/player python -I scripts/vita/stage_data.py             # stage slim data and schema to Vita3K or --console <host>
```

## What's in this repo

- `tools/upgrade/`: U2 direct Unity 5.3 → 6000.3 converter ([docs/converter.md](docs/converter.md)) and U0 Unity 6 reference pipeline ([docs/upgrade.md](docs/upgrade.md)).
- `radical/`: game pack (`pack.json`), Steam build pin (`steam-builds.json`), IL passes (`passes/`), runtime compat/perf/Vita-UI helpers (`compat/`), Vita Cg shaders (`cg/`), and build wrapper (`build.py`).
- `tools/textures/`, `tools/mrb_livearea.py`, `tools/mrb_trophies.py`: PS Vita texture substitution pack builder, LiveArea art generator, and native `TROPHY.TRP` packager.
- `scripts/vita/`: Vita3K / console data stager (`stage_data.py`), runner (`run.py`), and browser builder stager/bundler (`stage_web.py`).
- `web/`: static [browser VPK builder](https://xob0t.github.io/mrb-radical/) ([docs/web-builder.md](docs/web-builder.md)).
- `docs/`: converter, upgrade, gameplay coverage, Vita packaging/performance, trophy, and web-builder documentation ([docs/plan.md](docs/plan.md), [docs/vita.md](docs/vita.md), [docs/vita-perf.md](docs/vita-perf.md), [docs/trophies.md](docs/trophies.md), [docs/web-builder.md](docs/web-builder.md)).

## Licence

MIT ([LICENSE](LICENSE)). See [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES) for third-party attributions and licence boundaries.
