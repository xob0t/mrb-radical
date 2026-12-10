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

The 2 per level are `Soundbank.ResetSnapshots` (the AudioMixer gap) and one `GameManager.Start` exception (gap 5). The frame times aren't comparable with Unity yet: the lit sprites, which are most of what a level draws, take a cheap path while Radical has no lights.

**What the screenshots show:**
- The menu's title (f600, f1200) matches the Unity 6 player's to 0.38/255 per channel, except for "PRESS START", which is text.
- The splash frames (f60 to f240) show the title where Unity shows the splash videos.
- The levels draw everything unlit: the HUD's sprites, the chapter card, the sky and sun of 4-3. Every sprite that uses MRB's lit shaders (`Sprites/Diffuse`, `Pixel-Tint Diffuse`) is black, which is the characters and most of each level's scenery, and no text is drawn.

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

## What Radical lacks for MRB, most important first

1. **Lights** (the biggest visual gap: every lit sprite is black). Radical has no `Light` component: lights load as placeholders, and every `Light` icall is a stub. `RenderSettings.ambientMode`/`ambientLight` and `QualitySettings.pixelLightCount` are stubs too. The renderer draws only the `Always` and `ForwardBase` passes, with no light uniforms, so MRB's `Sprites/Diffuse` ForwardBase pass sees no light and no ambient and draws black. What MRB needs:
   - **ForwardBase.** Per renderer, the main directional light by culling mask, which takes per-renderer layer selection: each level has two directional lights split by culling mask, "World Light" on every layer but one and "World Light - Background" on that layer alone. Also flat ambient as SH (`unity_SHA*`) and up to 4 vertex point lights (`VERTEXLIGHT_ON`, `unity_4LightPos*`, `unity_LightColor`).
   - **ForwardAdd.** One additive pass per pixel light (`POINT`/`SPOT`/`DIRECTIONAL` keywords, `_LightColor0`, `_WorldSpaceLightPos0`, `unity_WorldToLight`), and Unity's attenuation and spot textures (`_LightTexture0`, `_LightTextureB0`). Levels 4-3, 4-4 and 5-2 use ForcePixel point and spot lights; 5-2 has 68 point lights and 24 spots.
   - **The sprite fast paths.** `submit_plain_sprite_draw` and the cached `PassDrawPlan`s assume per-material uniforms; lit draws need per-draw light uniforms and a pass per light.
   - **The Light API** (`intensity`, `range`, `color`, `type`, `cullingMask`, `renderMode`): the game sets intensity and range every frame (flicker).
2. **Legacy uGUI `Text`.** There is no text anywhere: "PRESS START", the chapter subtitle, the HUD's score, timer and name, the dialogue. MRB's five fonts are dynamic TTF/OTF pixel fonts. That needs a glyph rasterizer for `Font` assets (`Font.RequestCharactersInTexture`, `GetCharacterInfo`, a font texture) and `TextGenerator`'s layout: alignment, wrapping, rich text, best fit, line spacing. radical#439 only stops the exceptions. It's font rasterization, so it needs the user's go-ahead first.
3. **AudioMixer.** `AudioMixerGroup.audioMixer`, `AudioMixer.SetFloat` and snapshots (`AudioMixerSnapshot` has no class in Radical) are stubs. MRB's `Soundbank.Start` and `ResetSnapshots` throw: one of the 2 exceptions per level. The game's music and sound volumes go through the mixer. The runs are silent, so this wasn't listened to.
4. **Audio codecs.** IMA ADPCM clips aren't decoded (footsteps, grabs, landings: about 20 clips), and one Vorbis clip's setup header isn't supported.
5. **One `GameManager.Start` exception per level**, the other of the 2. Its cause isn't found yet: a dn2cpp build gives exceptions no managed stack trace in Radical's log, and dn2cpp's `--shadow-stack` frames aren't read by Radical's exception formatter. That's a tooling gap worth closing on its own.
6. **`VideoPlayer`**: the splash logos don't play, so menu frames f60 to f240 differ. The user doesn't need the intro video.
7. **Smaller ones:**
   - `Application.unityVersion` is hard-coded `6000.0.60f1`.
   - `Renderer.isVisible` is always true.
   - Only `SpringJoint2D` among the 2D joints, and joints don't break.
   - `persistent_calls.py` finds none of the menu's `EventTrigger` calls in this 5.3-upgraded data. Harmless now, because dn2cpp keeps every method of the game's assemblies, but it would matter under `--trim-reflection` (the Vita).

Not tried: driving input. The route loads the scenes and lets them run, as U0's check does.
