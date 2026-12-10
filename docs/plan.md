# Plan

MRB is Radical's test of a second, unrelated 2D game: an older Unity (5.3.6p5), a different middleware set (Rewired, Steamworks.NET, legacy image effects, ForwardAdd pixel lights on sprites), and a beat-'em-up's crowds.

## U0: upgrade to Unity 6000.3.23f1, running on PC (done)

The pipeline is `tools/upgrade/pipeline.py`; [upgrade.md](upgrade.md) explains each stage and rule.

1. **Export.** AssetRipper exports the shipped 5.3 game as a Unity project (115 s, cached).
2. **Repair.** Rules on the exported data restore what the export loses or 6000.3 reads differently:
   - shaders as source;
   - sprite pivots, rects and meshes from the game's own Sprites;
   - synced animator layers and script animation bindings from the game's compiled data;
   - asset names, wav headers and duplicate IDs;
   - realtime lights, removed components, movies as VideoClips, batching, packages.
3. **Code.** A table-driven Cecil pass rewrites the game's assemblies for 6000.3, without Unity's API updater. Steamworks is stubbed, and the pass fails on any unresolved reference.
4. **Build.** The 6000.3.23f1 editor imports the project in batch mode and builds a Windows x64 Mono player: 4.1 min the first time, 1-3 min after.
5. **Check.** MrbDiag drives the same seeded route through the real game and the Unity 6 player, silently, on a hidden desktop. Every level shot matches to under 0.65/255 per channel, with 0 exceptions in either.

Left for later: the LECARTEL splash clip (its transcode is 0.12 s), loading real PC saves, and input driven in a test.

## U1: Radical runs the Unity 6 build on PC (boots and runs the route; lights and text left)

A game pack for Radical's direct-Mono pipeline, `dn2cpp` GameAssembly, then menus and levels in `radical.exe`, compared with the Unity 6 player. Engine gaps go to Radical as generic PRs. [radical.md](radical.md) has how to build and run it, the result and the gap list.

- Done: the pack (`radical/`), the platform pass (Steamworks' leftovers) and the save redirect (`MrbSaves`), `radical/run.py` (U0's check route in `radical.exe`, MrbDiag unchanged, side-by-side sheets). With radical#438-#441, MRB runs the whole route with 2 exceptions per level (AudioMixer, one `GameManager.Start`), and the levels start as in Unity.
- Lights: done in radical#442 (2-1, 5-2, 7-2, 8-4 f120 within 1.2/255 of the Unity 6 player).
- Left, ranked: legacy `Text` (no text; needs a font rasterizer, which needs the user's OK), AudioMixer, IMA ADPCM audio, one `GameManager.Start` exception per level, video.

## U2: our own converter, no Unity editor

U0 uses the Unity 6000.3.23f1 editor to import the export and build the player. That is the quick way to a working Unity 6 reference, not the end state. U2 replaces the editor with our own converter, which rewrites the game's 5.3 serialized data (scenes, prefabs, assets, shaders) straight into the 6000.3 format that Radical loads. U0's repair rules work on the exported data, not through editor features, so U2 reuses them. The U0 player stays as the reference to check U2's output against.

No Unity upgrade tools (API Updater, intermediate editor hops): code is retargeted by this repo's own Cecil passes.

The design, the per-class inventory and the milestones are in [converter.md](converter.md): U2 converts the shipped 5.3 serialized files object by object (no AssetRipper export), copies the texture and audio streams, and repacks the shipped D3D11 shader programs.

Done on PC (2026-12-11): `pipeline.py u2` builds the player in 52 s with every editor location hidden; Radical runs the whole check route on it with 0 exceptions, within 0.03-0.40/255 per channel of U0's player in Radical. The only Unity files it reads are the 6000.3 engine modules, from one pinned Unity download (`convert/runtime.py`). uGUI is the game's own 5.3 copy, retargeted, and the class libraries are .NET Standard's, from the .NET SDK.

## Later

Vita: shaders, textures, memory, packaging, console performance.
