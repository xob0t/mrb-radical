# Upgrading the game to Unity 6000.3 (U0)

`python -I tools/upgrade/pipeline.py all|rip|shaders|code|project|build|check` turns your installed Mother Russia Bleeds (Unity 5.3.6p5, Mono) into a Unity 6000.3.23f1 Windows x64 Mono player. The game folder is only read. Everything goes under the main checkout's `work/`, which worktrees share.

Each stage caches its output and redoes only what changed:

| Stage | Output | Time | What it does |
|---|---|---|---|
| `rip` | `work/rip` | 115 s | AssetRipper 2.0.0 (the kit's) exports the game as a 5.3 Unity project |
| `shaders` | `work/shaders` | 6 s | The game's compiled shaders as 6000.3 ShaderLab source |
| `code` | `work/code/managed` | 5 s | The game's assemblies rewritten for 6000.3; fails on any unresolved reference |
| `project` | `work/project` | 25-45 s | The export plus the repair rules, the plugins and the build script |
| `build` | `work/build/player` | 4.1 min first, 1.2-3.4 min after | The 6000.3 editor imports the project in batch mode and builds the player (49 scenes, 2.9 GB of data) |
| `check` | `work/check/<run>` | 95 s | Runs a player through a route of scenes on a hidden desktop, silent, and takes screenshots |

Where things are found: the game through Steam's library folders (or `MRB_GAME`), the editors through Unity Hub's editor list or the standard install folders (or `MRB_UNITY_6000_3_23f1`, `MRB_UNITY_5_3_6p5`), the kit through `VITA_PORT_KIT_HOME` or `%LOCALAPPDATA%\vita-port-kit`, and the earlier Vita port through `MRB_LEGACY_PORT` or a sibling checkout (`tools/upgrade/paths.py`).

Every repair is a rule on the exported files or the game's own data, not an editor feature, so a converter that replaces the editor step (plan.md, U2) can reuse it. The editor only imports and builds.

## Why one hop

The 6000.3 editor imports the 5.3 export directly. AssetRipper exports serialized for the game's own version, and the editor's upgraders run on import. The installed 2018.2 and 2020.3 editors could serve as a middle hop, but each hop is another hour of import and another Unity tool in the pipeline, which U2 is meant to remove. The pipeline therefore goes direct unless a measurement shows the direct import loses something the rules can't repair. Nothing like that turned up: every difference the side-by-side check found came from the export (AssetRipper) or from 5.3 → 6000.3 behaviour, and each has a rule below; no hop was needed.

## rip

AssetRipper's free GUI build runs headless (`--headless --port`) and is driven through its web API: `/Settings/Update`, `/LoadFolder` on the game's `_Data` folder, `/Export/UnityProject`. The settings are in `rip.SETTINGS`: DLLs exported unrenamed, placeholder (dummy) shaders, PNG textures, sprites kept in their textures' importer settings. A stamp of the game's data files (name, size, date; not `output_log.txt`), AssetRipper's executable and the settings makes a rerun a no-op. The export holds 9294 assets in 1.2 GB.

## shaders

The game ships its 103 shaders compiled only, and AssetRipper exports placeholders. The earlier Vita port's translator (`mother-russia-bleeds-vita/tools/shaders/translate.py`) rebuilds them from their Direct3D 9 programs. That port is GPL, so the stage runs the translator as a separate program with its own environment, writing into `work/shaders-53`, and none of its code is in this repo. The translator writes for 5.3/2018.2 and the PS Vita. `tools/upgrade/shaders.py` then applies fresh rules for 6000.3:

1. **Only the game's SubShader stays.** The translator appends PS Vita SubShaders: one-pass lit sprites, an overdraw counter, and an empty stand-in for the GrabPass shaders. It also adds an `LOD` to the first SubShader. Each 5.3 shader has one SubShader, and its `m_Script` is read with UnityPy to keep or drop the LOD as the game had it. Inside the game's SubShader it adds passes of its own, named `MRB_...` (fused berserk and delirium passes for the Vita: `LensDistortionBlur`'s `MRB_BERSERK` and `MRB_BERSERK_TINT`, `Wiggle`'s `MRB_DELIRIUM`); they go too, which leaves each shader with the game's passes (1 and 2). `LensDistortionBlur` blits with pass -1, every pass, so a kept `MRB_BERSERK` drew a flat grey frame over the berserk and delirium effects on PC.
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
- **movies**: the two splash logos (Ogg Theora, 650×650) move to `Resources/MrbMovies` as VideoClips. The importer transcodes them to VP8, because the 6000.3 player can't play the Theora stream itself ("VideoPlayer cannot play clip"). A RenderTexture asset of the same name and size takes each one's place, and the Menu scene's `SplashScreen.movies` points at the RenderTextures. `MrbCompat.Movies` makes and prepares a VideoPlayer for each clip before the first scene, so `Play` starts at once as a MovieTexture did. `duration` is the clip's length and `audioClip` is null (the VideoPlayer's own AudioSource plays the sound). Known gap: the transcoded LECARTEL clip comes out 0.12 s long, so that logo flashes by; Devolver's plays in full.
- **lighting**: the game has no baked lighting (ambient flat black, no lightmaps), and 457 lights are Mixed, the 5.3 default, which with nothing baked rendered in real time. In 6000.3 those lights lit nothing: Level 5-2 was black and every lit sprite dark. Mixed lights become Realtime. LightmapSettings drops its LightingDataAsset reference and baked lightmaps, and the 49 LightingData assets (5.3 Enlighten data, "incompatible with the current Unity version", which was all 49 of the first build's warnings) are left out.
- **cameras**: a camera that draws first (the lowest depth, full screen, to the screen) with "Don't Clear" clears to black instead (Level 4-4, 7-2). 6000.3 starts the camera's intermediate texture undefined, where 5.3 kept the last frame; the backgrounds cover the screen, so black is what 5.3 showed. On this PC's Direct3D 11 the rule changes nothing visible; it keeps the frame defined (on the Vita these scenes were black).
- **animators**: synced animator layers get back the per-state motions AssetRipper drops (`m_Motions: []`). Six controllers have one: the HUD avatar's hurt faces, LifeGauge's poisoned states, and the four characters' hurt idles. They are read from the game's compiled controllers: state constants by CRC32 of the name, one blend tree per motion set. Same-named clips (each character's `IdleHurt`) are told apart by the sprites they show. 11 state motions, 1 blend tree. Without the rule those clips and their sprites weren't even built.
- **clips**: 5.3 stores an animation binding as a CRC32 of the property path, and AssetRipper writes `script_0x<CRC>_…` placeholders for script fields. The rule names them by the CRC32 of the bound script class's serialized fields: 174 curves in 78 clips, all uGUI `Image.m_Sprite` sprite swaps. Without it, the chapter cards' blood drops stood still, drawn as blocks under the title.
- **sprites**: every Sprite of the game is read with UnityPy and compared with the exported importer settings.
  - A 5.3 Sprite has no `m_Pivot` (it came in 5.4.2), so its pivot is `0.5 + m_Offset / rect size`. AssetRipper writes the centre for every single sprite, which got 279 pivots wrong: held weapons, doors and props pivoted at their feet, thrown heads.
  - The game's import also scaled 20 oversized textures down, which left their sprite a fraction of a texel short (Paralax: 2041.69 of 2048). Those become a one-sprite sheet at the game's rect under file ID 21300000, the ID of a single sprite.
  - In sheets, AssetRipper writes each sprite's trimmed texture rect where the game has the sprite's own rect. The rule writes the game's rects and pivots (7726 sheet sprites), so `Sprite.rect` and bounds are the game's.
  - AssetRipper also writes each sprite's mesh as a custom outline, and for trimmed sprites it is misplaced. Level 4-4's Rails1 has opaque rows at +30..+86 and −58..−2 pixels from its centre, but its outline at +14..+74 and −74..−14, so the rails' bright edges were cut off. 5.3 had no custom outlines and made each mesh from the alpha, so the outlines are removed (3915 textures) and 6000.3 does the same.
  - Textures are matched by name and size. The 66 same-named ones are told apart by their pixels, the closest wins. All 13,905 sprites on 3,915 textures match.
- **names**: Unity names an imported texture or audio clip after its file, and AssetRipper suffixes same-named files (`Trophy_TheClaw_0.png`) and replaces commas with `_`. 187 files move into `MrbSameName<n>/` folders under their game names, and 1 audio clip gets its comma back, each with its `.meta`, so GUIDs and references stay. After the rule, every asset name of the 5.3 build is in the 6000.3 build, except the movie's separate audio clip, which is part of the VideoClip now.
- **project settings**: AssetRipper exports an empty `m_BuildTargetBatching`, which leaves Standalone with dynamic batching off. The game's BuildSettings say `enableDynamicBatching: 1`, so it gets static and dynamic batching. The legacy Input Manager stays the active input handler. Quality: Standalone's default stays 5 (Fantastic: 4 pixel lights, vsync), as exported.
- **packages**: `com.unity.ugui` 2.0.0 is added to AssetRipper's manifest of built-in modules. The project says it is a 6000.3.23f1 project (`ProjectVersion.txt`). Opened as a 5.3 project, the package manager migrates it as a pre-package project and adds Analytics, Purchasing, Collaborate, the IDE packages and more, and that Collaborate doesn't compile in 6000.3 (the first build failed on it). Assets still upgrade by their own serialized versions. Both files are rewritten whenever they differ (`ctx.force`).
- **editor settings**: at most two import worker processes, since the PC is shared.
- **editor scripts**: `tools/upgrade/unity/*.cs` (`MrbBuild`, and `MrbReserialize` for the diagnostic below) go into `Assets/Editor/MrbUpgrade`.

## build

`Unity.exe -batchmode -nographics -quit -projectPath work/project -buildTarget win64 -job-worker-count 5 -disable-assembly-updater -executeMethod MrbBuild.Windows -mrbOut work/build/player.new -logFile work/logs/editor-build.log`, at below-normal priority. The editor's assembly updater is off: the code stage already wrote 6000.3 code. `MrbBuild.Windows` sets the build configuration only: Mono, API level .NET Framework (the game's BinaryFormatter saves), x64, no splash screen (the shipped game had none), and the player log. It builds the enabled scenes of the build settings in their order (49, Menu first). The stage refuses to start while another editor holds the project's lock.

## check

`check` (`tools/upgrade/check.py`) runs a player through a route of scenes. The default route is the menu, then levels 1-1, 2-1, 4-3, 4-4, 5-2, 7-2 and 8-4; `--scenes "Menu@60,240;Level 1-1@120,600"` gives each scene and the frames after its load to shoot. MrbDiag (`tools/diag/MrbDiag.cs`) drives it:

- it loads each scene with `SceneManager.LoadScene`, which in the real game too starts a level with Sergei, the HUD and the level's intro;
- game time advances 1/60 s a frame (`Time.captureFramerate`), and the real frame rate is held at 60 (`-mrb-pace`), so frame N of a scene is the same game time in every player and clocks of their own (video) keep up;
- `UnityEngine.Random` is seeded before each load (`-mrb-seed`), so random events, such as 4-4's passing train, happen alike;
- it writes a table of every renderer, light and camera behaviour beside each shot (`-mrb-dump`; how the 4-4 rails were found);
- it counts exceptions and errors per scene into `diag.json`;
- it quits after the last shot.

The same source compiles against 6000.3's modules and against 5.3's UnityEngine (`UNITY_5_3`), and for U1 it runs unchanged under Radical (`-mrb-no-shots`, since Radical takes its own).

**Silence**, in three layers:
1. The player that runs is a check copy with Unity's audio off. For the Unity 6 player, `work/check/player-silent` holds hard links to the build and a patched copy of `globalgamemanagers`; the real game's copy is patched in place. Each copy has `AudioManager.m_DisableAudio` set, by one byte at the offset UnityPy's class layout gives, checked before and after.
2. MrbDiag holds `AudioListener.volume = 0` and `AudioListener.pause = true` from its first frame and every frame after (the game sets the volume from its options), and mutes VideoPlayer sound.
3. Two seconds into each run, `check` lists the player's modules. The Windows audio stack (`AudioSes.dll`, `MMDevAPI.dll`) must not be loaded, or the run is stopped. Every run since this was added reported none.

The built player itself keeps the game's audio settings.

The run guards the user's real state:

- **Working directory:** the run folder. The game writes `Savegame.nekro` to its working directory and looks for `steam_api*.dll` there, so the user's save is never opened and Steam is never used.
- **Log:** `-logFile` puts it in the run folder.
- **PlayerPrefs:** the registry key `HKCU\Software\Le Cartel Studio\Mother Russia Bleeds`, which the real game uses too, is saved, emptied so every run starts from the same defaults, and put back exactly. A backup in `work/check` survives a crash of the script and is restored by the next run.
- **Real save and LocalLow:** the real `Savegame.nekro` and the LocalLow folder are hashed before and after the run. A change is reported and undone.
- **Other copies of the game:** the run waits while another Mother Russia Bleeds process is running and never touches it.

**Reference runs (`check --real`)** use a copy of the real 5.3 game in `work/real-game` (`realgame.py`), without the user's save and without the Steam libraries. MrbDiag is compiled for 5.3, and the copy's Assembly-CSharp gets one call to `MrbDiag.Boot.Start()` at the start of `Toolbox.Awake`, because the 5.3 player only runs the `[RuntimeInitializeOnLoadMethod]`s its build listed. `tools/upgrade/sheet.py <run> <run> [--match Level_4-4]` puts two runs' shots side by side.

### Result (2026-12-10)

Same route on both players (6 menu shots and 2 per level, seeded): **0 exceptions and 0 errors in every scene**, in the real game and in the Unity 6 player.

Mean absolute difference per channel (0-255) between the two players' shots:

| Scene | f120 | f600 |
|---|---|---|
| Level 1-1 | 0.22 | 0.16 |
| Level 2-1 | 0.64 | 0.32 |
| Level 4-3 | 0.21 | 0.22 |
| Level 4-4 | 0.36 | 0.45 |
| Level 5-2 | 0.48 | 0.48 |
| Level 7-2 | 0.40 | 0.41 |
| Level 8-4 | 0.26 | 0.35 |
| Menu title (f600, f1200) | 0.42 | 0.44 |

The splash frames (f30-f240) differ: the transcoded LECARTEL clip comes out 0.12 s long (see movies).

Differences left, all small:
- Level 2-1's typewriter date line is a few characters behind at frame 120, and the same at 600.
- In 4-4 and 7-2 the player's blob shadow shows over the rails. In 5.3 "Don't Clear" kept the last frame's stencil, so `Sprites/Shadow` (stencil `NotEqual 2`, `Replace`) drew almost nothing after the first frame. 6000.3 starts each frame with a cleared stencil.
- 106 textures that were plain textures in 5.3 (Colorful's LUTs, the 2dxFX icons, under Resources) also get a Sprite in 6000.3, as AssetRipper sets them to the Sprite type. Nothing uses those sprites.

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
| Old prefabs (class 1001) | 196 prefab instances in scenes | the editor converts them on import (see below) |
| `apiCompatibilityLevel` .NET 2.0 | BinaryFormatter saves | .NET Framework (4.x) in MrbBuild |
| Resolution dialog | hidden by default in the game | gone in Unity 6; nothing to do |
| Mixed lights with nothing baked render in real time | 457 lights | lighting rule: Realtime |
| LightingDataAsset (Enlighten, 5.3 format) | 49 scenes | left out |
| Camera "Don't Clear" keeps the last frame | 4-4, 7-2 | cameras rule (black clear) |
| Theora video playback | 2 splash clips | transcoded to VP8 on import |

## What the editor changes on import

These are what U2 has to do without the editor. Two sources:

- **Files the editor rewrote:** `python -I tools/upgrade/editor_changes.py` lists files in `work/project` whose bytes differ from what the project stage wrote.
- **Assets upgraded only in memory:** `python -I tools/upgrade/editor_changes.py --reserialize` has the editor write sample assets in 6000.3's form (`MrbReserialize`, `ForceReserializeAssets`), keeps them in `work/editor-changes`, puts the project's files back, and diffs them against the export. The samples are Menu, Level 4-4, GlobalObject.prefab, Chapter1.anim, Avatar.controller and SpritesDiffuse.mat.

**Rewritten on import (files):**
- **4080 texture `.meta` files:** TextureImporter `serializedVersion 2` becomes 13.
  - `fileIDToRecycleName` (sprite file ID to name) becomes `internalIDToNameTable` plus a per-sprite `internalID`.
  - `buildTargetSettings` becomes `platformSettings`, and the 5.3 `textureFormat` codes become per-platform settings.
  - `wrapMode` becomes `wrapU/V/W`.
  - Single sprites get a sheet entry of their own.
  - `spriteID` and `alphaUsage` are added.
  - 5.3's `correctGamma`, `rGBM`, `cubemapConvolution*` and `output`/`textureImportInstructions` go.
- **14 `.mixer` files:** `m_PrefabParentObject`/`m_PrefabInternal` become `m_CorrespondingSourceObject`/`m_PrefabInstance`/`m_PrefabAsset`; the effects get `m_Send`. AssetRipper's `AudioMixerPostprocessor` (part of the export) also recovers effect parameter names here.
- **Video `.meta`**, `ProjectSettings.asset` (new form), and `ProjectVersion.txt` (kept as the rule writes it).
- **75 folder `.meta` files** the export doesn't have. Audio clip metas were not rewritten.

**Upgraded in memory (from the reserialized samples):**
- **Every object:** `m_PrefabParentObject`/`m_PrefabInternal` become `m_CorrespondingSourceObject`/`m_PrefabInstance`/`m_PrefabAsset`.
- **Scenes:**
  - `OcclusionCullingSettings` (29), `NavMeshSettings` (196) and `SceneRoots` (1660057539, which replaces each root Transform's `m_RootOrder`) are added.
  - LightmapSettings loses `m_GIWorkflowMode`, `m_LightmapsMode` and the 5.3 lightmapper fields and gains the 6000.3 ones.
  - FlareLayer is written as a plain `Behaviour`.
  - Rigidbody2D: `m_IsKinematic` becomes `m_BodyType`, and `m_LinearDrag`/`m_AngularDrag` become `m_LinearDamping`/`m_AngularDamping`.
  - Light loses `m_CookieSize`; AudioReverbZone loses `m_RoomRolloffFactor`.
  - Camera gains `m_AllowMSAA`, `m_AllowDynamicResolution` and the physical-camera fields.
- **uGUI and UnityEvents:**
  - Every uGUI reference to 5.3's UnityEngine.UI.dll (`{fileID: <MD4 of the class>, guid: f5f67c52d1564df4a8936ccd202a3bd8}`) points at the package's MonoScript (`{fileID: 11500000, guid: <the script's>}`) instead, in scenes, prefabs and animation bindings alike.
  - UnityEvents lose 5.3's `delegates` and `m_TypeName`, gain `m_TargetAssemblyTypeName`, and the components gain new serialized fields with defaults (`m_Maskable`, `m_RaycastPadding`, `m_PixelsPerUnitMultiplier`, layout groups' `m_ChildControl*`/`m_ChildScale*`, `m_CullTransparentMesh`...).
- **Prefabs:** a 5.3 prefab file's root `Prefab` object (1001: `m_RootGameObject`, `m_IsPrefabParent`, `m_Modification`) is dropped, and the importer becomes `PrefabImporter`.
- **AnimationClips:** curves gain `serializedVersion: 3` keys (`weightedMode`, `inWeight`, `outWeight`), bindings gain `typeID`, `isIntCurve` and `isSerializeReferenceCurve`, and `m_GenerateMotionCurves` goes.
- **AnimatorControllers:** layers gain `m_TimeParameter*`. The synced-layer motions the rule restores are kept as written.
- **Materials:** `m_SavedProperties` goes from 5.3's `{first: {name: X}, second: v}` pairs to `- X: v`, `m_ShaderKeywords` becomes `m_ValidKeywords`/`m_InvalidKeywords`, `m_Ints` is added, and so are the lock and parent fields.
- **Native-asset `.meta` files** gain `mainObjectFileID` and lose `timeCreated`/`licenseType`.

## Status

U0 is done on PC. The pipeline builds the Unity 6000.3.23f1 Windows x64 Mono player (`work/build/player`) from the installed game. On the check route it matches the real 5.3 game to under 0.65/255 per channel in every level shot, with no exceptions in either player.

Left:
- **The LECARTEL splash clip:** its VP8 transcode is 0.12 s long, so the logo only flashes by.
- **Save compatibility with the real PC game's `Savegame.nekro`:** the BinaryFormatter save names `Assembly-CSharp` inside generic type names, and the game's binder only rebinds the top-level type. Saves the Unity 6 build writes are its own.
- **Input:** Rewired starts without errors, but keyboard and pad input weren't driven in these runs.
