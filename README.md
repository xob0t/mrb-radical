# mrb-radical

[Mother Russia Bleeds](https://store.steampowered.com/app/361300/) on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita.

MRB shipped on **Unity 5.3.6p5 (Mono)**. Radical runs Unity 6 data, so this port first upgrades the game to **Unity 6000.3.23f1**: it exports your copy of the game as a Unity project, repairs what the export loses, and rebuilds it as a Windows Mono player with the Unity 6 editor. Radical then runs that build through its direct-Mono `dn2cpp` pipeline, as it does for Rubinite.

**Status:** U0 is done: the pipeline ([docs/upgrade.md](docs/upgrade.md)) turns your installed game into a Unity 6000.3.23f1 Windows Mono player. On a route through the menu and seven levels it matches the real game shot for shot, with no exceptions in either. U1 is under way: Radical runs that build through the whole route, with 2 exceptions per level. It doesn't draw lights or legacy text yet, so lit sprites are black and no text shows ([docs/radical.md](docs/radical.md)). See [docs/plan.md](docs/plan.md).

```
python -I tools/upgrade/pipeline.py all      # rip, shaders, code, project, build
python -I tools/upgrade/pipeline.py check    # the Unity 6 player through a route of scenes, silent, with screenshots
python -I tools/upgrade/pipeline.py check --real    # the same route on a copy of the real 5.3 game
python -I radical/build.py                   # that build's code for Radical (dn2cpp GameAssembly.dll)
python -I radical/run.py --compare work/check/unity6-<stamp>   # the route in radical.exe, side by side
```

There are no game files in this repository. You bring your own copy of Mother Russia Bleeds, and the pipeline only reads it.

PS Vita packaging, LiveArea artwork (`tools/mrb_livearea.py`), and runtime notes live in [docs/vita.md](docs/vita.md); native PS Vita trophy support (`MRBR00001_00`, fetched at build time from public Steam metadata) is documented in [docs/trophies.md](docs/trophies.md).

## Licence

MIT ([LICENSE](LICENSE)).
