# Mother Russia Bleeds, playable on PC in Radical

Phase 1 of the port: the whole game played in Radical on PC. This page says how to play it, what has been played and how, the level-by-level status, and what is left. Running the check route and A/B of Radical changes: [radical.md](radical.md).

## Playing it

```
python -I radical/build.py      # once, and after every change to the game's code or to Radical's pipeline
python -I radical/play.py       # a window with sound: keyboard and gamepad, close the window to quit
```

`play.py` is for a person at the PC: it opens a focused window and plays sound. Agents and tests use `run.py` (hidden, silent, `--frames`). Its work folder (`work/radical/play`) stays between sessions, so the save and the options carry over. The real game's `Savegame.nekro` is never opened.

Controls are the game's own (Rewired): WASD moves, K punches, I kicks, L jumps, Return is Start; an XInput gamepad as in the game.

It needs a Radical with these changes, until they are on Radical's main: radical#473 (an AnimationEvent naming a coroutine), #489 (`persistent_calls.py` keeps calls without a type name), #490 (dn2cpp resolves `"<type>, UnityEngine"`), #491 (engine components Radical doesn't model, such as `AudioLowPassFilter`), #492 (`SceneManager.MergeScenes`), and #479 (`Renderer.isVisible`, `OnBecameVisible` / `OnBecameInvisible`).

## What the game has

