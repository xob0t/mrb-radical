"""Builds MRB's code for Radical: the Unity 6 player that U0 built (work/build/player) through Radical's direct-Mono
pipeline (tools/recovered/build.py) and dn2cpp, into a GameAssembly.dll that radical.exe runs.

    python -I radical/build.py [options or stages forwarded to Radical's tools/recovered/build.py]
    python -I radical/build.py --pack-only        # write the game pack only

The game pack is radical/pack.json plus the build identity of the player it runs on. The player is this repo's own
build, and every U0 rebuild changes its assemblies' bytes, so the pack's game.builds isn't kept in git: this script
hashes the player's Managed/*.dll and writes the full pack to work/radical/pack/game-pack.json (paths in it point
back here through ${MRB_RADICAL}). MRB_RADICAL_WORK replaces work/radical, so two builds (main's and a branch's) don't
overwrite each other; the GameAssembly is then <MRB_RADICAL_WORK>/recovered-build/x64-dn2cpp/GameAssembly.dll. Radical's build identity check then holds the build to exactly those files.

--pack, --work, --game and --backend are this wrapper's (work/radical, the player, dn2cpp) and are refused.
Defaults: --arch x64, --backend dn2cpp. Builds run at idle priority (Windows).
"""

import hashlib
import json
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

RESERVED = ("pack", "work", "game", "backend")


def player() -> Path:
    """The Unity 6 player: U0's (work/build/player), or MRB_PLAYER (U2's is work/u2/player)."""
    p = Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"
    if not (p / paths.DATA_DIR_NAME / "Managed" / "MRB.Game.dll").is_file():
        sys.exit(f"{p} is not U0's player (no {paths.DATA_DIR_NAME}/Managed/MRB.Game.dll): "
                 "run python -I tools/upgrade/pipeline.py all first")
    return p.resolve()


def work() -> Path:
    """This wrapper's work folder: work/radical, or MRB_RADICAL_WORK (a gate building main and a branch side by side)."""
    w = os.environ.get("MRB_RADICAL_WORK")
    return Path(w).resolve() if w else paths.work() / "radical"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _repath(value):
    """A path of the template (relative to radical/) as a path of the written pack."""
    return "${MRB_RADICAL}/" + value


def write_pack(game: Path) -> Path:
    """work/radical/pack/game-pack.json: radical/pack.json with the player's build identity."""
    data = json.loads((HERE / "pack.json").read_text(encoding="utf-8"))
    managed = game / data["game"]["managed_dir"]
    files = {f"{data['game']['managed_dir']}/{f.name}": sha256(f) for f in sorted(managed.glob("*.dll"))}
    stamp = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    data["game"]["install"] = str(game)
    data["game"]["builds"] = [{"name": f"player {stamp}", "files": files}]
    # Pack assemblies the player doesn't have are left out: U2's player has no Unity.TextMeshPro or
    # Unity.InternalAPIEngineBridge.004 (the 5.3 game never used them; U0's editor adds them with the ugui package).
    have = {f.stem for f in managed.glob("*.dll")}
    data["assemblies"] = [a for a in data["assemblies"] if a.get("replacement") or a["name"] in have]
    for key in ("rules", "pass_sources"):
        if key in data:
            data[key] = [_repath(v) for v in data[key]]
    if "vita" in data and data["vita"].get("cg_programs"):
        data["vita"]["cg_programs"] = _repath(data["vita"]["cg_programs"])
    for asm in data["assemblies"]:
        rep = asm.get("replacement")
        if rep:
            rep["sources"] = [_repath(v) for v in rep["sources"]]
    out = work() / "pack"
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2) + "\n"
    target = out / "game-pack.json"
    if not target.is_file() or target.read_text(encoding="utf-8") != text:
        target.write_text(text, encoding="utf-8")
    return out


def reserved(args):
    out = []
    for a in args:
        if a == "--":
            break
        if a.startswith("--") and len(a) > 3 and any(r.startswith(a[2:].split("=", 1)[0]) for r in RESERVED):
            out.append(a)
    return out


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    bad = reserved(args)
    if bad:
        sys.exit(f"{', '.join(bad)}: set by this wrapper (work/radical, U0's player, dn2cpp)")
    game = player()
    pack = write_pack(game)
    if "--pack-only" in args:
        print(pack / "game-pack.json")
        return
    if not any(a == "--arch" or a.startswith("--arch=") for a in args):
        args = ["--arch", "x64"] + args
    is_armv7 = any(a == "--arch=armv7" for a in args) or any(
        args[i] == "--arch" and i + 1 < len(args) and args[i + 1] == "armv7" for i in range(len(args))
    )
    if is_armv7 and not any(a == "--vita-heap-mb" or a.startswith("--vita-heap-mb=") for a in args):
        args = args + ["--vita-heap-mb", "128"]
    needs = ("pipeline", "port_helpers", "vita_target") if is_armv7 else ("pipeline", "port_helpers")
    radical_root = locate.radical(needs=needs, exe=False)
    env = dict(os.environ, MRB_RADICAL=str(HERE), MRB_CECIL=str(paths.cecil()))
    env.setdefault("RADICAL_BUILD_JOBS", "6")
    record = work() / "recovered" / "sources.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(locate.sources(), indent=2) + "\n", encoding="utf-8")
    cmd = [sys.executable, "-I", str(radical_root / "tools" / "recovered" / "build.py"), "--pack", str(pack),
           "--work", str(work()), "--game", str(game), "--backend", "dn2cpp", *args]
    flags = 0x00000040 if os.name == "nt" else 0  # IDLE_PRIORITY_CLASS: the PC is shared
    sys.exit(subprocess.run(cmd, env=env, creationflags=flags).returncode)


if __name__ == "__main__":
    main()
