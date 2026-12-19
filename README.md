# Mother Russia Bleeds for PS Vita

Play the full story and all 10 Survival arenas in single player on PS Vita. This fan port runs on [Radical](https://github.com/xob0t/radical) and uses the files from your own [Steam PC copy](https://store.steampowered.com/app/361300/).

**[Build MotherRussiaBleeds.vpk in your browser](https://xob0t.github.io/mrb-radical/)**

The builder converts the game locally. It downloads the port files and reads your Steam installation without changing or uploading it. You don't need Unity or a shader compiler on your PC.

## Build and install

You'll need Steam build `1390163`, desktop Chrome or Edge, and a PS Vita with HENkaku or Ensō and VitaShell. Allow **1.6 GB free** on the memory card during installation. The installed game takes about **770 MB**.

1. Open the [VPK builder](https://xob0t.github.io/mrb-radical/) and choose **Select game folder**. Pick the folder containing both `Mother Russia Bleeds.exe` and `Mother Russia Bleeds_Data`. If the builder rejects it, check the Steam build and verify the installed files.
2. When conversion finishes, choose **Save MotherRussiaBleeds.vpk**.
3. Copy the VPK to `ux0:VPK/` over USB or FTP. In VitaShell, press **Cross** on the file to install it. You can delete the VPK afterwards.

**First launch**. Check the builder's message after saving. If it says the game needs `libshacccg.suprx`, install the module in `ur0:data/` or `ur0:data/external/`. The game shows a progress bar while it prepares shaders. If you close the game, it resumes from the last checkpoint on the next launch. Builds with precompiled shaders skip this step.

You don't need `kubridge` or `FdFix`. To update, build a fresh VPK and install it over the previous version. Saves stay in `ux0:data/radical/Mother Russia Bleeds/`.

## Controls and trophies

The in-game controls screen shows Vita button prompts. Tap the left half of the front screen to **Heal** and the right half for **Berserk**. To **Taunt**, press **Select** or use the rear touchpad. You can adjust the rear touch deadzone in Options.

The port includes [34 native trophies](docs/trophies.md), including a Platinum. On retail firmware, trophy popups require NoTrpDrm under `*main` in `ur0:tai/config.txt`. The game runs without it.

## Performance and known limits

The Vita version is single-player. [Hardware tests](docs/vita-perf.md) measured a median of 59.8–60.0 fps across 46 scenes at 444 MHz CPU and 222 MHz GPU. The busiest boss wave in Level 7-3 briefly drops to about 50 fps. Large sprites use simplified lighting. See [gameplay coverage](docs/playable.md) and [Vita testing](docs/vita.md) for details.

## Building from source

The original game uses Unity 5.3.6p5. The [U2 converter](docs/converter.md) upgrades the data and assemblies to Unity 6000.3.23f1 without the editor. Radical's dn2cpp backend compiles the managed code for PC or PS Vita. The [U0 editor pipeline](docs/upgrade.md) provides a reference build.

For a PC build, set `RADICAL_ROOT` to a built Radical checkout or place it next to this repository as `../radical`. From Git Bash, run

```sh
python -I tools/upgrade/convert/runtime.py work/unity-runtime
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2
MRB_PLAYER=work/u2/player python -I radical/build.py
```

See [PC setup](docs/radical.md) and [Vita builds](docs/vita.md) for prerequisites. To produce a browser release on a trusted build machine, follow the [web builder guide](docs/web-builder.md) and run `python -I scripts/vita/build_web_base.py`. GitHub Pages verifies the encrypted bundle pinned in [web/base-release.txt](web/base-release.txt). The builder derives the decryption key locally from your game assemblies.

## Credits and licence

Mother Russia Bleeds was developed by Le Cartel Studio and published by Devolver Digital. This independent fan port is unaffiliated with either company. This repository contains no game files.

MIT ([LICENSE](LICENSE)). See [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES) for third-party attributions and licence boundaries.
