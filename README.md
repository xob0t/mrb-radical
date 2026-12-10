# mrb-radical

[Mother Russia Bleeds](https://store.steampowered.com/app/361300/) on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita.

MRB shipped on **Unity 5.3.6p5 (Mono)**. Radical runs Unity 6 data, so this port first upgrades the game to **Unity 6000.3.23f1**: it exports your copy of the game as a Unity project, repairs what the export loses, and rebuilds it as a Windows Mono player with the Unity 6 editor. Radical then runs that build through its direct-Mono `dn2cpp` pipeline, as it does for Rubinite.

**Status:** U0 in progress (the upgrade pipeline, [docs/upgrade.md](docs/upgrade.md)): export, shaders, code and project stages work, and the real game's reference captures run headless. The Unity 6 build waits on an editor license on the build PC. See [docs/plan.md](docs/plan.md).

```
python -I tools/upgrade/pipeline.py all      # rip, shaders, code, project, build
python -I tools/upgrade/pipeline.py check    # the Unity 6 player through a route of scenes, with screenshots
```

There are no game files in this repository. You bring your own copy of Mother Russia Bleeds, and the pipeline only reads it.

## Licence

MIT ([LICENSE](LICENSE)).
