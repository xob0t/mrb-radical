# MRB on Radical (U1)

U0's Unity 6000.3.23f1 Windows Mono player ([upgrade.md](upgrade.md)) runs in Radical on PC: its managed assemblies go through Radical's direct-Mono pipeline and dn2cpp into a `GameAssembly.dll`, and `radical.exe` runs that with the player's data. This page says how to build and run it, what the port changes, and what Radical still lacks for this game.

```
python -I radical/build.py                       # the player's assemblies -> work/radical/recovered-build/x64-dn2cpp/GameAssembly.dll
python -I radical/run.py --compare work/check/unity6-<stamp>   # the check route in radical.exe, shots side by side
```

Both need U0's player in `work/build/player` (`python -I tools/upgrade/pipeline.py all`) and a Radical checkout that `scripts/locate.py` finds (`RADICAL_ROOT`, or a `radical` checkout beside this repo or in a parent's `projects/`). `build.py` runs at idle priority; `RADICAL_DN2CPP_ROOT` points it at a dn2cpp checkout other than Radical's `work/dn2cpp` (Radical's `docs/aot-runtime.md`).

## The game pack

`radical/pack.json` is the pack ([Radical's game-pack.md](https://github.com/xob0t/radical/blob/main/docs/game-pack.md)) without its build identity. The input is this repo's own build, and every U0 rebuild changes its assemblies' bytes, so `build.py` hashes the player's `Managed/*.dll` and writes the whole pack to `work/radical/pack/game-pack.json`. Radical's identity check then holds the build to exactly those files.

Assemblies, in order (the first is dn2cpp's root): `MrbRadical` (the port's compat code, below), MrbCompat (U0's MovieTexture and GUIText stand-ins), MRB.Firstpass, MRB.Game, Rewired_Core, Rewired_Windows_Lib, UnityEngine.UI, Unity.TextMeshPro, Unity.InternalAPIEngineBridge.004 and MrbDiag. These are the player's `ScriptingAssemblies.json`, less the engine modules and the class libraries.

### The platform pass (`radical/passes/Platform.cs`)

- **Steamworks.DllCheck** is stubbed. It reads `steam_api`'s file version through `FileVersionInfo`, a Win32 version query that dn2cpp can't compile. `Test()` answers false, as it does with no Steam library.
- **Steamworks.NET's callback structs** get the runtime's own layout. They copy Steam's packed C structs (`Pack = 4`, a `ulong` at offset 12), which dn2cpp's C++ layout can't represent. Every native Steam call is already a stub, so nothing marshals them.
- **Saves:** `SaveData.Save` and `Load` call `BinaryFormatter.Serialize` and `Deserialize`. Radical's BinaryFormatter is frozen and handles neither `ISerializable` nor `Dictionary`, and `SaveData` is both. Those two calls go to `MrbRadical.MrbSaves` (`radical/compat/MrbSaves.cs`), the port's own format for the same fields. The game opens `Savegame.nekro` by a relative path; the pass sends that `File.Open` to `MrbSaves.Open`, which puts it under `Application.persistentDataPath` (Radical's `<work>/sandbox/Le Cartel Studio/Mother Russia Bleeds`), so a Radical started from the game's own folder still never opens the real save there. A file in another format, such as the real game's save, is refused the way `Load` already handles a bad file: the game starts from defaults.
- **uGUI pixel-snapping on zero-scale transforms:** `UnityEngine.UI.Graphic.PixelAdjustPoint` and `GetPixelAdjustedRect` forward `RectTransformUtility.PixelAdjustPoint` / `PixelAdjustRect` to `MrbRadical.MrbUiCompat` (`radical/compat/MrbUiCompat.cs`), which returns the point or rect unchanged when the transform or an ancestor has a zero/near-zero scale axis. This guarantees zero-scale activation animations (such as `*Ready.anim` starting `Ready/Text` at `localScale.x = 0` on `PlayerSelection`) never bake a `-80` px shift into the generated mesh, even when `radical/build.py` runs against a pre-PR #49 `work/u2/player`.

## Running the route

`radical/run.py` runs `radical.exe` hidden and silent (`RADICAL_WINDOW=hidden`, `RADICAL_AUDIO=null`), at idle priority, with game time at 1/60 s a frame (`RADICAL_FIXED_DT=60`), on the check route `tools/upgrade/check.py` uses. MrbDiag drives it unchanged:

- `radical.exe` passes everything after `--` to the game without reading it, and the game gets it from `Environment.GetCommandLineArgs`;
- MrbDiag's shots go through `ScreenCapture.CaptureScreenshot`, at 1280x720 (MrbDiag's `Screen.SetResolution`), named as in a check run, so `tools/upgrade/sheet.py` pairs them with the Unity 6 player's;
- its exception and error counts come through `Application.logMessageReceived`, as in Unity. That includes the exceptions Radical catches around a script call.

`summary.json` in the run folder has, per scene, MrbDiag's counts, the exceptions Radical logged, and the frame time p50/p99 (`frames.tsv`'s `work_ms`, leaving out the first 10 frames after a load).

The Radical it needs: `main` (radical#438 to #441, the earlier blockers, are merged). The fixes for the visual differences listed below are radical#459, #463, #465 and #469.

### For gate tools (A/B of a Radical change)

Radical reads [gate.json](../gate.json) from the selected MRB port commit. Set `MRB_PLAYER` to the Unity 6 player directory (for example, the output of [U2](converter.md) in `work/u2/player`). To override it on one machine, set `gate.games.mrb.game_install.path` in Radical's local config. The gate passes the same player to both the PC and Vita builds.

From the Radical checkout, run `python -I tools/gate/gate.py --games mrb --tier fast` for `check`. The full tier also runs [`story-warp`, `pad-tutorial`, `boss-1-3` and `boss-8-4`](playable.md#the-gate-route).

The check route uses `RADICAL_FIXED_DT=60` and MrbDiag seeds `Random` with 1986. Since radical#497, Radical mixes audio on game frames during deterministic runs. Previously the null mixer used wall time, so sound completion and AudioSource creation could shift instance IDs between runs.

### Comparing two builds manually

```
# once per side; RADICAL_ROOT picks the Radical checkout (its build/radical.exe and tools/recovered)
RADICAL_ROOT=<radical side> MRB_RADICAL_WORK=<side dir>/build python -I radical/build.py
RADICAL_ROOT=<radical side> MRB_RADICAL_WORK=<side dir>/build python -I radical/run.py --out <side dir>/run \
    [--compare work/check/unity6-<stamp>]
```

- Needs U0's player (`work/build/player`, or `MRB_PLAYER`) and Radical's schemas (`MRB_SCHEMAS`, default `<radical>/work/typetrees`).
- Rebuild the GameAssembly on each side only when the change touches dn2cpp or `tools/recovered`; otherwise both sides can share one (`--game-assembly`).
- Compare: `<run>/summary.json` (exit code, per scene: MrbDiag's and Radical's exception counts, frame time p50/p99) and `<run>/shots/*.png` (shots at fixed frames per scene, byte-comparable between sides; `--compare` adds a sheet against the Unity 6 player).
- The default route is 5584 frames.

## Result (2026-12-10)

MRB boots in Radical and runs the whole check route: the menu, then levels 1-1, 2-1, 4-3, 4-4, 5-2, 7-2 and 8-4. Each level starts as in Unity: Sergei, the HUD, the chapter card, the enemies. The route takes 5584 frames at 1/60 s of game time each, with exit code 0.

Exceptions per scene, as MrbDiag counts them through `logMessageReceived` (the Unity 6 player: 0 in every scene):

| Scene | Exceptions | Frame work p50 / p99 (ms) |
|---|---|---|
| Menu | 0 | 0.38 / 9.2 |
| Level 1-1 | 2 | 0.45 / 7.8 |
| Level 2-1 | 2 | 0.49 / 4.1 |
| Level 4-3 | 2 | 0.33 / 2.5 |
| Level 4-4 | 2 | 0.32 / 5.5 |
| Level 5-2 | 2 | 0.36 / 2.9 |
| Level 7-2 | 2 | 0.34 / 4.2 |
| Level 8-4 | 2 | 0.34 / 1.1 |

The 2 per level were `Soundbank.ResetSnapshots` and one that reached `GameManager.Start`, both from the AudioMixer gap. Both are gone with the audio changes ("Audio" below), and every scene of the route now has 0. The frame times are from before lights (radical#442). With lights, back to back with main on a quiet PC, they stay within 0.06 ms at p50 in every level (1-1 0.36, 2-1 0.40, 4-3 0.31, 4-4 0.33, 5-2 0.34, 7-2 0.30, 8-4 0.29 ms).

**What the screenshots show:**
- The menu's title (f600, f1200) matches the Unity 6 player's to 0.38/255 per channel, except for "PRESS START", which is text (drawn since radical#454).
- The splash frames (f60 to f240) show the title where Unity shows the splash videos.
- The levels are lit since radical#442: the lit shaders (`Sprites/Diffuse`, `Pixel-Tint Diffuse`) get the scene's directional lights by culling mask, the flat ambient, and one ForwardAdd pass per point or spot light. Mean per-channel difference from the Unity 6 player (check run `unity6-20261210-144931`), f120 / f600:

  | Level | Without lights | With lights | What is left |
  |---|---|---|---|
  | 1-1 | 6.90 / 24.96 | 1.93 / 4.52 | dialogue text; the background light's scripted fade-in is ahead of Unity's (0.60 vs 0.46) at f600 |
  | 2-1 | 11.57 / 11.38 | 1.17 / 0.96 | HUD text |
  | 4-3 | 102.17 / 102.32 | 5.11 / 5.51 | HUD text, sub-pixel camera offset on the striped ground, the tumbleweed at f600 is missing |
  | 4-4 | 32.82 / 32.33 | 23.57 / 23.05 | the camera sits 0.70 units higher than in Unity (`Camera/PauseSprite` at y 0 vs -0.70), so the whole scene is offset |
  | 5-2 | 52.37 / 52.35 | 0.94 / 0.94 | HUD text |
  | 7-2 | 29.92 / 29.80 | 0.87 / 0.78 | HUD text |
  | 8-4 | 62.96 / 60.05 | 0.70 / 23.28 | at f600 Unity dims the screen for a dialogue box, which Radical doesn't draw |

  Text is drawn since radical#454 ("Text" below); the "What is left" column predates it.

How each earlier blocker was found and fixed:

| Seen | Cause | Fix |
|---|---|---|
| dn2cpp: `SteamAPI_RegisterCallback` has no body | U0's Steamworks stubs never took: Cecil's `PInvokeInfo` setter sets `IsPInvokeImpl`, and the code stage cleared the flag before the info, so the methods stayed P/Invokes without bodies. Its check missed them for the same reason. | U0's code stage clears the info first, and its scan flags any `IsPInvokeImpl` (this PR) |
| dn2cpp: `Assembly.GetAssembly(Type)` has no mapping (Rewired) | dn2cpp gap | radical#438 |
| dn2cpp: `SocketsHttpHandler.SendAsync` (XML → HTTP) | XML's URL resolver reaches `HttpClient` | radical#438 |
| dn2cpp: `Steamworks.DllCheck` reaches `FileVersionInfo` | Steamworks' DLL version check | platform pass stub |
| dn2cpp: `[FieldOffset(12)]` on a `ulong` | Steamworks' packed callback structs | platform pass: runtime layout |
| `GameManager.Start`: `SerializationException: Missing metadata` at boot | `SaveData` is `ISerializable` with `Dictionary`s, which Radical's frozen BinaryFormatter can't write | `MrbSaves` (port) |
| about 1 NRE a frame in `Canvas.SendWillRenderCanvases`; no UI after the first failing `Text` | `TextGenerator` had no native handle | radical#439 (an empty layout) |
| MrbDiag counted 0 exceptions | Radical never called `Application.CallLogCallback` | radical#439 |
| `ParticleBlood.Start` and other particle scripts: NREs | dn2cpp dropped `ParticleSystemRenderer`, which MRB's IL never names | radical#440 |
| levels black; `Character.FixedUpdate`: 6548 NREs | no `SpringJoint2D`, so `Character.Start`, and `GameManager.Start` before the fade-in, threw | radical#441 |

## Audio

With radical#445 (Unity's AudioMixer, and scene AudioSources with Play On Awake) and radical#443 (IMA ADPCM), the route runs with 0 exceptions in every scene, and the game is heard for the first time.

- **Why it was silent.** `Soundbank.Start` threw at its first line (`mixer_master.audioMixer` was null), before the game started any sound, so not one `Play` reached the mixer. And the scenes' AudioSources (779 of them, 293 routed to a mixer group, 413 playing on awake, the levels' ambience among them) loaded in Radical as placeholders, so every call the game made on them did nothing. The `GameManager.Start` exception went away with these changes too: radical#446's managed stack shows it was `Soundbank.ChangeSnapshot` (a null `AudioMixerSnapshot`) < `GameManager.EndStart`, which also cut `EndStart` short (`dead_bodies.Clear()`, the `InitPlayers` coroutine). Both now run.
- **The mixers.** 14 AudioMixers: `Master` (18 groups, 7 snapshots, 6 exposed parameters: `musicVol`, `sfxVol` and the music's EQ and low-pass), one per character (berserk snapshots), one per character's hits, the fatalities, and `OutsideWindow`. The game's music and sound options are `SetFloat("musicVol")` and `SetFloat("sfxVol")` (`Toolbox.UpdateVolume`); the pause menu lowers them by 11 dB the same way.
- **What Radical models:** each group's volume, pitch and mute, snapshots and their transitions (one, or the weighted blends the berserk mode and `OutsideWindow` use), exposed parameters, and mixers playing into a group of `Master`. **Not modelled:** the effects. MRB's mixers use a compressor on Master, duck volume on the music and the SFX (sidechained from sends), ParamEQ and low-pass on the music (the pause menu's muffled music), echo on the hits and the `Echo` group, and SFX reverb, chorus, flange, distortion, pitch shifter and high-pass on the characters' berserk and `Aux Crisis Player` chains. Their parameters still move with the snapshots and answer `GetFloat`, but no effect runs, so berserk mode and the crisis don't sound different yet.
- **ADPCM.** 89 clips (footsteps, jumps and landings on stone, metal and carpet, grabs, focus hits) are IMA ADPCM; all 89 decode sample for sample as vgmstream decodes them.

How it was checked (`python -I radical/run.py --wav`, which mixes to `<run>/out.wav` frame by frame and leaves MrbDiag's mute off; `--save` starts from a save with other options):

- The menu's title music in the capture is the clip itself scaled by exactly -4.00 dB, the `Music_mix` group's volume in the default snapshot (least-squares gain 0.6310, residual 2e-9).
- A save with the music volume at 0.5 puts the whole capture 24.08 dB lower, as `Toolbox.UpdateVolume` asks: `Lerp(-80, 0, log10(0.5) + 1)`.

## Text

radical#454 draws legacy uGUI `Text`. MRB's five fonts are dynamic TTF/OTF pixel fonts (all in Unity's Smooth mode); MRB has 1282 `UI.Text` and no TextMesh or GUIText. radical#454 renders their glyphs into each font's texture and lays text out as Unity 6's `TextGenerator` does. On the check route the chapter card is pixel-identical to the Unity 6 player's, and the HUD's name, score and timer match it. The level subtitle ("ABDUCTED", a `Shadow`) and the title's "PRESS START" (size truncation) match since radical#465 and #469. Left: the dialogue's ellipsis (U+2026, not in PIXELA CYR) draws as three of the font's periods, where the player takes it from an operating system font. The Russian chapter titles are sprites, not text.

## Radical main, all together (2026-12-11)

Lights (radical#442), ADPCM and AudioMixer (#443, #445), managed stack traces (#446) and legacy text (#454) were each checked against the Unity 6 player on their own branch. On main `4eb3643`, together, with a GameAssembly built from it (Unity 6 check run `unity6-20261210-144931`):

- 0 exceptions in every scene (Radical's and MrbDiag's counts), exit code 0 over 5584 frames.
- Mean per-channel diff f120 / f600, the per-branch numbers above → main: 1-1 1.93/4.52 → 1.56/4.49, 2-1 1.17/0.96 → 0.35/0.14, 4-3 5.11/5.51 → 4.85/5.25, 4-4 23.57/23.05 → 22.89/22.54, 5-2 0.94/0.94 → 0.40/0.44, 7-2 0.87/0.78 → 0.12/0.12, 8-4 0.70/23.28 → 0.23/22.89; the menu's title f600/f1200 0.33/0.35. The branches add up: nothing got worse together.
- Audio (`--wav`, the menu and 1-1, 40 s): the title music and "Unholy Impacts (lvl1 part A)" loop, and `UI_Chapter_Start` plays at the chapter card; 0 underruns. Without input nothing else sounds on the route.

What was left, and what caused it. All four causes are generic engine gaps, each fixed in Radical with a Unity conformance probe; MRB itself needs no change:

| Seen | Cause | Fix |
|---|---|---|
| 4-4's camera 0.70 units too high; 4-3's and 8-4's slightly off | `CameraFollowing.Start` keeps `StartCoroutine(WaitAndInit())`, which ends at once, and `FixedUpdate` calls `Init()` only while that handle is null. Unity's `StartCoroutine` returns null for a coroutine that ends in its first step; Radical returned a handle, so the camera never followed the player | radical#459 |
| 8-4 at f600: no dialogue box (the "dim" was the box), the timer runs on | every cinematic starts with `SendMessage("Launch", pos)` on `IEnumerator CinematicDialog.Launch` (12 call sites; `FadeInOut` ends levels with `SendMessage("EndLevel")` the same way). Unity runs a message that returns IEnumerator as a coroutine; Radical dropped the enumerator | radical#463 |
| 1-1's subtitle "ABDUCTED" laid out but not drawn; the cinematic captions | both carry a UI `Shadow`. Mesh effects go through `CanvasRenderer`'s UIVertex streams, which were stubs, so the text came out empty | radical#465 |
| the title's "PRESS START" 4% larger (158 x 19 px vs 152 x 18) | the size-40 text on a canvas scaled by 2/3 renders at int(40 x 2/3) = 26 px in Unity; Radical rounded to 27 | radical#469 |

With all four on main (`fbdbcf3e` + radical#459, #463, #465, #469), the route still has 0 exceptions, and f120 / f600 against Unity 6 (main → all four):

| Shot | main | all four |
|---|---|---|
| Menu f600 / f1200 | 0.33 / 0.35 | 0.28 / 0.31 |
| 1-1 | 1.56 / 4.49 | 1.00 / 4.49 |
| 2-1 | 0.35 / 0.14 | 0.35 / 0.14 |
| 4-3 | 4.85 / 5.25 | 0.49 / 2.52 |
| 4-4 | 22.89 / 22.54 | 0.15 / 3.57 |
| 5-2 | 0.40 / 0.44 | 0.40 / 0.44 |
| 7-2 | 0.12 / 0.12 | 0.12 / 0.12 |
| 8-4 | 0.23 / 22.89 | 0.23 / 0.21 |

Left on the sheet: 4-3's bush at f600 (`Renderer.isVisible`, below), 2-1's caption "MARCH 21 1986, 11..." at f120 (a typed `CinematicTextRight`; not drawn yet, not looked into), a 1-pixel black line at the left of 4-3's HUD, 1-1's dialogue ellipsis, and 1-1's light fade timing (Radical's first frame is one frame behind Unity's).

## What Radical lacks for MRB, most important first

1. **AudioMixer effects** ("Audio" above): the mixer's volumes, snapshots and parameters work; its effects don't run.
2. **Two Vorbis clips** (`PL_Wiff_DashKick_Metal_03` and `_04`, 22050 and 24000 Hz) have a setup header no libvorbis VBR mode rebuilds, so they play nothing.
3. **Text leftovers** ("Text" above): the ellipsis draws as three periods; on the Vita, glyphs render the first time they appear (prewarm during load) and every dirty font texture re-uploads whole (partial uploads).
4. **`VideoPlayer`**: the splash logos don't play, so menu frames f60 to f240 differ. The user doesn't need the intro video.
5. **Smaller ones:**
   - `Application.unityVersion` is hard-coded `6000.0.60f1`.
   - `Renderer.isVisible` is always true. This is 4-3's missing bush ("tumbleweed") at f600: `Twilight` recycles its parallax decor (trees, lamps, the bush) only once a sprite is off screen and `!isVisible`, so in Radical they scroll away for good. A first try at real visibility (culled-in last frame) brought the decor back but also changed the game: `Player`'s spawn check teleports Sergei 13 units left when `!is_visible`, so he ran in from the edge where Unity's stands still. When the player's sprite first counts as visible differs from Unity's; not solved yet.
   - Coroutines waiting on `yield return null` resume in the order they last yielded in Unity, and in the order they were started in Radical (the conformance probe `message-coroutine-order`). Not seen to matter on the route.
   - Lights: the `ForwardAdd` and `VERTEXLIGHT_ON` variants aren't prewarmed, lit sprites don't batch, and the legacy `Vertex` pass (`Alpha-VertexLit`) isn't drawn (radical#442 "Left").
   - Only `SpringJoint2D` among the 2D joints, and joints don't break.
   - `Graphics.BlitMultiTap` is a stub: Standard Assets' `Blur` (on the main camera during berserk and delirium) gets nothing from its four-tap downsample. Found in the full-story runs ("U0 and U2" in playable.md).
   - `persistent_calls.py` finds none of the menu's `EventTrigger` calls in this 5.3-upgraded data. Harmless now, because dn2cpp keeps every method of the game's assemblies, but it would matter under `--trim-reflection` (the Vita).

Playing the whole game (MrbPlay, input scripts, saves, the level-by-level status) and playing it yourself (`radical/play.py`): [playable.md](playable.md).
