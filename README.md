# Mother Russia Bleeds for PS Vita

PS Vita port of [Mother Russia Bleeds](https://store.steampowered.com/app/361300/). You can play the full story and
all 10 Survival arenas in single player. Co-op isn't supported.

You'll need your own Windows copy from **Steam** (build `1390163`) or **GOG** (installer `2.4.0.6`, 64-bit).
No game files are included.

## [Build the game for your Vita in the browser →](https://xob0t.github.io/mrb-radical/web/)

The [web builder](https://xob0t.github.io/mrb-radical/web/) turns your copy into an installable VPK.
It reads your game folder without changing or uploading any files. There's nothing else to install on your computer.

1. On a Vita with HENkaku or Ensō and VitaShell, [install `libshacccg.suprx`](https://cimmerian.gitbook.io/vita-troubleshooting-guide/shader-compiler/extract-libshacccg.suprx)
   in `ur0:data/` or `ur0:data/external/`. You don't need kubridge or FdFix.
2. Find your game folder.
   - **Steam** — Right-click **Mother Russia Bleeds** and choose **Manage → Browse local files**. Go up one
     folder so you can see the `Mother Russia Bleeds` folder.
   - **GOG** — Select `Mother Russia Bleeds` or its `windows_x64` subfolder. The builder ignores `windows_x86`.
3. Open the web builder in desktop Chrome or Edge and drop that folder onto the page. You can also click
   **Select game folder**. When it's ready, click **Save VPK**.
4. Copy `MotherRussiaBleeds.vpk` to `ux0:VPK/` over USB or FTP and install it with VitaShell. Leave **1.6 GB free**
   for installation. Once you delete the VPK, the game takes up about **770 MB**.

The first time you start the game, the Vita shows a progress bar while it compiles the shaders. This took about
20 seconds on our Vita. If you close the game partway through, it resumes from the last checkpoint next time.
Later launches reuse the shaders.

### Saves and updates

To update, build a new VPK and install it over the old one. Your progress stays in
`ux0:data/radical/Mother Russia Bleeds/Savegame.nekro`.

The Windows version also calls its save `Savegame.nekro`, but the two versions use different formats.
You can't copy progress between Windows and Vita.

### Trophies

There are [34 PS Vita trophies](docs/trophies.md), including a Platinum. To enable them on retail firmware, install
[NoTrpDrm](https://github.com/Rinnegatamante/NoTrpDrm) under `*main` in `ur0:tai/config.txt` and reboot.
The game runs fine without it.

## About the port

Mother Russia Bleeds shipped on Unity 5.3. The port runs the game's own code on
[Radical](https://github.com/xob0t/radical), an open source Unity-compatible runtime. The browser converts the
levels and repacks over 4,000 textures for the Vita. The VPK includes all the game data, so there's no separate
data folder to copy.

### Performance

On a Vita running at 444 MHz CPU and 222 MHz GPU, all [46 scenes we tested](docs/vita-perf.md) had a median
frame rate of 59.8–60 fps. The busiest wave of the Level 7-3 boss fight briefly dips to about 50 fps.
Large sprites use simpler lighting, so some highlights lose detail.

## Building from source

The [converter](docs/converter.md) upgrades the game to Unity 6 without the editor. Radical uses dn2cpp to compile
the game code for PC or Vita. See [Vita builds](docs/vita.md) and [how to build a browser release](docs/web-builder.md).

<details>
<summary>Build the PC version from Git Bash</summary>

Follow the [PC setup guide](docs/radical.md) for the prerequisites. Put your built Radical checkout next to
this repository as `../radical` or set `RADICAL_ROOT` to its location. Run these commands from this repository.
The converter finds Steam installs automatically. For GOG, first run
`export MRB_GAME="/path/to/Mother Russia Bleeds/windows_x64"` in Git Bash.

```sh
python -I tools/upgrade/convert/runtime.py work/unity-runtime
MRB_UNITY_RUNTIME=work/unity-runtime python -I tools/upgrade/pipeline.py u2
MRB_PLAYER=work/u2/player python -I radical/build.py
```

The [Unity editor workflow](docs/upgrade.md) provides a reference build for comparison.

</details>

## Acknowledgements

- Le Cartel Studio and Devolver Digital for Mother Russia Bleeds.
- The [VitaSDK](https://vitasdk.org) team, TheFloW for VitaShell and Team Molecule for HENkaku and Ensō.
- [Pyodide](https://pyodide.org), UnityPy, NumPy, Pillow, python-lz4 and Brotli for the browser build.

This is an independent fan port, unaffiliated with Le Cartel Studio or Devolver Digital.

## License

The port is licensed under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES) for
third-party credits and licenses.
