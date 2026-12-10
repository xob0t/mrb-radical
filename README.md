# mrb-radical

[Mother Russia Bleeds](https://store.steampowered.com/app/361300/) on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita.

MRB shipped on **Unity 5.3.6p5 (Mono)**. Radical runs Unity 6 data, so this port first upgrades the game to **Unity 6000.3.23f1**: it exports your copy of the game as a Unity project, repairs what the export loses, and rebuilds it as a Windows Mono player with the Unity 6 editor. Radical then runs that build through its direct-Mono `dn2cpp` pipeline, as it does for Rubinite.

**Status:** bring-up. See [docs/plan.md](docs/plan.md).

There are no game files in this repository. You bring your own copy of Mother Russia Bleeds, and the pipeline only reads it.

## Licence

MIT ([LICENSE](LICENSE)).
