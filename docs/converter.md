# U2: the 5.3 → 6000.3 converter (no Unity)

U0 ([upgrade.md](upgrade.md)) gets MRB to Unity 6000.3.23f1 through the Unity editor: AssetRipper exports the shipped 5.3.6p5 game as a project, our rules repair it, and the 6000.3 editor imports it and builds a Windows Mono player. U2 replaces the export, import and build with our own converter, which rewrites the shipped 5.3 player data into 6000.3 player data. No Unity editor is installed or run. The U0 player stays as the reference that U2's output is checked against.

`python -I tools/upgrade/convert/inventory.py --reference <U0 player>_Data` reproduces every number on this page.

## The approach: convert the shipped serialized files directly

There were two ways to do it:

- **(a)** Read each 5.3 serialized file, convert every object to its 6000.3 layout, and write a 6000.3 serialized file.
- **(b)** Write 6000.3 player data from AssetRipper's export plus U0's rules, with our own writer in place of the editor.

U2 does **(a)**. The measurements:

- **The two data folders have the same shape.** The U0 player has the same 49 `level<N>` and 49 `sharedassets<N>.assets`, plus `resources.assets` and the two `globalgamemanagers` files, as the shipped game. Each `.resS` (texture pixels, 2.4 GB) has the same size in both, because the pixels are the same bytes. Object counts per class match too: 20,975 GameObjects, 18,973 MonoBehaviours, 14,412 Transforms, 3,195 AnimationClips, 109 AnimatorControllers and 1,005 Animators in both. Sprites go from 13,944 to 14,077, most of the difference being the 106 plain textures AssetRipper marks as Sprites (upgrade.md).
- **The shipped data already has everything in its compiled, player form.** That includes the muscle clips and the compiled controller constants, FSB5 audio, compressed textures, packed sprite atlases and meshes, scenes with prefab instances flattened, and D3D11 shader programs. Option (b) would have to rebuild each of these from the export: compile clips and controllers, encode audio to FSB5/Vorbis, compress textures, pack sprites, apply prefab modifications, and compile shaders. That means reimplementing the editor's importers.
- **The 5.3 objects read cleanly.** With the 5.3.6p5 layouts from the TPK type-tree package (the same source Radical's schemas come from), 86,210 objects (every class except PlayerSettings, one object) read to exactly their byte size.
- **Most of U0's repair rules aren't needed.** They repair what the *export* loses or gets wrong. Direct conversion never goes through the export, so those losses never happen. Examples: sprite pivots and rects, synced-layer motions, clip binding names, asset names, wav headers, duplicate file IDs.
- **Game scripts are already in 6000.3's format.** For 150 of the 161 script classes, the MonoBehaviour bytes are the same in the 5.3 data and in U0's player: same count, same total size. The converter copies them as they are. The other 11 are uGUI classes, whose serialized fields changed between 5.3's `UnityEngine.UI.dll` and `com.unity.ugui` 2.0, plus `KeyboardInputModule`, a game class derived from uGUI's `BaseInputModule`.

Making Radical read 5.3 data directly was the third option. It would push 5.3's formats (5.3 shaders, Sprite render data, particle modules, compiled controllers) into the generic engine for one game, so it's not used. Where Radical already reads an older field name (`m_IsKinematic`, `m_LinearDrag`, `m_WrapMode`, `m_ShaderKeywords`), the converter still writes the 6000.3 field.

## What Radical reads

All of Radical's loaders bind fields by name against the object's type tree (`runtime/serialize/program.cpp`). Player files carry no type trees, so the tree comes from Radical's schema for the file's exact Unity version (`work/typetrees/6000.3.23f1.bin`).

- A missing field logs a warning and keeps the loader's default.
- An object shorter than its tree fails to load and becomes a placeholder.
- An object longer than its tree is read as far as the tree goes.
- MonoBehaviours are the exception. Radical reads the four header fields (`m_GameObject`, `m_Enabled`, `m_Script`, `m_Name`) through the tree. It reads the script's own fields from the rest of the bytes, with a layout it computes from the game's assemblies by Unity 6's rules (`runtime/assets/managed_fields.cpp`). So the converter must write script data exactly as Unity 6 would lay it out for the retargeted assemblies. That is also why the output carries no embedded type trees. With them, Radical's MonoBehaviour path would read nothing.

Not read by Radical at all:
- the classes MonoManager, ScriptMapper, PhysicsManager, RuntimeInitializeOnLoadManager, NavMeshProjectSettings, PreloadData, LightmapSettings, FlareLayer, AudioReverbZone, AudioLowPassFilter and VideoClip (the last five load as placeholders);
- the files `ScriptingAssemblies.json` and `boot.config`.

It does read `RuntimeInitializeOnLoads.json` and `app.info`. `globalgamemanagers` must exist, and `BuildSettings.scenes|levels` says how many `level<N>` files there are. `.resS` and `.resource` ranges are found through `m_StreamData` and `m_Resource`.

What Radical reads, class by class, is in the table below; the full field lists are in Radical's loaders (cited per row).

## Inventory

Objects in the shipped 5.3 data, including `Resources/unity default resources` and `unity_builtin_extra`. The layout change is between the TPK's 5.3.6p5 and 6000.3.23f1 release layouts: *same*, *additive* (fields added only), or *changed* (fields removed or retyped). The `+`/`−`/`~` columns count field paths added, removed and changed.

| Class | Objects | Layout | + / − / ~ | Radical reads | What the converter does |
|---|---:|---|---|---|---|
| GameObject | 20,975 | changed | 3/4/2 | `m_Component[].component`, layer, name, tag, active (`scene.cpp`) | `pair<classID, PPtr>` → `ComponentPair`; drops removed components (GUILayer) |
| MonoBehaviour | 18,973 | same header | — | header + script data by Unity 6 rules | game scripts copied byte for byte; uGUI and uGUI-derived classes converted field by field (below) |
| Transform / RectTransform | 14,412 / 6,563 | same values | 0/0/2 | all | refit (only align flags differ) |
| Sprite | 13,944 | changed | 131/12/1 | rect, offset, border, pivot, `m_RD` geometry and UVs (`sprite.cpp`) | `m_RD.vertices`/`indices` → `m_VertexData` + `m_IndexBuffer` + `m_SubMeshes`; `m_Pivot` = 0.5 + offset/rect (5.3 has no pivot field, as U0's sprites rule found) |
| CanvasRenderer | 5,206 | additive | 1/0/0 | `m_CullTransparentMesh` | defaults |
| SpriteRenderer | 5,097 | changed | 29/5/6 | renderer and sprite fields | `m_UseLightProbes` → `m_LightProbeUsage`; new fields default |
| Texture2D | 4,128 | changed | 17/2/4 | size, format, mips, settings, stream data | `m_WrapMode` → `m_WrapU/V/W`; stream offset widened; pixels stay in the copied `.resS` |
| AnimationClip | 3,195 | changed | 64/29/56 | muscle clip (streamed, dense, constant), bindings, events (`animation/load.cpp`) | keyframe weights added; muscle clip and binding fields mapped (`classID` → `typeID`, …) |
| BoxCollider2D, Polygon, Circle | 2,533 / 33 / 3 | additive | 35/0/0 | collider fields (`physics2d/load.cpp`) | defaults (layer masks: all) |
| Canvas | 2,077 | additive in effect | 3/0/1 | render mode, sorting, … (`ui.cpp`) | defaults |
| Rigidbody2D | 1,476 | changed | 12/3/3 | body type, damping, … | `m_IsKinematic` → `m_BodyType`; drags → dampings; `m_Simulated` on |
| AudioClip | 1,212 | changed | 1/0/2 | format, `m_Resource` (FSB5) | refit; the `.resource` banks are copied (5.3's FSB5 is what Radical decodes) |
| Animator | 1,005 | additive | 4/0/2 | controller, modes | defaults |
| AudioSource | 779 | changed | 16/0/9 | clip, group, volume, … (`audio.cpp`) | `m_Resource` = the clip; curve keys get weights |
| CanvasGroup | 711 | same | — | all | copy |
| MonoScript | 607 | changed | 0/1/0 | class, namespace, assembly, execution order | assembly renames (Assembly-CSharp → MRB.Game, …; `UnityEngine.UI.dll` → `UnityEngine.UI`) |
| Light | 476 | changed | 48/2/2 | type, colour, range, shadows, … (`lighting.cpp`) | Mixed → Realtime (U0's lighting rule); new fields default |
| SpringJoint2D | 429 | additive | 1/0/0 | joint fields | defaults |
| ParticleSystem / Renderer | 217 / 217 | changed | 2760/137/262 | module fields (`particles/load.cpp`) | module-by-module mapping (5.3's `cnt0..3` bursts → `m_Bursts`, scalar curves gain `minScalar`, …) |
| Material | 142 | changed | 53/16/4 | shader, keywords, saved properties | `{first: {name}}` property keys → strings; `m_ShaderKeywords` → `m_ValidKeywords` |
| Shader | 133 | changed | 2294/13/1 | parsed form + D3D11 blob (`shader.cpp`) | see "Shaders" |
| AnimatorController | 109 | changed | 8/5/7 | compiled controller constant | constant mapped field by field |
| Mesh | 13 | changed | 44/13/10 | vertex data, index buffer, submeshes | built-in meshes only; 5.3 channel formats → 6000.3 `VertexFormat` |
| Camera | 47 | changed | 22/1/0 | clear, viewport, projection, depth, mask | "Don't Clear" first camera → solid black (U0's cameras rule); new fields default |
| RenderSettings | 49 | changed | 11/0/1 | fog, ambient | defaults |
| AudioMixer… | 76 | same in effect | — | mixer constant, groups, snapshots | copy |
| Font | 6 | changed | 3/0/5 | metrics, font data | defaults (`m_Descent` from the font data) |
| Trail/LineRenderer | 4 / 3 | changed | ~110/~15/~6 | width curve, gradient, … | 5.3's start/end width and colours → `widthCurve` and `colorGradient` |
| GUILayer | 47 | removed in 6000.3 | — | — | dropped with its GameObject's reference (U0's removed-components rule) |
| MovieTexture | 2 | changed | 1/9/0 | — | replaced by a RenderTexture of its size (U0's movies rule; Radical has no VideoPlayer) |
| Managers (globalgamemanagers) | 16 | mostly changed | | PlayerSettings, InputManager, TagManager, AudioManager, GraphicsSettings, TimeManager, BuildSettings, QualitySettings, ResourceManager, Physics2DSettings | converted; NetworkManager and MasterServerInterface (gone in 6000.3) dropped |
| PreloadData, LightmapSettings, AudioReverbZone, FlareLayer, AudioListener, AudioLowPassFilter | 312 | various | | little or nothing | refit with defaults |

U0's player also has classes the 5.3 data lacks. One LightingSettings and one NavMeshSettings per scene, and the StreamingManager, VFXManager and MultiplayerManager. The editor adds them, and Radical reads none of them, so U2 doesn't write them. The 9 ComputeShaders and the VideoClips come in with Unity 6's built-in resources and U0's movies rule; Radical doesn't read them either.

### Defaults for the new fields

Most of the work is generic: walk the 6000.3 layout and take each field from the 5.3 object by name (`tools/upgrade/convert/values.py`). A field that 5.3 doesn't have gets a default from a table. The table holds the value the editor gives that field. For example, a keyframe's `inWeight`/`outWeight` are 1/3, `Rigidbody2D.m_Simulated` is on, and a collider's layer masks are all layers.

- **Building the table.** It comes from the U0 player. For each field new in 6000.3, the tool counts the values the editor wrote across all of U0's objects of that class.
- **One value everywhere** (2,696 of the 3,112 new field paths): that value is the default, and it goes into the table.
- **Values that vary** (416 paths, 282 of them in Shader and ParticleSystem): either a field moved or changed meaning, or the value depends on the object. Each of these gets a named per-class rule, never a default:
  - moved or changed meaning: Rigidbody2D's body type, particle bursts and gradients, line widths;
  - depends on the object: `m_Pivot`, Sprite geometry, `AudioSource.m_Resource`, `GameObject.m_Component`.

The table is committed. The pipeline never reads U0: U0 is only used to make the table and, in tests, to check against.

### MonoBehaviours

Game scripts are copied. A converter that copied blindly would still go wrong where Unity's serialization rules or a base class changed, so the converter computes each script class's layout under 5.3's rules (from the shipped assemblies) and under Unity 6's (from the retargeted ones). It copies when the two match and converts field by field when they don't.

What changes in uGUI's data:

- `UnityEventBase` drops 5.3's `m_TypeName` and `m_PersistentCalls.m_Calls[].delegates`. Each persistent call gains `m_TargetAssemblyTypeName`, the target object's class as `Namespace.Class, Assembly`. Radical's `persistent_calls.py` keys on it.
- Components gain fields with defaults: `m_RaycastPadding`, `m_Maskable`, `m_PixelsPerUnitMultiplier`, the layout groups' `m_ChildControl*`/`m_ChildScale*` (upgrade.md, "What the editor changes on import").

Their defaults come from U0's MonoBehaviours, the same way as for engine classes.

The layouts come from a new `MrbUpgrade layouts` command, which uses Cecil and is our own code. It applies Unity's field rules: public or `[SerializeField]`, not static, const, readonly or `[NonSerialized]`; serializable types; arrays and lists; and 4-byte alignment. It follows Radical's `managed_fields.cpp`, which is the reader that U2's output has to satisfy.

### Shaders

Radical draws a shader from its 6000.3 serialized form:
- the parsed form: properties, subshaders, passes, render state, tags;
- per pass and stage, `m_PlayerSubPrograms`: blob index, keywords, GPU program type;
- the LZ4 blob holding the D3D11 DXBC and its parameter blobs (constant buffers, textures, samplers).

On PC the DXBC goes to D3D11 unchanged. Each of the game's 5.3 shaders stores its ShaderLab in compiled text form (`m_Script`: properties, states, `Program "vp"` blocks pointing at GPU program indices). Its `m_SubProgramBlob` holds D3D9, D3D11 and D3D11_9x programs, and each one carries its own bindings.

The converter does the following:

1. It parses the compiled ShaderLab text into 6000.3's `SerializedShader`: properties, subshaders, passes, state, tags, keywords and LOD.
2. It takes the **D3D11** programs from the 5.3 blob, so the DXBC is the game's own, compiled by 5.3's compiler.
3. It re-encodes their bindings as 6000.3 parameter blobs and writes a 6000.3 LZ4 blob with platform 4.

No shader is compiled, and no translator runs.

The engine uniforms that 5.3 named differently (`_Object2World`, `_World2Object`, `_LightMatrix0`, `unity_World2Shadow`, the `glstate_matrix_*` names) are renamed in the bindings. These are the same names as in U0's shaders rule. A DXBC program reads a constant-buffer offset, not a name, so renaming the binding is enough.

`unity_ColorSpaceLuminance`, which 5.3's engine set and 6000.3's no longer does, becomes a hidden shader property whose default is the Gamma value. Radical fills missing uniforms from the property defaults.

The Vita needs Cg for each pass (Radical's `program_source.cpp` looks it up by shader, pass, stage and keywords). That comes later and doesn't change the PC path.

## U0's rules in U2

| U0 rule | In U2 |
|---|---|
| plugins (assembly renames, execution orders) | MonoScript assembly renames. The execution orders are already in 5.3's MonoScripts. |
| shaders | the D3D11 programs are converted (above); the built-in renames move to the bindings |
| wav headers, duplicate ids, names, clips, animators, sprites (rects, outlines) | not needed: they repair the export, and U2 doesn't use one |
| sprites: pivots | yes: a 5.3 Sprite has no `m_Pivot`; it is 0.5 + `m_Offset`/rect size |
| removed components (GUILayer) | yes |
| movies | in part: a RenderTexture stands in for each MovieTexture; the clip isn't transcoded (Radical has no VideoPlayer) |
| lighting (Mixed → Realtime, no LightingData) | yes (Radical ignores the bake mode, but the data should mean what the game showed) |
| cameras (Don't Clear → black) | yes |
| project settings (batching), packages, editor settings, editor scripts | not needed: they configure the editor |

## Outside the serialized files

- **Code.** The code stage (`tools/upgrade/code`) runs without Unity's tools. It compiles against three sets of Unity's player-side files, which `paths.unity_runtime()` provides:
  - `com.unity.ugui` 2.0.0's runtime source, compiled into `UnityEngine.UI.dll`;
  - the Windows x64 Mono player's `UnityEngine.*Module.dll`;
  - its `unityjit-win32` class libraries.

  These are files, not the editor. `MRB_UNITY_RUNTIME` names a folder holding them (`Managed/`, `unityjit-win32/`, `com.unity.ugui/`, about 58 MiB). `tools/upgrade/convert/runtime.py <Editor/Data> <folder>` collects it from an editor's `Data` tree: an installed one, or the same tree extracted with 7-Zip from Unity's editor and Windows Mono support installers without running them. Without `MRB_UNITY_RUNTIME`, U0's stages read an installed editor's `Data` in place, as before.
- **Files the player folder needs** (`tools/upgrade/u2.py`):
  - `Managed/`: the retargeted assemblies plus the closure of what they reference (`MrbUpgrade closure`), 51 assemblies;
  - `RuntimeInitializeOnLoads.json`, from the assemblies' `[RuntimeInitializeOnLoadMethod]`s (`MrbUpgrade rtinit`; byte-identical to U0's);
  - `app.info`;
  - `ScriptingAssemblies.json`, for completeness (Radical doesn't read it);
  - the copied `.resS` and `.resource` files.

  U2's player has no `Unity.TextMeshPro` or `Unity.InternalAPIEngineBridge.004`: the 5.3 game never used them, and U0's editor only added them with the ugui package. `radical/build.py` leaves pack assemblies the player lacks out of the pack.
- **Not needed:**
  - AssetRipper. U2 never exports a project, and it is GPL, so dropping it simplifies the pipeline's licences;
  - the GPL shader translator, on PC;
  - the 6000.3 editor.

## Running it

```
python -I tools/upgrade/convert/runtime.py <Unity 6000.3.23f1 Editor/Data> work/u2/unity-runtime   # once
MRB_UNITY_RUNTIME=work/u2/unity-runtime python -I tools/upgrade/pipeline.py u2                       # 52 s
MRB_PLAYER=work/u2/player MRB_RADICAL_WORK=work/u2/radical python -I radical/build.py
MRB_PLAYER=work/u2/player MRB_RADICAL_WORK=work/u2/radical python -I radical/run.py --out <run>
```

`pipeline.py u2` writes `work/u2/code` (the code stage's output), `work/u2/layouts-*.json` and `work/u2/player`. It replaces `paths.unity()` and `paths.editor_data()` with functions that fail, so nothing in it can reach an editor.

Tools for working on the converter (`tools/upgrade/convert/`):
- `inventory.py`: the numbers on this page;
- `stage.py --report`: converts and lists, per class, the fields that took a zero default (a rule still to write);
- `learn_defaults.py <U0 player>_Data --layouts <5.3> <6000.3>`: rebuilds `defaults.json` from U0's player and lists the fields whose value varies (the ones that need a rule);
- `diff.py <U2>_Data <U0>_Data`: the field-level comparison below.

## How U2 is checked against U0

- **Field level.** `convert/diff.py` pairs U2's objects with U0's and compares them field by field.
  - Assets are paired by class and name; scene objects by hierarchy path, sibling order and component order.
  - It reports per class and field how many objects differ, with an example, and reads PPtrs through the pairing.
  - Expected differences, such as AssetRipper-era sprite outlines and U0's re-encoded audio, are listed with their reason.
- **In Radical.** `radical/run.py --compare` runs U2's player data in Radical and puts it side by side with U0's player in Radical on the check route. It compares shots per scene, MrbDiag's exception counts and frame times.
- **No Unity.** The "no editor" check runs `pipeline.py u2` with every editor location hidden (`MRB_UNITY_*` pointed nowhere, Hub list ignored), and fails if anything looks for one.

## Risks

1. **Shaders.** This is the most new code: a parser for 5.3's compiled ShaderLab text and both blob formats. The mitigation is that U0's 155 compiled shaders are a field-by-field reference for the parsed form, and Radical's D3D11 path already runs U0's DXBC, so a mismatch shows as a diff, not a guess.
2. **AnimatorController and AnimationClip constants.** The compiled forms changed in small ways (renamed and added fields, synced-layer indices). A wrong field makes animations stand still, not crash. Every one of the 3,195 clips and 109 controllers is checked against U0's.
3. **ParticleSystem.** 217 systems, and the modules were restructured between 5.3 and 2017 (bursts, curves, gradients). A wrong mapping makes particles look different without any error, so these need the field diff and shots of blood and dust.
4. **uGUI data.** The UnityEvent and layout-group upgrades have to match what the editor does, or menus and layouts break. The persistent-call target names are what Radical's trimming keys on.
5. **Behaviour differences that are not data.** 5.3 and 6000.3 differ in behaviour, for example "Don't Clear" stencils (upgrade.md). U0 covers these with data rules, and U2 reuses them. Anything new shows up in the comparison with U0 in Radical.
6. **Unity's runtime assemblies.** These are needed as files (above). This is a decision for the user, not a technical risk.

## Result (2026-12-11)

All four milestones are done on PC.

**No editor.** `pipeline.py u2` ran with every editor location hidden from it:
- `LOCALAPPDATA`, `APPDATA` and `ProgramFiles` pointed at empty folders;
- `MRB_UNITY_6000_3_23f1` and `MRB_UNITY_5_3_6p5` pointed at files that don't exist;
- `paths.unity()` replaced by a function that fails;
- `MRB_UNITY_RUNTIME` set to the collected runtime files.

It took 52 s: the code stage 16 s, converting 105,135 objects 30 s. `radical/build.py` then built a GameAssembly from U2's player (125 MiB; U0's is 140 MiB, with 109 assemblies against U2's 51). `radical.exe` ran the whole check route on it.

**The check route in Radical.** U2's player with its own GameAssembly, against U0's player with U0's, same `radical.exe`. Mean absolute difference per channel (0-255), and exceptions:

| Scene | f120 | f600 | Exceptions U2 / U0 |
|---|---|---|---|
| Menu (f60-f1200) | 0.40 | 0.40 | 0 / 0 |
| Level 1-1 | 0.10 | 0.15 | 0 / 0 |
| Level 2-1 | 0.11 | 0.11 | 0 / 0 |
| Level 4-3 | 0.03 | 0.04 | 0 / 0 |
| Level 4-4 | 0.03 | 0.03 | 0 / 0 |
| Level 5-2 | 0.28 | 0.28 | 0 / 0 |
| Level 7-2 | 0.15 | 0.15 | 0 / 0 |
| Level 8-4 | 0.06 | 0.08 | 0 / 0 |

The shots match to the pixel except for small texture-level differences.
- The menu's scanline overlay differs by up to 9/255. U2 keeps the game's own textures, where U0's editor re-encoded some of them: 81 of the 796 paired textures have another format, for example ARGB32 → RGBA32.
- The HUD avatar and the characters differ in under 0.2% of pixels. U0's sprite meshes are the ones the editor regenerated from AssetRipper's outlines, while U2's are the game's.

Frame times were within the run-to-run noise (p50 0.37-1.12 ms).

**Field level** (`diff.py`, assets paired by class and name), on the menu's files and `sharedassets1`. Per class, the differences left are expected:
- **Mixers, PreloadData, PhysicsMaterial2D:** no differences.
- **Fonts:** none except the editor's re-encoding.
- **Clips and controllers:** differ, because U0's editor recompiled them from AssetRipper's curves and state machines (other binding order and curve keys). U2's are the game's own.
- **Sprites:** U0 has regenerated meshes and its own `m_RenderDataKey`/`m_PhysicsShape`.
- **AudioClips:** U0 has offsets into its re-encoded banks.
- **Shaders:** U0 has the translator's sources compiled by 6000.3. U2 has the game's own DXBC.

What each rule did on the full game (`stage.py --report`):
- 47 GUILayers removed;
- 462 lights Mixed → Realtime;
- 2 Don't Clear cameras (4-4, 7-2) cleared to black;
- 10 uGUI and uGUI-derived script classes converted: 8,016 MonoBehaviours;
- 2 MovieTextures turned into RenderTextures.

Fields that still take a zero default, none of which Radical reads:
- GraphicsSettings' newer built-in shader slots;
- `LightmapSettings.m_LightingSettings`;
- Sprite `m_PhysicsShape`/`m_RenderDataKey`;
- MonoManager's hashes.

### What's left, ranked

1. **Where the runtime files come from.** `runtime.py` collects them from an editor `Data` tree. On this PC that was the installed editor's. Taking them from Unity's installers extracted with 7-Zip, never run, is the intended source and has not been tried yet.
2. **PlayerSettings.** The TPK's 5.3.6p5 layout doesn't fit the game's Windows build past its first fields, so the converter keeps the fields before that point. Radical reads company and product from `app.info`, which U2 writes, and the screen size and colour space take their defaults.
3. **Mesh.** The 13 built-in meshes in `unity default resources` are refitted by name only. 5.3's vertex channel formats aren't remapped. The game draws no mesh (one MeshFilter, on an unused object).
4. **Movies.** The two splash MovieTextures become RenderTextures, and the Theora clips aren't carried over. Radical has no VideoPlayer, and the user doesn't need the intro video.
5. **Vita.** Not tried. The shader names and passes are the game's, so the port's Cg table keys still apply.
6. **Routes.** Only the check route was run. Other levels' particle-heavy scenes haven't been compared shot by shot.

## Plan

| Milestone | PR(s) | Done when |
|---|---|---|
| 1. Design | this page; `convert/` core: file writer (format 22), TPK layouts and type hashes, generic fit, inventory | the writer round-trips U0's files object for object; the 5.3 objects read byte-exact |
| 2. Menu | the converter stage for `level0` and its dependencies (globalgamemanagers, `sharedassets0`, `resources.assets`, the built-in resources): every class the menu uses, shaders, uGUI, the defaults table, the field diff | the menu in Radical from U2's data matches U0's player in Radical (shots), 0 exceptions |
| 3. Levels | the remaining classes (particles, joints, lights, controllers in full) | 1-1, then the check route, per-scene diff against U0 in Radical |
| 4. No editor | `pipeline.py u2` (convert + code + files), the runtime-assembly source | the pipeline builds U2's player with no editor visible, and Radical runs the check route on it |

Status: all four done (above, "Result").
