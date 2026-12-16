# mrb-radical

[Mother Russia Bleeds](https://store.steampowered.com/app/361300/) on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita.

MRB shipped on **Unity 5.3.6p5 (Mono)**. Radical runs Unity 6 data, so this port upgrades your copy of the game to **Unity 6000.3.23f1** — either through **U2**, a direct 5.3 → 6000.3 data and assembly converter that needs no Unity editor ([docs/converter.md](docs/converter.md)), or through **U0**, the Unity 6 editor reference pipeline ([docs/upgrade.md](docs/upgrade.md)). Radical then compiles the assemblies with its direct-Mono `dn2cpp` pipeline.

**Status:** Playable on PC and PS Vita (`MRBR00001`, all 49 scenes: 34 story levels, `Level 8-6`, all 10 Survival arenas, menus, and credits) with persistent saves, single-player PS Vita menus, native Vita controls (left/right front touch for Heal/Berserk, configurable rear-touch Taunt with `SELECT` fallback, Vita-native prompt icons and controls screen), LiveArea artwork, and 34 native PS Vita trophies.

**PS Vita performance:** Runs at **mostly 60 fps** on real PS Vita hardware, with dips in some heavy scenes (spotlight-dense rooms and large crowds). See [docs/vita-perf.md](docs/vita-perf.md) for hardware measurements and optimization notes.

```
# U2 (no Unity editor required; see docs/converter.md and docs/vita.md)
python -I tools/upgrade/convert/runtime.py work/unity-runtime              # fetch Unity 6000.3 player runtime files once
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2   # convert 5.3 game -> work/u2/player
MRB_PLAYER=work/u2/player python -I radical/build.py                       # build PC GameAssembly.dll (or --arch armv7 for PS Vita VPK)
MRB_PLAYER=work/u2/player python -I tools/textures/build_pack.py           # build the PS Vita texture substitution pack
MRB_PLAYER=work/u2/player python -I scripts/vita/stage_data.py             # stage slim data and schema to Vita3K or --console <host>
```

There are no game files in this repository. You bring your own copy of Mother Russia Bleeds, and the pipeline only reads it.

PS Vita packaging, LiveArea artwork (`tools/mrb_livearea.py`), and runtime notes live in [docs/vita.md](docs/vita.md); native PS Vita trophy support (`MRBR00001_00`, fetched at build time from public Steam metadata) is documented in [docs/trophies.md](docs/trophies.md); the static browser VPK builder (`web/` + `scripts/vita/stage_web.py`) is documented in [docs/web-builder.md](docs/web-builder.md). See [docs/plan.md](docs/plan.md) for the broader port plan.

## Licence

MIT ([LICENSE](LICENSE)).
