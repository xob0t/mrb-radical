"""Builds MRB's code for Radical: the Unity 6 player that U0 built (work/build/player) through Radical's direct-Mono
pipeline (tools/recovered/build.py) and dn2cpp, into a GameAssembly.dll that radical.exe runs.

    python -I radical/build.py [options or stages forwarded to Radical's tools/recovered/build.py]
    python -I radical/build.py --pack-only                  # write the game pack only
    python -I radical/build.py --export-livearea [DIR]      # generate verified PS Vita LiveArea art
    python -I radical/build.py --arch armv7 --no-livearea   # skip auto-generating/injecting LiveArea art
    python -I radical/build.py --export-trophies [DIR]      # export trophies.json + trophy_icons.zip
    python -I radical/build.py --arch armv7 --no-trophies   # skip auto-generating/injecting TROPHY.TRP

The game pack is radical/pack.json plus the build identity of the player it runs on. The player is this repo's own
build, and every U0 rebuild changes its assemblies' bytes, so the pack's game.builds isn't kept in git: this script
hashes the player's Managed/*.dll and writes the full pack to work/radical/pack/game-pack.json (paths in it point
back here through ${MRB_RADICAL}). MRB_RADICAL_WORK replaces work/radical, so two builds (main's and a branch's) don't
overwrite each other; the GameAssembly is then <MRB_RADICAL_WORK>/recovered-build/x64-dn2cpp/GameAssembly.dll. Radical's build identity check then holds the build to exactly those files.

For `--arch armv7` builds that run the `vpk` stage (either default all stages or an explicit `vpk` stage), this
wrapper automatically generates verified LiveArea art via `tools/mrb_livearea.py` and forwards
`--vita-livearea <dir>` unless `--no-livearea` or an explicit `--vita-livearea` is passed, and builds
`TROPHY.TRP` via `tools/mrb_trophies.py` and forwards `--vita-trophy MRBR00001_00=<trp>` unless
`--no-trophies` or an explicit `--vita-trophy` is passed.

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
NP_COMM_ID = "MRBR00001_00"
KNOWN_STAGES = frozenset(("tools", "recover", "repair", "link", "il2cpp", "package", "vpk"))
# Boolean flags accepted by Radical's tools/recovered/build.py (every other --flag without '=' takes 1 value).
FORWARDED_BOOL_FLAGS = frozenset((
    "-h",
    "--help",
    "--api-version",
    "--dn2cpp-trim-reflection",
    "--dn2cpp-no-root-all",
    "--dn2cpp-keep-ui-toolkit",
    "--vita-test-controls",
    "--vita-no-lto",
    "--vita-physics3d",
    "--vita-navmesh",
    "--precompile-shaders",
    "--first-launch-shaders",
))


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


def trophies_dir() -> Path:
    """Where auto-generated trophies live: <MRB_RADICAL_WORK>/trophies when isolated, else <repo>/work/trophies."""
    if os.environ.get("MRB_RADICAL_WORK"):
        return work() / "trophies"
    return REPO / "work" / "trophies"


def livearea_dir() -> Path:
    """Where auto-generated LiveArea art lives: <MRB_RADICAL_WORK>/livearea when isolated, else <repo>/work/livearea."""
    if os.environ.get("MRB_RADICAL_WORK"):
        return work() / "livearea"
    return REPO / "work" / "livearea"


def livearea_store_dir() -> Path:
    """Where pinned Steam store images are cached: <MRB_RADICAL_WORK>/livearea-store when isolated, else <repo>/work/livearea-store."""
    if os.environ.get("MRB_RADICAL_WORK"):
        return work() / "livearea-store"
    return REPO / "work" / "livearea-store"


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


def parse_wrapper_args(args):
    """Strips wrapper-only flags (`--pack-only`, `--no-trophies`, `--export-trophies [DIR]`) from `args`."""
    forwarded = []
    pack_only = False
    no_trophies = False
    export_trophies = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            forwarded.extend(args[i:])
            break
        if a == "--pack-only":
            pack_only = True
            i += 1
        elif a == "--no-trophies":
            no_trophies = True
            i += 1
        elif a == "--export-trophies":
            if i + 1 < len(args) and not args[i + 1].startswith("-") and args[i + 1] not in KNOWN_STAGES:
                export_trophies = args[i + 1]
                i += 2
            else:
                export_trophies = ""
                i += 1
        elif a.startswith("--export-trophies="):
            export_trophies = a.split("=", 1)[1]
            i += 1
        else:
            forwarded.append(a)
            i += 1
    return forwarded, pack_only, no_trophies, export_trophies


def parse_livearea_args(args):
    """Strips LiveArea wrapper flags (`--no-livearea`, `--export-livearea [DIR]`) from `args`."""
    forwarded = []
    no_livearea = False
    export_livearea = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            forwarded.extend(args[i:])
            break
        if a == "--no-livearea":
            no_livearea = True
            i += 1
        elif a == "--export-livearea":
            if i + 1 < len(args) and not args[i + 1].startswith("-") and args[i + 1] not in KNOWN_STAGES:
                export_livearea = args[i + 1]
                i += 2
            else:
                export_livearea = ""
                i += 1
        elif a.startswith("--export-livearea="):
            export_livearea = a.split("=", 1)[1]
            i += 1
        else:
            forwarded.append(a)
            i += 1
    return forwarded, no_livearea, export_livearea


def has_vita_trophy(args) -> bool:
    for a in args:
        if a == "--":
            break
        if a == "--vita-trophy" or a.startswith("--vita-trophy="):
            return True
    return False


def has_vita_livearea(args) -> bool:
    for a in args:
        if a == "--":
            break
        if a == "--vita-livearea" or a.startswith("--vita-livearea="):
            return True
    return False


def prepend_generated_opts(args: list[str], extra: list[str]) -> list[str]:
    """Prepends generated CLI options so argparse parses them before any positional stages or `--`."""
    return extra + args


def is_armv7_args(args) -> bool:
    head = args[: args.index("--")] if "--" in args else args
    return any(a == "--arch=armv7" for a in head) or any(
        head[i] == "--arch" and i + 1 < len(head) and head[i + 1] == "armv7" for i in range(len(head))
    )


def extract_stages(args) -> list[str]:
    """Returns positional stage arguments from forwarded `tools/recovered/build.py` args."""
    stages = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            stages.extend(args[i + 1:])
            break
        if a.startswith("-"):
            if "=" in a or a in FORWARDED_BOOL_FLAGS:
                i += 1
            else:
                i += 2
            continue
        stages.append(a)
        i += 1
    return stages


_INFO_FLAGS = frozenset({"-h", "--help", "--api-version"})


def with_local_shaders(args):
    """Default local Vita packages to offline compilation. A vpk-only build reuses the package."""
    if not is_armv7_args(args):
        return args
    stages = extract_stages(args)
    head = args[:args.index("--")] if "--" in args else args
    explicit = any(a.split("=", 1)[0] in ("--first-launch-shaders", "--precompile-shaders", "--vita-shader-cache")
                   for a in head)
    if stages and "package" not in stages:
        if explicit:
            sys.exit("Shader options require the package stage. Use package vpk to change shaders.")
        return args
    if explicit:
        return args
    return prepend_generated_opts(args, ["--precompile-shaders"])


def want_trophies(forwarded_args, *, is_armv7: bool, no_trophies: bool) -> bool:
    """True when this build should auto-generate TROPHY.TRP and forward `--vita-trophy`."""
    if not is_armv7 or no_trophies or has_vita_trophy(forwarded_args):
        return False
    head = forwarded_args[: forwarded_args.index("--")] if "--" in forwarded_args else forwarded_args
    if any(a in _INFO_FLAGS for a in head):
        return False
    stages = extract_stages(forwarded_args)
    return (not stages) or ("vpk" in stages)


def want_livearea(forwarded_args, *, is_armv7: bool, no_livearea: bool) -> bool:
    """True when this build should auto-generate LiveArea art and forward `--vita-livearea`."""
    if not is_armv7 or no_livearea or has_vita_livearea(forwarded_args):
        return False
    head = forwarded_args[: forwarded_args.index("--")] if "--" in forwarded_args else forwarded_args
    if any(a in _INFO_FLAGS for a in head):
        return False
    stages = extract_stages(forwarded_args)
    return (not stages) or ("vpk" in stages)


def build_livearea_pack(out_dir: Path, env: dict, *, store_dir: Path | None = None) -> Path:
    """Generates verified LiveArea art in `<out_dir>` via `tools/mrb_livearea.py`."""
    cmd = [
        sys.executable,
        "-I",
        str(REPO / "tools" / "mrb_livearea.py"),
        "--out",
        str(out_dir),
        "--store-dir",
        str(store_dir if store_dir is not None else livearea_store_dir()),
    ]
    rc = subprocess.run(cmd, env=env).returncode
    if rc != 0:
        sys.exit(rc)
    for required in ("icon0.png", "bg0.png", "startup.png", "pic0.png", "template.xml"):
        if not (out_dir / required).is_file():
            sys.exit(f"livearea build did not produce {out_dir / required}")
    return out_dir


def build_trophy_pack(out_dir: Path, env: dict) -> Path:
    """Generates `<out_dir>/TROPHY.TRP` via `tools/mrb_trophies.py build`."""
    cmd = [sys.executable, "-I", str(REPO / "tools" / "mrb_trophies.py"), "build", "--out", str(out_dir)]
    rc = subprocess.run(cmd, env=env).returncode
    if rc != 0:
        sys.exit(rc)
    trp_path = out_dir / "TROPHY.TRP"
    if not trp_path.is_file():
        sys.exit(f"trophies build did not produce {trp_path}")
    return trp_path


def export_trophy_meta(out_dir: Path, env: dict, *, cache_dir: Path | None = None) -> None:
    """Exports `<out_dir>/trophies.json` and `<out_dir>/trophy_icons.zip` via `tools/mrb_trophies.py meta`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-I",
        str(REPO / "tools" / "mrb_trophies.py"),
        "meta",
        "--out",
        str(out_dir / "trophies.json"),
        "--icons-zip",
        str(out_dir / "trophy_icons.zip"),
        "--cache-dir",
        str(cache_dir if cache_dir is not None else (trophies_dir() / "cache")),
    ]
    rc = subprocess.run(cmd, env=env).returncode
    if rc != 0:
        sys.exit(rc)


