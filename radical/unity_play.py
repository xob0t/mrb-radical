"""Runs MrbPlay (radical/compat/MrbPlay.cs) in Unity's own player, for an A/B of a level against Radical.

    python -I radical/unity_play.py --play "-mrb-story 'Level 8-4' -mrb-bot -mrb-god -mrb-level-time 300 -mrb-seed 1986"
        [--timeout <s>]

The same game code Radical runs, in U0's Unity 6 player: a silent copy of the player (tools/upgrade/check.py: hard
links, Unity's audio off) whose MRB.Game.dll, MRB.Firstpass.dll and MrbRadical.dll are the ones radical/build.py made
(its MRB_RADICAL_WORK), so MrbPlay's hooks (radical/passes/Play.cs) are in. It runs as check.py runs a player: hidden
desktop, PlayerPrefs, the real save and LocalLow saved and put back. Game time is 1/60 s a frame (-mrb-fps 60, Unity's
captureFramerate), as in run.py's Radical runs. A level that ends in Unity and stalls in Radical (or the reverse), with
the same bot and seed, points at the engine; the same stall in both is the game or the bot.

Output: work/check/unity6-play-<time>/: player.log (the MRB_PLAY lines), play/ (play.json and shots), summary.json.
"""

import argparse
import os
import shlex
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import check  # noqa: E402
import paths  # noqa: E402

PORT_ASSEMBLIES = ("MRB.Game.dll", "MRB.Firstpass.dll", "MrbRadical.dll")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--play", required=True, help="MrbPlay's arguments (-mrb-play, -mrb-play-out and -mrb-fps are added)")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds before the run is killed (default 1800)")
    a = ap.parse_args()
    player = Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"
    build_work = Path(os.environ["MRB_RADICAL_WORK"]) if os.environ.get("MRB_RADICAL_WORK") else paths.work() / "radical"
    linked = build_work / "recovered" / "x64-release-dn2cpp" / "linked"
    missing = [n for n in PORT_ASSEMBLIES if not (linked / n).is_file()]
    if missing:
        sys.exit(f"no {', '.join(missing)} in {linked}: run python -I radical/build.py first")
    # One copy per run: two runs at once (this and check.py, or two of these) must never clear each other's player.
    dest = paths.work() / "check" / f"player-play-{os.getpid()}"
    check.silent_copy(player, dest)
    managed = dest / paths.DATA_DIR_NAME / "Managed"
    for name in PORT_ASSEMBLIES:
        target = managed / name
        if target.exists():
            target.unlink()  # a hard link to the built player: replace it, never write through it
        shutil.copy2(linked / name, target)
    game_args = ["-mrb-play", "-mrb-play-out", "{out}/play", "-mrb-fps", "60"] + shlex.split(a.play)
    try:
        out = check.run(player=dest, game_args=game_args, kind="unity6-play", timeout=a.timeout)
    finally:
        shutil.rmtree(dest, ignore_errors=True)
    print(out)


if __name__ == "__main__":
    main()