49 scenes (the build's order):

| Kind | Scenes | Count |
|---|---|---:|
| Menu, loading, score, credits | Menu, Loading, EndScore, Credits | 4 |
| Story: prologue | Tutorial, Level 0-1, Level 1-Intro (cutscene) | 3 |
| Story: chapters 1-8 | 1-1 to 1-3, 2-1 to 2-3, 3-1 to 3-4, 4-1 to 4-4, 5-1 to 5-5, 6-1 to 6-3, 7-1 to 7-4 (7-4 a cutscene), 8-1 to 8-6 (8-6 the good ending's cutscene) | 32 |
| Survival (arena) | Survival 0 to 9 | 10 |

Boss levels: 1-3, 2-3, 3-4, 4-4, 5-5, 6-3, 7-3, 8-5 (each ends on the score screen, EndScore merged into the level). The menu also lists PVP and Challenges, but the PC build ships no Versus or Challenge scene (the real 5.3 game doesn't either), so story and survival are the playable modes; co-op is local, players 2-4 joining with Start.

## How it is played unattended

`radical/compat/MrbPlay.cs` (hooked into the game's code by `radical/passes/Play.cs`; inert without `-mrb-play`):

- starts story or survival at a scene, as the level select does (`-mrb-story <scene>`), or lets an input script play the menus;
- player 1 is the game's own co-op bot (`-mrb-bot`), led on to the right; when it is stuck it breaks what is in the way (a door, a window) by punching it, and logs the target's life; an object or an enemy it can't beat in about a minute takes the game's own damage, counted as an **assist** per level;
- god mode is the game's `Cheats.invincible` (off in 0-1, whose story needs Sergei knocked out);
- Start and Next are pressed on loading screens, dialogs and score screens, cinematics are skipped (`-mrb-skip`);
- a level still running after `-mrb-level-time` seconds of game time is ended as the debug key N ends it (**forced**);
- `play.json` per level: how it ended, its game time, restarts, assists, the furthest x, exceptions.

```
python -I radical/run.py --play "-mrb-story Tutorial -mrb-bot -mrb-god -mrb-skip -mrb-level-time 600 -mrb-until Menu -mrb-seed 1986" --frames 1500000
```

## Level by level (2026-12-11)

The whole story from the Tutorial to Level 8-5 and back to the menu in one run (U0's player, `story3`: 690,721 frames at 1/60 s, about 40 minutes on this PC): every scene loads, plays and hands over to the next. **Natural**: the game ended the level itself (its level end, its cinematic, its score screen); **forced**: the 600 s limit ended it. Exceptions are the ones the game's log callback saw.

| Scene | End | Game time (s) | Assists | Exceptions | Notes |
|---|---|---:|---:|---:|---|
| Tutorial | natural | 48 | 0 | 0 | |
| Level 0-1 | natural | 118 | 1 | 0 | the riot; ends when Sergei is knocked out |
| Level 1-Intro | natural | 4 | 0 | 1 | cutscene, skipped; one NRE in `Player.Update` |
| Level 1-1 | natural | 230 | 0 | 0 | the three cell doors broken by punches |
| Level 1-2 | natural | 238 | 0 | 0 | |
| Level 1-3 | forced | 604 | 0 | 0 | boss: the bot doesn't beat it in time |
| Level 2-1 | forced | 602 | 1 | 0 | a door broken by assist, then the bot stalls (look into) |
| Level 2-2 | natural | 281 | 0 | 0 | |
| Level 2-3 | natural | 62 | 0 | 0 | boss |
| Level 3-1 | natural | 195 | 0 | 0 | |
| Level 3-2 | forced | 602 | 0 | 0 | bot |
| Level 3-3 | natural | 160 | 0 | 0 | |
| Level 3-4 | forced | 604 | 1 | 0 | boss: Boss3 has to be led into the Machine |
| Level 4-1 | natural | 172 | 0 | 0 | |
| Level 4-2 | forced | 602 | 1 | 0 | bot |
| Level 4-3 | natural | 418 | 0 | 0 | the trains pass (needs radical#479) |
| Level 4-4 | forced | 604 | 2 | 0 | two enemies counted at x -702, out of the level (natural in the first pass; look into) |
| Level 5-1 | natural | 104 | 1 | 0 | |
| Level 5-2 | natural | 304 | 3 | 0 | |
| Level 5-3 | natural | 32 | 0 | 0 | |
| Level 5-4 | natural | 300 | 1 | 0 | |
| Level 5-5 | forced | 604 | 0 | 0 | boss (the Butcher) |
| Level 6-1 | natural | 433 | 0 | 1 | one NRE in `AnimatedSprite.Activate` |
| Level 6-2 | forced | 602 | 2 | 0 | a checkpoint waits on a spawn group (look into) |
| Level 6-3 | natural | 210 | 2 | 0 | boss (the tank) |
| Level 7-1 | natural | 239 | 0 | 0 | |
| Level 7-2 | natural | 7 | 0 | 0 | |
| Level 7-3 | forced | 604 | 1 | 0 | boss arena |
| Level 7-4 | natural | 23 | 0 | 0 | cutscene |
| Level 8-1 | forced | 602 | 0 | 26202 | `Storm.Update`: a storm was flashing when `CrossfadeLights1` destroyed the lights it fades, then an NRE every frame (the game's own race, below) |
| Level 8-2 | natural | 546 | 4 | 0 | |
| Level 8-3 | natural | 148 | 0 | 0 | |
| Level 8-4 | forced | 602 | 10 | 0 | boss: BossFather's life doesn't go down to the bot's or the assist's damage |
| Level 8-5 | forced | 604 | 1 | 0 | final boss (Nekro) |

22 of 34 scenes end by themselves; the 12 forced ones are 8 boss fights and 4 levels where the bot stalls. In the first full pass (before radical#479 and the assists) 4-4 ended naturally, 4-3 didn't (its trains never left: `Renderer.isVisible` was always true). Every level's shots (one a minute) show it drawn, lit and with its HUD, with no black or missing screens; side by side with the Unity 6 player only on the check route's seven levels ([radical.md](radical.md)), not yet for the others.

Survival 0-9 are not played yet.

## The gate route

`story-warp` plays the whole story in about 34,000 frames (two to four minutes): every scene from the Tutorial to 8-5 and back to the menu, 15 s of game time each (`-mrb-level-time 15`), shots at 10 s and at each level's end. It proves every scene loads, starts, hands over to the next and draws, not that a level can be finished (the table above). Its gate entry (local config, `gate.games.mrb.routes`; full tier only):

```
"story-warp": {"tier": "full", "frames": 36000, "shot_dirs": ["play"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Tutorial", "-mrb-bot", "-mrb-god", "-mrb-skip",
           "-mrb-level-time", "15", "-mrb-until", "Menu", "-mrb-seed", "1986", "-mrb-play-shots", "10"]}
```

with `"traces": ["MRB_PLAY "]` and, in the game's `env`, `RADICAL_FIXED_DT=60` and `RADICAL_AUDIO_CLOCK=frames` (without the second the route doesn't replay: [radical.md](radical.md)). `gate.py --games mrb --routes story-warp,check --replay 3` on a Radical with the fixes above: both routes PASS, all three runs identical; 34 scenes, one exception (1-Intro's).

## U0 and U2

The same route on U2's player (`tools/upgrade/pipeline.py u2`, its GameAssembly built by `radical/build.py` with `MRB_PLAYER` on it): 34 scenes, the same one exception, and 61 of the 65 shots within 0.5 of U0's (mean difference per channel, 0-255). The largest: 2-2 at 10 s, a grey frame on U0 against the delirium sequence on U2 (the levels' timing parts slightly there; not looked into).

## Input

Keyboard by `RADICAL_INPUT_SCRIPT` through Rewired, with no MrbPlay shortcut:

- `radical/input/menu-story.txt`: the title, the mode, the level, the fighter select (Rewired's Punch), and the Tutorial loads (`run.py --play "-mrb-until 'Level 1-1'" --input radical/input/menu-story.txt --frames 6000`).
- `radical/input/level-1-1-keyboard.txt`: Level 1-1 played by keys (no bot): walking, lanes, punches and kicks reach the game (`-mrb-input-log` logs Rewired player 1's actions); Sergei moves, fights and is knocked down, and the level restarts at its checkpoint, as in the game.

Gamepads: XInput is read by Radical when the window isn't hidden (`play.py`); not tested unattended.

## Saves

`SaveData` opens `Savegame.nekro` through `MrbSaves.Open`, under `Application.persistentDataPath` (Radical's `<work>/sandbox/Le Cartel Studio/Mother Russia Bleeds`), whatever the working directory: a Radical started from the game's folder can't touch the real save. Checked:

- across a restart: a run started from the story pass's save (`run.py --save`) has chapters 0-8 unlocked; a fresh run writes a new 103-byte save with 0 and 1 unlocked;
- the real game's save: same SHA-256 before and after every run, last written by the game itself.

The real game's saves (BinaryFormatter, 5.3 type names: `Assembly-CSharp`, `mscorlib 2.0.5.0`) are refused as any other format is: the game starts from defaults. Reading them would need MrbSaves to parse that NRBF stream (Radical's BinaryFormatter is frozen); not done.

## What Radical needed (found here)

| Seen | Cause | Fix |
|---|---|---|
| Fighter select never showed its players | `Menu.ShowPlayers()` is an `IEnumerator` an AnimationEvent calls; the enumerator was dropped | radical#473 (with #463 for Start and SendMessage) |
| ... and the level button's `SetSelectedGameObject(players)` never ran | its UnityEvent's Object argument type `UnityEngine.GameObject, UnityEngine` (5.3 data) resolved to null in dn2cpp; and `persistent_calls.py` skipped every call without a type name, so `CachedInvokableCall<GameObject>` wasn't kept | radical#490 (dn2cpp resolves `"<type>, UnityEngine"` in the modules); radical#489 (`persistent_calls.py` keeps whole untyped `m_Calls` arrays) |
| No level ever loaded its next one | `GameManager.EndLevel` -> `Toolbox.ResetFilter`: `GetComponent<AudioLowPassFilter>()` was null (an engine component Radical doesn't model loaded as `Object`) | radical#491 (placeholders get their class by the type tree's name and keep `enabled`) |
| The camera never followed the player in 1-1 | `StartCoroutine` returned a Coroutine for one that had ended; MRB tests it for null | radical#459 |
| The Loading and score scenes stayed loaded and active | `SceneManager.MergeScenes` was a stub | radical#492 (`MergeScenes`, and a scene's name readable in its `sceneUnloaded`) |
| 4-3's trains never left, so its checkpoint never released | `Renderer.isVisible` always true, no `OnBecameVisible` / `OnBecameInvisible` | radical#479 |

## What is left, most important first

1. **The levels the bot doesn't finish** (table): 2-1, 3-2, 4-2, 6-2 stall for reasons not yet looked into (a spawn group that doesn't trigger in 6-2 and 8-1 may be one cause); 4-4's enemies out of the level may be a physics difference. Each needs a look with `-mrb-play` and the stuck log (checkpoints, enemies, camera).
2. **8-1's `Storm` NRE** is the game's own race, not Radical's: the checkpoint at the end of the street sends `Activate` to `Storm` (no new storms) and to `CrossfadeLights1`, which destroys `World Light` and `World Light - Background` (the two lights `Storm` fades) once the camera passes it. A storm still flashing at that moment reads a destroyed `Light` every frame; Unity would throw the same. A deterministic rerun of 8-1 (`-mrb-story 'Level 8-1'`) destroys the lights at the same point with no storm running and no exception.
3. **Bosses**: the bot can't beat 1-3, 3-4 (the Machine), 5-5, 7-3, 8-4 (BossFather takes no damage from the bot), 8-5; a human can. Scripted inputs per boss would prove them.
4. **Survival 0-9**, the score screens' records and the credits after 8-6 (the good ending) aren't played yet.
5. **The 1-Intro and 6-1 exceptions** (one each).
6. **Gamepads** tested only by hand.
7. **U2's player** (`pipeline.py u2`): the warp route runs on it as on U0's (above); the full story (600 s a level) not yet.
