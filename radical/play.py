"""Plays Mother Russia Bleeds in Radical, for a person: a window, sound, keyboard and gamepad, no frame limit.

    python -I radical/play.py [--work <folder>] [--game-assembly <GameAssembly.dll>]

This opens a focused window and plays sound: it is for a person at the PC, never for an agent or a test (those use
radical/run.py, hidden and silent). It runs U0's Unity 6 player (work/build/player, or MRB_PLAYER) with the
GameAssembly radical/build.py built, in a work folder that stays between sessions (default work/radical/play), so the
game's save (Savegame.nekro in persistentDataPath, radical/compat/MrbSaves.cs) and its options carry over. The real
game's save is never opened.

Controls are the game's own (Rewired): keyboard WASD to move, K punch, I kick, L jump, Return start; an XInput gamepad
as in the game. Close the window to quit.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import locate  # noqa: E402
import paths  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, help="Radical's work folder: the save and options live in it "
                    "(default work/radical/play)")
    ap.add_argument("--game-assembly", type=Path, help="the GameAssembly.dll to run (default: radical/build.py's)")
    a = ap.parse_args()
    radical_root = locate.radical(needs=("pipeline",), exe=True)
    exe = radical_root / "build" / "radical.exe"
    game = Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"
    build_work = Path(os.environ["MRB_RADICAL_WORK"]) if os.environ.get("MRB_RADICAL_WORK") else paths.work() / "radical"
    ga = a.game_assembly or build_work / "recovered-build" / "x64-dn2cpp" / "GameAssembly.dll"
    if not ga.is_file():
        sys.exit(f"no {ga}: run python -I radical/build.py first")
    schemas = Path(os.environ.get("MRB_SCHEMAS") or (radical_root / "work" / "typetrees"))
    work = (a.work or paths.work() / "radical" / "play").resolve()
    work.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RADICAL_")}
    cmd = [str(exe), "--game", str(game), "--game-assembly", str(ga), "--work", str(work), "--schemas", str(schemas)]
    print(f"playing: {work} (close the window to quit)")
    sys.exit(subprocess.run(cmd, env=env).returncode)


if __name__ == "__main__":
    main()