def main(argv=None):
    raw_args = list(sys.argv[1:] if argv is None else argv)
    args, pack_only, no_trophies, export_trophies = parse_wrapper_args(raw_args)
    args, no_livearea, export_livearea = parse_livearea_args(args)
    bad = reserved(args)
    if bad:
        sys.exit(f"{', '.join(bad)}: set by this wrapper (work/radical, U0's player, dn2cpp)")
    if no_trophies and has_vita_trophy(args):
        sys.exit("--no-trophies conflicts with --vita-trophy")
    if no_livearea and has_vita_livearea(args):
        sys.exit("--no-livearea conflicts with --vita-livearea")

    if export_livearea is not None:
        target_dir = Path(export_livearea).resolve() if export_livearea else livearea_dir()
        build_livearea_pack(target_dir, dict(os.environ))
        if not args and not pack_only and export_trophies is None:
            return

    if export_trophies is not None:
        target_dir = Path(export_trophies).resolve() if export_trophies else trophies_dir()
        export_trophy_meta(target_dir, dict(os.environ))
        if not args and not pack_only:
            return

    game = player()
    pack = write_pack(game)
    if pack_only:
        print(pack / "game-pack.json")
        return
    head = args[: args.index("--")] if "--" in args else args
    if not any(a == "--arch" or a.startswith("--arch=") for a in head):
        args = ["--arch", "x64"] + args
    args = with_local_shaders(args)
    is_armv7 = is_armv7_args(args)
    auto_livearea = want_livearea(args, is_armv7=is_armv7, no_livearea=no_livearea)
    auto_trophies = want_trophies(args, is_armv7=is_armv7, no_trophies=no_trophies)
    needs = ["pipeline", "port_helpers"]
    if is_armv7:
        needs.append("vita_target")
    if auto_livearea or auto_trophies or has_vita_livearea(args) or has_vita_trophy(args):
        needs.append("web_builder")
    radical_root = locate.radical(needs=tuple(needs), exe=False)
    env = dict(os.environ, MRB_RADICAL=str(HERE), MRB_CECIL=str(paths.cecil()), RADICAL_ROOT=str(radical_root))
    env.setdefault("RADICAL_BUILD_JOBS", "6")
    if auto_livearea:
        la_dir = build_livearea_pack(livearea_dir(), env)
        args = prepend_generated_opts(args, ["--vita-livearea", str(la_dir)])
    if auto_trophies:
        trp_path = build_trophy_pack(trophies_dir(), env)
        args = prepend_generated_opts(args, ["--vita-trophy", f"{NP_COMM_ID}={trp_path}"])
    record = work() / "recovered" / "sources.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(locate.sources(), indent=2) + "\n", encoding="utf-8")
    cmd = [sys.executable, "-I", str(radical_root / "tools" / "recovered" / "build.py"), "--pack", str(pack),
           "--work", str(work()), "--game", str(game), "--backend", "dn2cpp", *args]
    flags = 0x00000040 if os.name == "nt" else 0  # IDLE_PRIORITY_CLASS: the PC is shared
    sys.exit(subprocess.run(cmd, env=env, creationflags=flags).returncode)


if __name__ == "__main__":
    main()
