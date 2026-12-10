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
- **Saves:** `SaveData.Save` and `Load` call `BinaryFormatter.Serialize` and `Deserialize`. Radical's BinaryFormatter is frozen and handles neither `ISerializable` nor `Dictionary`, and `SaveData` is both. Those two calls go to `MrbRadical.MrbSaves` (`radical/compat/MrbSaves.cs`), the port's own format for the same fields. The game still opens `Savegame.nekro` in its working directory. A file in another format, such as the real game's save, is refused the way `Load` already handles a bad file: the game starts from defaults. Radical runs the game in its own sandboxed working directory (`<run>/work/run`), so neither the real save nor the U0 player's is opened.

## Running the route

`radical/run.py` runs `radical.exe` hidden and silent (`RADICAL_WINDOW=hidden`, `RADICAL_AUDIO=null`), at idle priority, with game time at 1/60 s a frame (`RADICAL_FIXED_DT=60`), on the check route `tools/upgrade/check.py` uses. MrbDiag drives it unchanged:

- `radical.exe` passes everything after `--` to the game without reading it, and the game gets it from `Environment.GetCommandLineArgs`;
- MrbDiag's shots go through `ScreenCapture.CaptureScreenshot`, at 1280x720 (MrbDiag's `Screen.SetResolution`), named as in a check run, so `tools/upgrade/sheet.py` pairs them with the Unity 6 player's;
- its exception and error counts come through `Application.logMessageReceived`, as in Unity. That includes the exceptions Radical catches around a script call.

`summary.json` in the run folder has, per scene, MrbDiag's counts, the exceptions Radical logged, and the frame time p50/p99 (`frames.tsv`'s `work_ms`, leaving out the first 10 frames after a load).

The Radical it needs: `main` plus radical#438 (dn2cpp: `Assembly.GetAssembly`, no HTTP behind XML), #439 (Unity APIs: `GameObject.Find`, `ScreenCapture`, `logMessageReceived`, input, `TextGenerator`), #440 (dn2cpp keeps the engine classes in the data) and #441 (`SpringJoint2D`). With `main` alone, the transpile stops on `Assembly.GetAssembly`.

### For gate tools (A/B of a Radical change)

The route is deterministic: game time is 1/60 s a frame and MrbDiag seeds `Random` (1986). A/B of a Radical change:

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

radical#454 draws legacy uGUI `Text`. MRB's five fonts are dynamic TTF/OTF pixel fonts (all in Unity's Smooth mode); MRB has 1282 `UI.Text` and no TextMesh or GUIText. radical#454 renders their glyphs into each font's texture and lays text out as Unity 6's `TextGenerator` does. On the check route the chapter card is pixel-identical to the Unity 6 player's, and the HUD's name, score and timer match it. Left: the level subtitle ("ABDUCTED") is laid out but stays hidden at f120 (it looks like game-side state, not text); the menu's world-space "PRESS START" is about 4% wider than the player's; the dialogue's ellipsis (U+2026, not in PIXELA CYR) draws as three of the font's periods, where the player takes it from an operating system font. The Russian chapter titles are sprites, not text.

## What Radical lacks for MRB, most important first

1. **AudioMixer effects** ("Audio" above): the mixer's volumes, snapshots and parameters work; its effects don't run.
2. **Two Vorbis clips** (`PL_Wiff_DashKick_Metal_03` and `_04`, 22050 and 24000 Hz) have a setup header no libvorbis VBR mode rebuilds, so they play nothing.
3. **Text leftovers** ("Text" above): the 1-1 subtitle "ABDUCTED" stays hidden at f120, the menu's world-space "PRESS START" is about 4% wider, the ellipsis draws as three periods; on the Vita, glyphs render the first time they appear (prewarm during load) and every dirty font texture re-uploads whole (partial uploads).
4. **`VideoPlayer`**: the splash logos don't play, so menu frames f60 to f240 differ. The user doesn't need the intro video.
5. **Smaller ones:**
   - `Application.unityVersion` is hard-coded `6000.0.60f1`.
   - `Renderer.isVisible` is always true.
   - 4-4's camera sits 0.70 units higher than in Unity, so the level is offset vertically, the largest difference left in a lit level. Not looked into yet. The cause is probably in the camera-follow code.
   - 8-4 at f600: Unity dims the screen behind a dialogue box, and Radical draws neither (maybe tied to the missing text).
   - 4-3 at f600: a tumbleweed Unity shows isn't drawn.
   - Lights: the `ForwardAdd` and `VERTEXLIGHT_ON` variants aren't prewarmed, lit sprites don't batch, and the legacy `Vertex` pass (`Alpha-VertexLit`) isn't drawn (radical#442 "Left").
   - Only `SpringJoint2D` among the 2D joints, and joints don't break.
   - `persistent_calls.py` finds none of the menu's `EventTrigger` calls in this 5.3-upgraded data. Harmless now, because dn2cpp keeps every method of the game's assemblies, but it would matter under `--trim-reflection` (the Vita).

Not tried: driving input. The route loads the scenes and lets them run, as U0's check does.
