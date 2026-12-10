# Upgrading the game to Unity 6000.3 (U0)

`python -I tools/upgrade/pipeline.py all|rip|shaders|code|project|build|check` turns your installed Mother Russia Bleeds (Unity 5.3.6p5, Mono) into a Unity 6000.3.23f1 Windows x64 Mono player. The game folder is only read. Everything goes under the main checkout's `work/`, which worktrees share.

Each stage caches its output and redoes only what changed:

| Stage | Output | Time | What it does |
|---|---|---|---|
| `rip` | `work/rip` | 115 s | AssetRipper 2.0.0 (the kit's) exports the game as a 5.3 Unity project |
| `shaders` | `work/shaders` | 6 s | The game's compiled shaders as 6000.3 ShaderLab source |
| `code` | `work/code/managed` | 5 s | The game's assemblies rewritten for 6000.3; fails on any unresolved reference |
| `project` | `work/project` | 20-40 s | The export plus the repair rules, the plugins and the build script |
| `build` | `work/build/player` | | The 6000.3 editor imports the project in batch mode and builds the player |
| `check` | `work/check/<run>` | 20 s | Runs a player through a route of scenes on a hidden desktop and takes screenshots |

Where things are found: the game through Steam's library folders (or `MRB_GAME`), the editors through Unity Hub's editor list or the standard install folders (or `MRB_UNITY_6000_3_23f1`, `MRB_UNITY_5_3_6p5`), the kit through `VITA_PORT_KIT_HOME` or `%LOCALAPPDATA%\vita-port-kit`, and the earlier Vita port through `MRB_LEGACY_PORT` or a sibling checkout (`tools/upgrade/paths.py`).

Every repair is a rule on the exported files or the game's own data, not an editor feature, so a converter that replaces the editor step (plan.md, U2) can reuse it. The editor only imports and builds.

## Why one hop

The 6000.3 editor imports the 5.3 export directly. AssetRipper exports serialized for the game's own version, and the editor's upgraders run on import. The installed 2018.2 and 2020.3 editors could serve as a middle hop, but each hop is another hour of import and another Unity tool in the pipeline, which U2 is meant to remove. The pipeline therefore goes direct unless a measurement shows the direct import loses something the rules can't repair. Nothing like that has been measured so far (see "What the editor changes on import" for what to look for).

## rip

AssetRipper's free GUI build runs headless (`--headless --port`) and is driven through its web API: `/Settings/Update`, `/LoadFolder` on the game's `_Data` folder, `/Export/UnityProject`. The settings are in `rip.SETTINGS`: DLLs exported unrenamed, placeholder (dummy) shaders, PNG textures, sprites kept in their textures' importer settings. A stamp of the game's data files (name, size, date; not `output_log.txt`), AssetRipper's executable and the settings makes a rerun a no-op. The export holds 9294 assets in 1.2 GB.

## shaders

The game ships its 103 shaders compiled only, and AssetRipper exports placeholders. The earlier Vita port's translator (`mother-russia-bleeds-vita/tools/shaders/translate.py`) rebuilds them from their Direct3D 9 programs. That port is GPL, so the stage runs the translator as a separate program with its own environment, writing into `work/shaders-53`, and none of its code is in this repo. The translator writes for 5.3/2018.2 and the PS Vita. `tools/upgrade/shaders.py` then applies fresh rules for 6000.3:

1. **Only the game's SubShader stays.** The translator appends PS Vita SubShaders: one-pass lit sprites, an overdraw counter, and an empty stand-in for the GrabPass shaders. It also adds an `LOD` to the first SubShader. Each 5.3 shader has one SubShader, and its `m_Script` is read with UnityPy to keep or drop the LOD as the game had it.
2. **`psp2` goes from renderer pragmas.** Unity 6 has no such renderer.
3. **Renamed built-ins get their new names.** Every translation declares the engine uniforms that 5.3 didn't declare in `UnityShaderVariables.cginc`, so a stale name compiles and silently reads zero. `_LightMatrix0` became `unity_WorldToLight` in 5.4; without the rename, the point and spot lights' falloff (44 uses in the lit sprite shaders) would read a zero matrix. The table also covers `unity_World2Shadow`, `_Object2World`, `_World2Object` and the `glstate_matrix_*` names.
4. **Uniforms Unity no longer sets become constants.** `unity_ColorSpaceLuminance` has been a `#define` per colour space in `UnityCG.cginc` since 5.6 (94 uses). The game is Gamma.
5. **`// UNITY_SHADER_NO_UPGRADE`** keeps the editor's shader upgrader out.

The stage fails if any 5.3 name from the table is left. The project stage puts each translation over its placeholder, keeping the placeholder's `.meta`. Placeholders are matched by asset name. Same-named assets (three `Sprites/Diffuse`) follow AssetRipper's `_0` naming in data-file and path-ID order, checked against the shader name each placeholder carries.

## code

`tools/upgrade/code` is a Mono.Cecil tool (the kit's Cecil 0.10 and .NET 8), driven by `retarget.json`. Unity's own API updater (AssemblyUpdater/ScriptUpdater) is not used, and the editor never gets `-accept-apiupdate`.

1. **uGUI is compiled from source.** The game's uGUI references are checked against the uGUI the player will run: `com.unity.ugui` 2.0.0, from the 6000.3 editor's built-in packages, compiled with Roslyn against the player's modules.
2. **The port's own assemblies are compiled.** MrbCompat (`tools/upgrade/compat`) and MrbDiag (`tools/diag`) are built against the Windows x64 Mono player's `UnityEngine.*Module.dll` and its `unityjit-win32` class libraries (.NET Framework API).
3. **The game's assemblies are rewritten.** The inputs are Assembly-CSharp, -firstpass, Rewired_Core and Rewired_Windows_Lib:
   - **Renames:** Assembly-CSharp becomes MRB.Game and -firstpass becomes MRB.Firstpass, since Unity reserves the names. Rewired looks up the game's types with `Type.GetType("..., Assembly-CSharp, ...")`, so those two string literals in Rewired_Core are renamed too.
   - **Member rules:** `Camera.hdr` becomes `allowHDR` (3 sites). `Graphics.DrawProceduralIndirect(MeshTopology, ComputeBuffer, int)`, 5.3's immediate draw, becomes `DrawProceduralIndirectNow` (2). `MovieTexture.Play`, `duration` and `audioClip` go to `MrbCompat.Movies` (5).
   - **Type rules:** MovieTexture becomes Texture. GUIText, GUITexture and GUIElement become MrbCompat's stand-ins.
   - **Steamworks:** its 862 P/Invokes into CSteamworks, sdkencryptedappticket and kernel32 (`DllCheck`) become methods that return defaults and clear their out arguments. `SteamAPI.Init` answers false, and nothing loads a Steam library. The game also only adds its Steam `PlatformManager` when it finds `steam_api*.dll` in the working directory, and the Unity 6 player ships none.
   - **Scopes:** every type reference points at the assembly that defines it in the target. UnityEngine's facade becomes the module, mscorlib 2.0.5.0 becomes 4.0, and System.Core 3.5's delegates move to mscorlib. Unused references go.
4. **The check.** Every type and member reference must resolve in the target, none may resolve to an `[Obsolete(error: true)]` member, and only Rewired's SDL2 P/Invokes (Linux and macOS only) may remain. Every rule must match at least once. Otherwise the stage fails and writes nothing.

`MrbUpgrade scan` lists what assemblies use that the target lacks. On the shipped DLLs it found only the items above, plus no references to `(UnityUpgradable)` members.

## project

The export is mirrored into `work/project` with the rules' overlay (`tools/upgrade/project.py`). A manifest (`work/project/mrb-sync.json`) records what was last written for each file. A file is rewritten only when its source changes, so files the editor upgraded in place (`.meta` files, settings) stay upgraded, and a rerun reimports only what the rules changed. The rules, in order (`tools/upgrade/rules`):

- **plugins**: the rewritten DLLs replace the export's. MRB.Game and MRB.Firstpass keep the GUIDs of Assembly-CSharp's and -firstpass's `.meta`, since scenes reference a DLL script as {MD4 file ID of namespace and class, DLL GUID}. MrbCompat and MrbDiag get stable GUIDs. These are left out, since no asset or kept assembly uses them: Assembly-UnityScript (empty), XInputDotNetPure, SonyNP, SonyPS4CommonDialog, UnityEngine.Networking and AssetRipper's System.Runtime facades. An exported plugin without a rule stops the stage. **Script execution orders:** the game's `MonoScript.m_ExecutionOrder` values, read from its `globalgamemanagers.assets`, go into the plugins' `.meta`: Rewired.InputManager −32000, GameManager −1000, Rewired's OnGUIHelper −31990, and Standard Assets' CrossPlatformInputManager −1010 and TiltInput −1001.
- **shaders**: above.
- **wav headers**: AssetRipper writes 89 of the 147 wav clips with RIFF and data sizes of 0. Their sizes are set from the file length.
- **duplicate ids**: in `GlobalObject.prefab` AssetRipper gave two pairs of uGUI components the same file ID. The second of each pair gets a new ID. Each reference goes to the document it meant: the one on the referrer's own GameObject; else the one whose class fits the field's declared type, read from the assemblies by `MrbUpgrade types` and looking one level into struct fields such as Selectable's `m_Navigation`; else the one whose GameObject name shares a word with the field name. Anything left ambiguous stops the stage.
- **removed components**: the 47 GUILayer components, one per camera, go together with their GameObjects' references to them. Unity removed GUILayer in 2019.3, and it only drew GUIText/GUITexture, which the game doesn't have.
- **movies**: the two splash logos (Ogg Theora, 650×650) move to `Resources/MrbMovies` as VideoClips. A RenderTexture asset of the same name and size takes each one's place, and the Menu scene's `SplashScreen.movies` points at the RenderTextures. `MrbCompat.Movies.Play` plays the clip into its RenderTexture with a VideoPlayer, with sound through an AudioSource of its own so the listener volume applies. `duration` is the clip's length. `audioClip` is null, so the game's own `AudioSource.Play` of it plays nothing.
- **sprites**: every Sprite of the game is read with UnityPy and compared with the exported importer settings. A 5.3 Sprite has no `m_Pivot` (it came in 5.4.2), so its pivot is `0.5 + m_Offset / rect size`. AssetRipper writes the centre for every single sprite, which got 279 pivots wrong: held weapons, doors and props pivoted at their feet, thrown heads. The game's import also scaled 20 oversized textures down, which left their sprite a fraction of a texel short (Paralax: 2041.69 of 2048). Those become a one-sprite sheet at the game's rect under file ID 21300000, the ID of a single sprite. Textures are matched by name and size. The 66 same-named ones are told apart by their pixels, the closest wins. All 13,905 sprites on 3,915 textures match. No sheet sprite differed.
- **project settings**: AssetRipper exports an empty `m_BuildTargetBatching`, which leaves Standalone with dynamic batching off. The game's BuildSettings say `enableDynamicBatching: 1`, so it gets static and dynamic batching. The legacy Input Manager stays the active input handler. Quality: Standalone's default stays 5 (Fantastic: 4 pixel lights, vsync), as exported.
- **packages**: `com.unity.ugui` 2.0.0 is added to AssetRipper's manifest of built-in modules.
- **editor settings**: at most two import worker processes, since the PC is shared. This changes how the editor imports, not what it builds.
- **editor scripts**: `tools/upgrade/unity/MrbBuild.cs` goes into `Assets/Editor/MrbUpgrade`.

## build

`Unity.exe -batchmode -nographics -quit -projectPath work/project -buildTarget win64 -job-worker-count 5 -executeMethod MrbBuild.Windows -mrbOut work/build/player.new -logFile work/logs/editor-build.log`, at below-normal priority. `MrbBuild.Windows` sets the build configuration only: Mono, API level .NET Framework (the game's BinaryFormatter saves), x64, no splash screen (the shipped game had none), and the player log. It builds the enabled scenes of the build settings in their order (49, Menu first). The stage refuses to start while another editor holds the project's lock.

## check

`check` (`tools/upgrade/check.py`) runs a player on its own desktop with `hidden_launch.py` (from rubinite-radical): below-normal priority, in a kill-on-close job. It runs muted and windowed at 1280×720, through a route of scenes (`--scenes "Menu@60,240;Level 1-1@120,600"`: each scene and the frames after its load to shoot). MrbDiag (`tools/diag/MrbDiag.cs`) drives it:

- it loads each scene with `SceneManager.LoadScene`;
- game time advances 1/60 s a frame (`Time.captureFramerate`), so frame N of a scene is the same game time in every player;
- it counts exceptions and errors per scene into `diag.json`;
- it quits after the last shot.

The same source compiles against 6000.3's modules and against 5.3's UnityEngine (`UNITY_5_3`), and for U1 it runs unchanged under Radical (`-mrb-no-shots`, since Radical takes its own).

The run guards the user's real state:

- **Working directory:** the run folder. The game writes `Savegame.nekro` to its working directory and looks for `steam_api*.dll` there, so the user's save is never opened and Steam is never used.
- **Log:** `-logFile` puts it in the run folder.
- **PlayerPrefs:** the registry key `HKCU\Software\Le Cartel Studio\Mother Russia Bleeds`, which the real game uses too, is saved, emptied so every run starts from the same defaults, and put back exactly. A backup in `work/check` survives a crash of the script and is restored by the next run.
- **Real save and LocalLow:** the real `Savegame.nekro` and the LocalLow folder are hashed before and after the run. A change is reported and undone.
- **Other copies of the game:** the run waits while another Mother Russia Bleeds process is running and never touches it.

**Reference captures (`check --real`)** run the real 5.3 game: a copy in `work/real-game` (`realgame.py`), without the user's save and without the Steam libraries. MrbDiag is compiled for 5.3, and the copy's Assembly-CSharp gets one call to `MrbDiag.Boot.Start()` at the start of `Toolbox.Awake`, because the 5.3 player only runs the `[RuntimeInitializeOnLoadMethod]`s its build listed. `SteamAppId`/`SteamGameId` are set too. The real game and the Unity 6 player take the same route, and `tools/upgrade/sheet.py <run> <run>` puts their shots side by side.

Loading a level straight from the menu with `SceneManager.LoadScene` works in the real game: Sergei spawns, the HUD and the level's intro dialogs run, and no exception is logged (default route, 8 scenes, 0 exceptions).

## 5.3 features Unity 6 dropped or changed, and how each is handled

| 5.3 | In MRB | Handling |
|---|---|---|
| MovieTexture | 2 splash logos (Menu) | VideoClip + RenderTexture + `MrbCompat.Movies` (movies rule, code rules) |
| GUIText, GUITexture, GUIElement | none in the data; Rewired's logger, a Rewired demo and a Standard Assets demo menu reference them in code | type rules to `MrbCompat` stand-ins (MonoBehaviours that are never in a scene) |
| GUILayer | on all 47 cameras | removed (removed components rule) |
| `Camera.hdr` | 3 image effects | member rule to `allowHDR` |
| `Graphics.DrawProceduralIndirect` (immediate) | DepthOfField image effect | member rule to `DrawProceduralIndirectNow` |
| Legacy particles, legacy networking (NetworkView), ProceduralMaterial | none | nothing to do |
| uGUI in `UnityEngine.UI.dll` | all UI | `com.unity.ugui` package; the editor maps the 5.3 uGUI script references to the package's |
| Direct3D 9 shader programs, 5.3 built-in names | 103 shaders | translated source + shaders rules |
| `_LightMatrix0`, `unity_ColorSpaceLuminance` set by the engine | lit sprites, image effects | shader renames and constants |
| Old prefabs (class 1001) | 196 prefab instances in scenes | the editor converts them on import |
| `apiCompatibilityLevel` .NET 2.0 | BinaryFormatter saves | .NET Framework (4.x) in MrbBuild |
| Resolution dialog | hidden by default in the game | gone in Unity 6; nothing to do |

## What the editor changes on import

U2 has to reproduce these without the editor. The list comes from the 5.3 data and from what the 6000.3 editor is known to do. The first full import will confirm it, by diffing `work/project` against what the project stage wrote (the manifest).

- `.meta` files: TextureImporter (`serializedVersion 2`, `fileIDToRecycleName`, 5.3 `textureFormat` codes) becomes the 6000.3 form (`internalIDToNameTable`, per-platform settings), and PluginImporter, AudioImporter and NativeFormatImporter likewise.
- uGUI script references `{fileID: <MD4>, guid: f5f67c52d1564df4a8936ccd202a3bd8}` (5.3's UnityEngine.UI.dll) become references to the package's MonoScripts, through `com.unity.ugui/PackageConversionData.json`.
- Old prefab instances (class 1001, `m_PrefabParentObject`/`m_PrefabInternal`) become PrefabInstances (`m_CorrespondingSourceObject`, `m_PrefabInstance`).
- Scenes' LightingDataAsset (49, from 5.3's Enlighten) and LightmapSettings get upgraded or dropped. The game's lights are realtime.
- ProjectSettings files are rewritten in the 6000.3 form.
- AssetRipper's `AudioMixerPostprocessor` editor script, which is part of the export, restores the audio mixers' effect parameter names on import by calling an editor-internal method. U2 needs those names from another source.

## Status

- Done: rip, shaders, code, project. The real game's reference captures on PC: default route, 8 scenes, 0 exceptions.
- Blocked: build. The 6000.3 editor on this PC has no license entitlement (`No valid Unity Editor license found`, exit 198). A Unity Hub sign-in with an active license is needed, and then the build and the Unity 6 checks run.
