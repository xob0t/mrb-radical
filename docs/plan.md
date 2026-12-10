# Plan

MRB is Radical's test of a second, unrelated 2D game: an older Unity (5.3.6p5), a different middleware set (Rewired, Steamworks.NET, legacy image effects, ForwardAdd pixel lights on sprites), and a beat-'em-up's crowds.

## U0: upgrade to Unity 6000.3.23f1, running on PC

The pipeline is `tools/upgrade/pipeline.py`; [upgrade.md](upgrade.md) explains each stage and rule.

1. **Export.** Done: AssetRipper exports the shipped 5.3 game as a Unity project (115 s, cached).
2. **Repair.** Done: rules regenerate what the export loses. Shaders as source (the earlier port's translator as a separate program, then 6000.3 rules), sprite pivots (279) and rects (20) from the game's own Sprites, duplicate file IDs, wav headers, batching, removed components (GUILayer), movies as VideoClips.
3. **Code.** Done: the game's assemblies are plugins, rewritten by a table-driven Cecil pass (no Unity API updater). Steamworks is stubbed, and the pass fails on unresolved references.
4. **Build.** Written; blocked on an editor license on the build PC. The 6000.3.23f1 editor imports the project in batch mode and builds a Windows x64 Mono player.
5. **Check.** The harness works: MrbDiag drives a route of scenes on a hidden desktop. The real game's reference shots are taken (8 scenes, 0 exceptions). The Unity 6 player's run and the side-by-side comparison come after the build.

## U1: Radical runs the Unity 6 build on PC

A game pack for Radical's direct-Mono pipeline, `dn2cpp` GameAssembly, then menus and levels in `radical.exe`, compared with the Unity 6 player. Engine gaps go to Radical as generic PRs.

## U2: our own converter, no Unity editor

U0 uses the Unity 6000.3.23f1 editor to import the export and build the player. That is the quick way to a working Unity 6 reference, not the end state. U2 replaces the editor with our own converter, which rewrites the game's 5.3 serialized data (scenes, prefabs, assets, shaders) straight into the 6000.3 format that Radical loads. U0's repair rules work on the exported data, not through editor features, so U2 reuses them. The U0 player stays as the reference to check U2's output against.

No Unity upgrade tools (API Updater, intermediate editor hops): code is retargeted by this repo's own Cecil passes.

## Later

Vita: shaders, textures, memory, packaging, console performance.
