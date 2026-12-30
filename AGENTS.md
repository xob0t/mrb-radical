# Working in this repo

This is the Mother Russia Bleeds (MRB) port on [Radical](https://github.com/xob0t/radical), for PC and the PS Vita. Radical, the generic engine, is `xob0t/radical`, checked out as a sibling `radical` (or wherever `RADICAL_ROOT` points). Read Radical's `AGENTS.md` and `docs/plan.md`, and this repo's [docs/plan.md](docs/plan.md), first. Radical's rules on the user's PC (headless/hidden runs, `--frames N`), content hygiene, shared hardware, and building/running apply here too.

Facts about one PC (which consoles and Vita host it uses, their locks, where the game and the other checkouts are) aren't in this repo. The tools read them from Radical's local config (Radical's `docs/local-config.md`); notes for agents on that PC go in `AGENTS.local.md` (gitignored) in the main checkout: the parent of `git rev-parse --path-format=absolute --git-common-dir`, which a worktree shares. Read it before touching consoles, the Vita host or locks; `CLAUDE.md` includes it only when it is in the checkout you work in.

## What this port is

MRB shipped on Unity 5.3.6p5 (Mono, .NET 3.5). Radical runs Unity 6 data, so this port converts the shipped game to Unity 6000.3.23f1 using the editor-free U2 converter ([docs/converter.md](docs/converter.md); the earlier U0 Unity editor pipeline in [docs/upgrade.md](docs/upgrade.md) remains as the PC reference). That Unity 6 build is then the input to Radical's direct-Mono pipeline (`dn2cpp`), as Rubinite's shipped build is for `rubinite-radical`.

## Where code goes

- This repo holds everything specific to MRB: the Unity 6 upgrade/converter pipeline and its repair rules, Cecil passes for 5.3 → 6000.3 API changes, the Radical game pack, store/middleware stubs (Steamworks, Rewired's native parts, XInput), input scripts, comparisons with the real game, and Vita packaging / browser VPK builder.
- Anything generic goes in `xob0t/radical`. When MRB needs a new engine feature or hook, open one PR in `xob0t/radical` for the generic side and one PR here for MRB's side, naming each other.
- Fix the cause, not the instance: find a bug's root cause and fix the whole class of bug, in Radical when it is generic or through a generic port mechanism (rule tables, passes) rather than a hook for one object, clip or scene, and check how widespread it is. Patch a single instance only when the systemic fix would do more harm than good or be far too complicated for what it buys, and say why in the PR.
- Take Radical's shared port helpers instead of copying them (Radical's `docs/game-pack.md`, "Port helpers").

## The earlier Unity 2018.2 Vita port

`mother-russia-bleeds-vita` (MRB's Unity 2018.2.19f1 Vita port, on `vita-port-kit`) already solved much of the export: its AssetRipper settings, the D3D9 → ShaderLab shader translator, sprite pivot/rect repair, duplicate-fileID repair, wav header repair and the 5.3 API notes in its `docs/`. Read its docs before redoing any of that.

- That checkout is **read-only**, and so is its `work/`.
- **License boundary:** that port and `vita-port-kit` are GPL-3.0. Never copy their code into this repo or into Radical. This repo may run their tools as separate programs (for example to produce the translated shaders or an export into this repo's `work/`) and read their docs; anything that lands here is written fresh.
- Its Vita-only quality cuts (texture halving, crowd/AI throttles, characters on demand, HEVAG audio) are not part of the PC upgrade. The Unity 6 build is the PC game as shipped; Vita performance work lives in Radical's engine and in this port's Vita packaging/passes (`docs/vita.md`, `docs/vita-perf.md`).

## Content

- Output goes under `work/` (gitignored). Game data, DLLs, exported projects, shader binaries, screenshots and saves stay out of git.
- The game install is **read-only**. The PC game folder holds the user's real `Savegame.nekro`: never write, move or delete it. Runs of the Unity 6 player use their own save location under `work/`.
- Never run the shipped game's own `.exe` (its Steamworks init can launch Steam). Reference captures of the real game need the user's OK first.

## How changes land

- Repo `xob0t/mrb-radical`, default branch `main`. Like Radical, it holds no local setup: console addresses, host names, user paths and lock paths stay in the local config and the gitignored `AGENTS.local.md`, never in tracked files, commits or PR text.
- Work in your own git worktree on a branch named `<area>/<short-topic>`. Push and open a PR against `main` with `gh pr create` describing what changed, how you verified it, and what's left.
- If a PR changes what is drawn and you already have before/after screenshots from verifying it, attach them to the PR with `gh pr create --attach <file>` or `gh pr edit <n> --attach <file>`. Never commit screenshots to the branch.

Running MRB in Radical (build, the check route, A/B of a Radical change): [docs/radical.md](docs/radical.md).
