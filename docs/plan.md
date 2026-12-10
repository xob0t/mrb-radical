# Plan

MRB is Radical's test of a second, unrelated 2D game: an older Unity (5.3.6p5), a different middleware set (Rewired, Steamworks.NET, legacy image effects, ForwardAdd pixel lights on sprites), and a beat-'em-up's crowds.

## U0: upgrade to Unity 6000.3.23f1, running on PC

1. **Export.** AssetRipper exports the shipped 5.3 game as a Unity project (the MRB Vita port's settings are the starting point).
2. **Repair.** Rules regenerate everything the export loses: shaders as source (from the D3D9 programs), sprite pivots and rects, duplicate fileIDs, wav headers, batching and quality settings.
3. **Code.** The game's compiled assemblies go in as plugins. Cecil passes retarget 5.3 APIs that Unity 6 removed and stub Steamworks and other native-only paths. The pipeline fails on unresolved references.
4. **Build.** The 6000.3.23f1 editor imports the project in batch mode and builds a Windows x64 Mono player.
5. **Check.** The Unity 6 player boots, reaches the menu and plays levels on PC, and screenshots match the real game.

## U1: Radical runs the Unity 6 build on PC

A game pack for Radical's direct-Mono pipeline, `dn2cpp` GameAssembly, then menus and levels in `radical.exe`, compared with the Unity 6 player. Engine gaps go to Radical as generic PRs.

## Later

Vita: shaders, textures, memory, packaging, console performance.
