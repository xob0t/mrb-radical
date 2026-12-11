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

Boss levels: 1-3, 2-3, 3-4, 4-4, 5-5, 6-3, 7-3, 8-4 (BossFather), 8-5 (each chapter's final boss ends on the score screen, EndScore merged into the level). The menu also lists PVP and Challenges, but the PC build ships no Versus or Challenge scene (the real 5.3 game doesn't either), so story and survival are the playable modes; co-op is local, players 2-4 joining with Start.

## How it is played unattended

`radical/compat/MrbPlay.cs` (hooked into the game's code by `radical/passes/Play.cs`; inert without `-mrb-play`):

- starts story or survival at a scene, as the level select does (`-mrb-story <scene>`), or lets an input script play the menus;
- player 1 is the game's own co-op bot (`-mrb-bot`), led on to the right; when it is stuck it breaks what is in the way (a door, a window) by punching it, and logs the target's life; an object or an enemy it can't beat in about a minute takes the game's own damage, counted as an **assist** per level;
- god mode is the game's `Cheats.invincible` (off in 0-1, whose story needs Sergei knocked out);
- Start and Next are pressed on loading screens, dialogs and score screens, cinematics are skipped (`-mrb-skip`);
- a level still running after `-mrb-level-time` seconds of game time is ended as the debug key N ends it (**forced**), once every player has the level's own UI (below);
- `play.json` per level: how it ended, its game time, restarts, assists, the furthest x, exceptions.

What it logs when the bot is stuck (`MRB_PLAY stuck`): the colliders ahead, the camera checkpoints and their spawn groups, the camera, and the enemies the game counts, each with its Animator state. Options for looking into a level (all flags are in `MrbPlay.cs`'s header):

- `-mrb-dump-every <s>`: every s seconds, every Enemy (life, AI type and state, Animator state, `is_visible` and `Renderer.isVisible`, the 15 s off-screen destroy timer, its target, whether `GameManager` counts it), the players (position, controls, Animator state, the bot's targets, its target, a weapon it seeks), the camera, and the colliders 4 units ahead of the bot;
- `-mrb-boss-assist`: an enemy that outlives its assist (a boss whose code refuses damage outside its windows) is offered the same damage once a second until it dies; the boss's own `Damage` still decides which hit counts;
- `-mrb-fps <n>`: `Time.captureFramerate`, for Unity's player (below).

```
python -I radical/run.py --play "-mrb-story Tutorial -mrb-bot -mrb-god -mrb-skip -mrb-level-time 600 -mrb-until Menu -mrb-seed 1986" --frames 1500000
```

### The same route in Unity's player (A/B)

`radical/unity_play.py` runs a MrbPlay route in U0's Unity 6 player: a silent copy of the player (`tools/upgrade/check.py`'s, with its hidden desktop, muted audio, PlayerPrefs, real save and LocalLow kept and put back) with the `MRB.Game.dll`, `MRB.Firstpass.dll` and `MrbRadical.dll` that `radical/build.py` made, so the hooks are in, at 1/60 s a frame (`-mrb-fps 60`). A level that ends in one engine and stalls in the other with the same bot and seed points at the engine; the same stall in both is the bot or the game. Unity plays 600 s of a level in about a minute.

```
python -I radical/unity_play.py --play "-mrb-story 'Level 6-1' -mrb-bot -mrb-god -mrb-skip -mrb-level-time 600 -mrb-until 'Level 6-2' -mrb-seed 1986"
```

Output in `<main checkout>/work/check/unity6-play-<time>/` (`player.log` has the `MRB_PLAY` lines, `play/` the shots). MrbSaves' save goes to Unity's persistentDataPath (LocalLow): check.py reports it as a LocalLow change and puts LocalLow back.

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

### Radical against Unity, level by level (2026-12-11)

The same MrbPlay route (bot, god mode, `-mrb-skip`, seed 1986) per level, in Radical (main with radical#473, #489-#492) and in Unity's player (`unity_play.py`); end, game time and furthest x:

| Level | Radical | Unity | Verdict |
|---|---|---|---|
| 2-1 | natural, 491 s, x 274 | forced, x 180 | not Radical (the bot gets further in Radical) |
| 3-2 | forced, x 29.9 | forced, x 29.9 | the bot |
| 4-2 | forced, x 122.1 | forced, x 122.0 | the bot |
| 4-4 | natural, 289 s | natural, 232 s | ends in both |
| 6-2 | natural, 475 s, 216 exceptions | natural, 385 s, 184 exceptions | ends in both; `Enemy.UpdateAI` NRE in both: the game's |
| 6-1 | **forced, x 14.3** | natural, 375 s, x 145.9 | **Radical** (below) |
| 1-3, 3-4, 5-5, 7-3, 8-5 | forced | forced, same x | the bot (bosses) |
| 8-4 | forced | forced | the bot: the Father can only be hit from the air while he climbs his ladder, and the bot never jumps |
| 8-6 (good ending) | natural, 36 s, then the menu | natural, 37 s | ends in both |
| Survival 0-9 | forced at 300 s (god mode: no end) | the same, same x | play in both; Survival 5's exceptions in both (72 / 107) |
| 1-Intro (started on its own) | natural, no exception | natural, no exception | its exception needs the run from 0-1 (below) |
| 0-1 → 1-Intro → 1-1 (chained) | 1-Intro: 1 exception (`Player.Update` NRE) | 1-Intro: none | **Radical**; 0-1's `Enemy.ManageAI` NREs are in both (9 / 5) |
| 5-4 → 5-5 → 6-1 (chained) | 6-1 natural, 523 s, 1 exception (`AnimatedSprite.Activate` NRE) | 6-1 natural, 489 s, none | **Radical** (the exception); 6-1 ends in both this way |

**6-1 in Radical, started on its own:** the stall above was on a Radical from before radical#493 (script start order), #486 (Unity's first frame) and #497 (the frame audio clock). It is gone on main `0fe20e59` with the same GameAssembly, bot and seed: 6-1 alone ends naturally there at 399 s (Unity: 384 s), and at 438 s with the fixes below. The runs parted by timing (the bot reached the cops early), so it was one of those three; which one wasn't bisected.

**The two Radical-only exceptions: Radical's, fixed in Radical (MRB needs no change):**
- 1-Intro, `Player.Update`: the null is `GameManager.camera_following` (found with gdb on `dn2cpp_throw_null_reference`). 1-Intro's `GameManager.Awake` sets it from a camera with no CameraFollowing, then `ResetPlayers()` `Destroy`s the player carried over from 0-1. Unity disables a destroyed object's scripts at once, so that player never updates again; Radical destroyed after LateUpdate and ran its Update. Fixed by radical#504 (Unity's Destroy timing, with the `destroy-timing` conformance probe): the 0-1 → 1-Intro chain has no exception in 1-Intro.
- 6-1, `AnimatedSprite.Activate`: one `CameraCheckpoint`'s `active_objects` holds the **Moto prefab asset** (the scene data references `Moto.prefab` by GUID), not a scene object. `CheckObjects` sees it `activeSelf` and sends it `Activate`. Unity sends nothing to an asset (it is in no hierarchy); Radical ran the asset's script, which had never woken. Fixed by radical#505 (the `asset-object` conformance probe): the 5-4 → 5-5 → 6-1 chain plays 6-1 to its end (387 s) with no exception.

## Bosses and Survival (2026-12-13)

All 9 boss levels (1-3, 2-3, 3-4, 4-4, 5-5, 6-3, 7-3, 8-4, 8-5) are beaten in Radical on PC (U2 player, `radical` `main` `688d93e8`) by deterministic pure-keyboard routes (`radical/input/bosses/boss-<lvl>.txt`) with 0 restarts, 0 assists, 0 exceptions and 0 errors, and replay identically through `RADICAL_INPUT_SCRIPT` (no pilot or Rewired hook active).

- **How routes are recorded (`radical/compat/MrbRoute.cs`, `radical/passes/Play.cs`):** `Play.cs` routes `Rewired.Player` action-name queries through `MrbRoute` (pass-through unless `-mrb-pilot` or `-mrb-keys` is given). `-mrb-pilot` fights using Rewired's keyboard map only (`W A S D K L I O E`) and writes what it held to `<play-out>/route.txt` with `# mrb-anchor <frame>`. The committed route is that file fed back to `RADICAL_INPUT_SCRIPT` (`run.py --input`), without `-mrb-pilot` or `-mrb-keys`.
- **Port-level 5.3 → 6 repair (`radical/passes/Animators.cs`):** `Character.Start` calls `anim.Rebind()` and `anim.Play("Idle")`, leaving Animator parameters at default (`Life = 0`) until `LateUpdate`. Bosses activated mid-level (1-3's Boss1; Boss2 and Boss7 share the pattern) evaluate `Any State -> Dead` on `Life == 0` in their first animator update and stay dead-posed in both Unity 6 (U0) and Radical. `Animators.cs` sets `Life` right after `Rebind()` in `Character.Start`.
- **Engine bugs fixed in Radical along the way:**
  - `radical#508` (`anim/exit-time-nonlooping`): fixed 8-4's BossFather freezing in `FallUp` after the first hit.
  - `radical#543` (`player: a script turned on after the Update pass starts before the frame's end`): fixed 6-3's fleeing `Boss6Prefab` flying off-screen with `gravityScale == 0`.
- **Determinism note (`Collider2D.bounds`):** `MrbRoute`'s pilot avoids `Collider2D.bounds` in `Update()` (it computes bottom-center from `BoxCollider2D` + `TransformPoint`) because querying `.bounds` syncs Physics2D transforms mid-Update and perturbed 7-3 relative to a pure `RADICAL_INPUT_SCRIPT` replay.

| Level | Boss | Route | Next scene | Radical U2 (pure replay) | Unity 6 (`unity_play.py`, `-mrb-pilot`) | Notes |
|---|---|---|---|---|---|---|
| Level 1-3 | Boss1 | `radical/input/bosses/boss-1-3.txt` | Level 2-1 | natural, f5497 (87.5 s) | natural, f5175 (77.9 s) | needed `Animators.cs` in both Unity 6 and Radical |
| Level 2-3 | Boss2 | `radical/input/bosses/boss-2-3.txt` | Level 3-1 | natural, f15865 (260.3 s) | natural, f25982 (425.7 s) | |
| Level 3-4 | Boss3 (Machine) | `radical/input/bosses/boss-3-4.txt` | Level 4-1 | natural, f11419 (188.2 s) | natural, f31642 (520.0 s) | Focus punch (`hold K` ~0.35 s, `ejection_focus_force = 14, 8`) from his right knocks him into the Machine 3 times |
| Level 4-4 | Boss4 | `radical/input/bosses/boss-4-4.txt` | Level 5-1 | natural, f13885 (227.3 s) | natural, f15050 (242.2 s) | |
| Level 5-5 | Boss5 (Butcher) | `radical/input/bosses/boss-5-5.txt` | Level 6-1 | natural, f15427 (253.0 s) | natural, f21431 (348.2 s) | |
| Level 6-3 | Tank + Boss6Prefab | `radical/input/bosses/boss-6-3.txt` | Level 7-1 | natural, f11995 (197.8 s) | forced (pilot blocked at x 23.0 reaching weapon; `-mrb-bot` ends naturally in Unity) | needed `radical#543` so Boss6Prefab lands and is beatable |
| Level 7-3 | Boss7 | `radical/input/bosses/boss-7-3.txt` | Level 7-4 | natural, f27958 (461.8 s) | natural, f28588 (467.7 s) | hit from behind (`-dir_x`) past helmet |
| Level 8-4 | BossFather | `radical/input/bosses/boss-8-4.txt` | Level 8-5 | natural, f6168 (98.7 s) | boss down to 3 HP, escaped on a missed ladder climb (same FallUp/ladder rules) | jump-kick on ladder (`special` 4/5); needed `radical#508` |
| Level 8-5 | Nekro (Wall/Legs/Nekro) | `radical/input/bosses/boss-8-5.txt` | Level 8-6 → Menu | natural, f46426 (768.8 s); 8-6 f48595 (36.1 s) | walls 90 → 10 HP before closing walls trapped pilot (same phase-1 wall rules; 8-6 natural 37 s) | throw dropped heads (`O`) at `BossWall` (`weapon_damage = 1`, `npc_damage = 0`), trigger `CameraCheckpoint2`, beat `BossLeg` + `BossNekro`, plays good ending 8-6 to Menu |

### Survival mode (without `-mrb-god`)

Survival waves are endless (`Survival.LaunchNextWave` increments indefinitely), so a Survival run ends when all players die, merging `EndScore` (Final Score screen) and returning to `Menu`. Verified without `-mrb-god`:

- **Survival 0 (Radical U2, `-mrb-bot`):** natural end at 375.8 s (f22741), `EndScore` loaded/merged at f22692 → `Menu`, 0 restarts, 0 exceptions, 0 errors.
- **Survival 0 (Radical U2, `-mrb-pilot` and pure `RADICAL_INPUT_SCRIPT` replay of `radical/input/survival-0.txt`):** natural end at 284.8 s (f17277, exact frame match), `EndScore` at f17219 → `Menu`, 0 restarts, 0 assists, 0 exceptions, 0 errors. Backbuffer screenshot at f17250 confirms Final Score renders cleanly (Sergei spotlight, kills/combo/wave/score/total, prompt).
- **Survival 0 (Unity 6 player, `unity_play.py`, `-mrb-pilot`):** natural end at 211.9 s (f13231) → `Menu`, 0 restarts, 0 assists, 0 exceptions, 0 errors.
- **Survival 1 (Radical U2, `-mrb-pilot`):** natural end at 82.1 s → `Menu`, 0 restarts, 0 assists, 0 exceptions, 0 errors.

## The gate route

`story-warp` plays the whole story in about 34,000 frames (two to four minutes): every scene from the Tutorial to 8-5 and back to the menu, 15 s of game time each (`-mrb-level-time 15`), shots at 10 s and at each level's end. It proves every scene loads, starts, hands over to the next and draws, not that a level can be finished (the table above). Its gate entry (local config, `gate.games.mrb.routes`; full tier only):

```
"story-warp": {"tier": "full", "frames": 36000, "shot_dirs": ["play"], "expect": ["MRB_PLAY done levels=34"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Tutorial", "-mrb-bot", "-mrb-god", "-mrb-skip",
           "-mrb-level-time", "15", "-mrb-until", "Menu", "-mrb-seed", "1986", "-mrb-play-shots", "10"]}
```

with `"traces": ["MRB_PLAY "]` and, in the game's `env`, `RADICAL_FIXED_DT=60` (Radical mixes the null audio output on game frames in such a run since radical#497; before it, the route didn't replay: [radical.md](radical.md)). `gate.py --games mrb --routes story-warp,check --replay 3` on a Radical with the fixes above: both routes PASS, all three runs identical; 34 scenes, one exception (1-Intro's).

`expect` (radical's `gate.py`, docs/gate.md) makes the gate fail the route when a run doesn't log `MRB_PLAY done levels=34`, even when both sides of an A/B agree: an A/B alone passed every gate while both sides stopped in 4-2 (below).

**Where a forced end has to wait.** `GameManager.EndLevel` saves each player's score through `Player.player_score`, the level's `PlayerUI`, which `Player.StartLevel` finds only once the level's start animation (its opening cinematic, the camera travelling) is over. Until then the player carried over from the last level holds that level's destroyed UI, and `EndLevel` throws (`PlayerScore.ResetScore` → `Text.set_text` on a destroyed `Text`) and never loads the next level. 4-2's opening dialog runs past 15 s, so story-warp's end at 15 s raced it: `EndLevel` reaches the save 1.5 s later, and the player gets its UI 75-97 frames after the forced end, when MrbPlay's Start presses close the dialog. Which came first moved with any one-frame change (radical#486's first-frame clock flipped it on 2026-12-11), and Unity's own player loses the race the same way (`unity_play.py`: the same exception, then 4-2 until the timeout). The game's debug key N has the race too. So MrbPlay ends a level only once every player has its UI (at most 30 s late, `MRB_PLAY force_end waits for the players' UI`): story-warp waits in 4-2 alone and ends it at 25.6 s.

With `-mrb-dump-every`, MrbPlay also logs `MRB_PLAY score_ui live|gone` when the first player's UI changes (and `-mrb-dump-every` now dumps in every level of a run, not only the first).

### Boss and Survival gate routes (full tier)

Local config entries for `gate.games.mrb.routes` (add after this PR merges; full tier only):

```json
"boss-1-3": {"tier": "full", "frames": 6500, "input": "radical/input/bosses/boss-1-3.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 1-3 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 1-3", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 2-1", "-mrb-seed", "1986"]},
"boss-2-3": {"tier": "full", "frames": 17500, "input": "radical/input/bosses/boss-2-3.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 2-3 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 2-3", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 3-1", "-mrb-seed", "1986"]},
"boss-3-4": {"tier": "full", "frames": 13000, "input": "radical/input/bosses/boss-3-4.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 3-4 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 3-4", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 4-1", "-mrb-seed", "1986"]},
"boss-4-4": {"tier": "full", "frames": 15500, "input": "radical/input/bosses/boss-4-4.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 4-4 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 4-4", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 5-1", "-mrb-seed", "1986"]},
"boss-5-5": {"tier": "full", "frames": 17000, "input": "radical/input/bosses/boss-5-5.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 5-5 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 5-5", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 6-1", "-mrb-seed", "1986"]},
"boss-6-3": {"tier": "full", "frames": 13500, "input": "radical/input/bosses/boss-6-3.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 6-3 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 6-3", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 7-1", "-mrb-seed", "1986"]},
"boss-7-3": {"tier": "full", "frames": 30000, "input": "radical/input/bosses/boss-7-3.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 7-3 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 7-3", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 7-4", "-mrb-seed", "1986"]},
"boss-8-4": {"tier": "full", "frames": 7500, "input": "radical/input/bosses/boss-8-4.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 8-4 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 8-4", "-mrb-god", "-mrb-skip", "-mrb-until", "Level 8-5", "-mrb-seed", "1986"]},
"boss-8-5": {"tier": "full", "frames": 51000, "input": "radical/input/bosses/boss-8-5.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Level 8-5 natural", "MRB_PLAY end Level 8-6 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Level 8-5", "-mrb-god", "-mrb-skip", "-mrb-until", "Menu", "-mrb-seed", "1986"]},
"survival-0": {"tier": "full", "frames": 19000, "input": "radical/input/survival-0.txt", "shot_dirs": ["play"], "expect": ["MRB_PLAY end Survival 0 natural"],
  "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-story", "Survival 0", "-mrb-skip", "-mrb-until", "Menu", "-mrb-seed", "1986"]}
```

Verified with `gate.py --base HEAD --games mrb --routes boss-1-3,boss-2-3,boss-3-4,boss-4-4,boss-5-5,boss-6-3,boss-7-3,boss-8-4,boss-8-5,survival-0 --replay 2 --jobs 1` on Radical `688d93e8` (U2 player): **10 pass, 0 diff, 0 fail** (every route ends naturally with 0 restarts, 0 assists, 0 exceptions and 0 errors, and both replays have identical state hashes and `MRB_PLAY` traces).

## U0 and U2

The same route on U2's player (`tools/upgrade/pipeline.py u2`, its GameAssembly built by `radical/build.py` with `MRB_PLAYER` on it): 34 scenes, the same one exception, and 61 of the 65 shots within 0.5 of U0's (mean difference per channel, 0-255). The largest, 2-2 at 10 s, is explained below.

### The full story on both (2026-12-11)

The full-story run above (`-mrb-level-time 600`, seed 1986) on U0's and on U2's player, back to back on one Radical (main `e0fc381`) and this repo's `98a2693`. Both: exit 0, Tutorial to 8-5 and back to the menu.

| Scene | U0 end, s | U2 end, s | |
|---|---|---|---|
| Tutorial to 5-1 (17 scenes) | | | **the same in every one**: end, game time to 0.1 s, assists, exceptions (1-Intro 1 each) |
| 5-2 | natural 281.7 | natural 271.9 | the runs part here (below) |
| 5-3 | natural 24.9 | natural 27.9 | |
| 5-4 | natural 422.4 | natural 192.8 | |
| 5-5 | forced | forced | |
| 6-1 | natural 370.8 | natural 449.3 | one `AnimatedSprite.Activate` NRE on both |
| 6-2 | forced | natural 401.1 | |
| 6-3 | natural 247.0 | natural 241.7 | |
| 7-1 | natural 186.4 | natural 163.6 | |
| 7-2 | natural 7.3 | natural 7.3 | |
| 7-3 | natural 536.0 | forced | |
| 7-4 | natural 21.6 | natural 22.1 | |
| 8-1 | forced | forced | no `Storm` exceptions on either this time |
| 8-2 | natural 424.7 | natural 386.3 | |
| 8-3 | natural 104.8 | natural 138.2 | |
| 8-4 | forced | forced | 10 assists on both |
| 8-5 | forced | natural 363.1 | U2: the bot beat Nekro; one `BossLeg.Update` NRE; 8-6 (the good ending) then played to the menu |

Against the earlier U0 pass (`story3`, an older Radical) the U0 column itself moved (2-1, 4-3, 4-4, 6-2, 7-3 end differently), so only the two columns above, on one Radical, compare.

**Where they part.** Through 5-1 the two runs give the same play trace (MrbPlay's lines, with U0's AssetRipper `_0` name suffixes and instance ids set aside). In 5-2 alone (`-mrb-story 'Level 5-2'`), every GameObject, Rigidbody2D and Animator is the same up to frame 3175 (`RADICAL_STATE_HASH_DETAIL` compared by path); at 3176 `UnityEngine.Random`'s state differs, because the game's `ParticleCheck.LateUpdate` draws one `Random.Range(0, 1)` per live particle and a sub-emitter's target holds one particle more on U2. That particle goes back to frame 2645: the door explosion's `ExplosionDoor` is the same on both (the same particles die in the same frames), but its death sub-emitter target `SubExplosionDoor` gets one more child on U2. Every particle field the simulation reads is the same on both sides (all 217 systems, paired by hierarchy path), so it isn't the data: Radical seeds each death sub-emission with `p.seed ^ (system_id * 0x9e3779b9)`, `system_id` being the target's instance id (`runtime/particles/simulate.cpp`, `source_of`), and draws the rate emission's phase from it (`run_schedule`). `SubExplosionDoor` emits 1 a second over its 0.1 s duration, so whether a death adds a particle depends on the instance id, which differs between U0 and U2 (their objects load in another order). Unity draws this from its own random, so neither matches it exactly; from 5-2 on each run is a valid play of its own.

**2-2 at 10 s, and 1-2 at 60 s, 3-1 at 60 s: U0 was wrong, U2 right; fixed in U0.** These U0 shots were a flat (128, 128, 128) frame where U2 shows the berserk and delirium look (red, RGB split, tearing), at the same timing. U0's shaders come from the earlier Vita port's translator, and `tools/upgrade/shaders.py` kept the extra passes the translator adds inside the game's SubShader for the Vita: `Hidden/Colorful/LensDistortionBlur` had 3 passes on U0 (the game: 1) and `Hidden/Colorful/Wiggle` 3 (the game: 2). `LensDistortionBlur` blits with pass -1, which draws every pass, so U0 drew the Vita's fused `MRB_BERSERK` pass on PC too. `shaders.py` now drops the translator's `MRB_` passes ([upgrade.md](upgrade.md), Shaders). A U0 rebuilt with it, the same levels alone with a shot a second: 1-2 had 8 flat grey shots (66-73 s), 2-2 10 (7-16 s), 3-1 4 (70-73 s); now none (the only flat shots left are the black level-end fades, as on U2).

**Converter fixes.** Particle systems paired by hierarchy path (all 217, `resources.assets` included), against U0's editor upgrade: `ShapeModule.m_Scale` took 5.3's `boxX/Y/Z` for every shape, where 5.3 reads them for Box only and the editor carries them over for Box (58 systems) and gives the other shapes 1 (28 had 2 x 4); `cullingMode` gave every local system 1, where the editor gives 1 only to one 5.3 could cull (no sub-emitters, collision, velocity limit or per-frame random force: 2 of 6) and 3 to the rest; a two-constants start lifetime with a 0 lower bound gets the editor's 0.0001 (7 systems); a texture sheet's frame over time of 1.0 gets the editor's 0.9999 (201 systems). Every field the simulation reads now matches U0's in all 217 systems (32 differed in the scene files alone).

## Input

Keyboard by `RADICAL_INPUT_SCRIPT` through Rewired, with no MrbPlay shortcut:

- `radical/input/menu-story.txt`: the title, the mode, the level, the fighter select (Rewired's Punch), and the Tutorial loads (`run.py --play "-mrb-until 'Level 1-1'" --input radical/input/menu-story.txt --frames 6000`).
- `radical/input/level-1-1-keyboard.txt`: Level 1-1 played by keys (no bot): walking, lanes, punches and kicks reach the game (`-mrb-input-log` logs Rewired player 1's actions); Sergei moves, fights and is knocked down, and the level restarts at its checkpoint, as in the game.

Gamepad by `RADICAL_INPUT_SCRIPT`, with MrbPlay pressing nothing (`-mrb-no-press`):

- `radical/input/pad-tutorial.txt`: the title, the mode, the level, the fighter select and the loading screen by Start, then the Tutorial by the left stick, X (Punch), Y (Kick) and A (Jump), and a pause and resume by Start (`run.py --play "-mrb-until 'Level 1-1' -mrb-no-press -mrb-input-log -mrb-seed 1986" --input radical/input/pad-tutorial.txt --frames 3800`).
- The script's joystick 1 is named as Unity's Windows player names an XInput pad, "Controller (Xbox One For Windows)", with Unity's Windows layout (Radical's `runtime/input/xinput_win32.cpp`: button 0 A, 1 B, 2 X, 3 Y, 7 Start; axis 0 and 1 the left stick, up -1). A real pad in `play.py` comes in the same way.
- How Rewired reads it: `Rewired_Windows_Lib` (the shipped one too) is a 3-type stub with no native calls, so Rewired's Windows input is Unity's legacy `Input` (`GetJoystickNames`, the `JoyNAxisM` axes of the InputManager, `GetKey(JoystickNButtonM)`). It matches the name against its hardware definitions' `fallback_Windows` lists, case-insensitively: "Xbox One Controller", whose elements go through Rewired's Gamepad template to the game's joystick map. The fighter select then shows Xbox button prompts.
- What reaches the game (`-mrb-input-log`): Start, Punch, Kick, Jump, and Horizontal / Vertical ±1 from the stick; the pause menu opens and closes. No engine change was needed.
- Gate route `pad-tutorial` (full tier; local config `gate.games.mrb.routes`): `{"tier": "full", "frames": 3800, "input": "radical/input/pad-tutorial.txt", "shots": [900, 1450, 1700, 2000, 2500, 3000, 3700], "args": ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-until", "Level 1-1", "-mrb-no-press", "-mrb-input-log", "-mrb-seed", "1986"]}`. `gate.py --games mrb --routes pad-tutorial --replay 3`: PASS, the three runs identical.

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
| 8-4's BossFather froze in `FallUp` after the first hit | non-looping Animator exit-time transitions checked `e < 1` once and kept `e >= 1` eligible forever | radical#508 |
| 6-3's fleeing `Boss6Prefab` flew off-screen with `gravityScale == 0` | scripts enabled after `Update` (e.g. from an AnimationEvent) did not run `Start` before end-of-frame | radical#543 |

## What is left, most important first

1. **No level stalls only in Radical** now: 6-1 started on its own ends on Radical's main (above). The stalls in 2-1, 3-2 and 4-2 end the same way in Unity's player: the bot's limits, not Radical's.
2. **8-1's `Storm` NRE** is the game's own race, not Radical's: the checkpoint at the end of the street sends `Activate` to `Storm` (no new storms) and to `CrossfadeLights1`, which destroys `World Light` and `World Light - Background` (the two lights `Storm` fades) once the camera passes it. A storm still flashing at that moment reads a destroyed `Light` every frame; Unity would throw the same. A deterministic rerun of 8-1 (`-mrb-story 'Level 8-1'`) destroys the lights at the same point with no storm running and no exception.
3. **Gamepads**: an XInput pad plays the menus and the Tutorial by script ("Input"); other pads (DualShock through DirectInput names) not tried.
4. **U2's player** (`pipeline.py u2`): the full story runs on it as on U0's, the same through 5-1 ("U0 and U2"); from 5-2 on they part through Radical's sub-emitter seeding, which takes the target system's instance id (not a data difference). All 9 boss routes and Survival 0 are recorded and verified on U2.
