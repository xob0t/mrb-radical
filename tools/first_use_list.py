"""Makes radical/vita/radical-first-use.txt, the list of what MRB loads on first use after each scene is up
(Radical's docs/run-harness.md#first-use-lists), from traces of MRB's deterministic PC routes (and optional PS Vita console traces).
Adapted from xob0t/rubinite-radical (MIT, (c) 2026 xob0t) tools/first_use_list.py.

    RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I tools/first_use_list.py
        [--radical <radical.exe>] [--schemas <typetrees>] [--game <player>]
        [--game-assembly <GameAssembly.dll>] [--work work/first-use]
        [--out radical/vita/radical-first-use.txt] [--reuse] [--device-traces <trace>...]

The stager (scripts/vita/stage_data.py) ships the list with the data as Data/radical-first-use.txt so Radical's
Vita host preloads/prefetches each scene's first-use objects, textures, and shader variants during that scene's
load instead of hitching on visible frames. To reproduce the shipped list, write the base with --out work/base.txt
and apply tools/supplement_first_use.py as described in docs/vita-perf.md section 12.
"""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import locate  # noqa: E402
import paths  # noqa: E402
from check import DEFAULT_ROUTE  # noqa: E402

FPS = 60
SURVIVAL_EXTRAS_ROUTE = (
    "Level 8-6@180;EndScore@120;Credits@120;"
    + ";".join(f"Survival {i}@180" for i in range(10))
)

ROUTES = [
    ("check", "diag", DEFAULT_ROUTE, 6000),
    ("story-warp", "play",
     "-mrb-story Tutorial -mrb-bot -mrb-god -mrb-skip -mrb-level-time 15 -mrb-until Menu -mrb-seed 1986",
     36000),
    ("survival-extras", "diag", SURVIVAL_EXTRAS_ROUTE, 2600),
    ("survival-6", "play", "-mrb-story 'Survival 6' -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986", 1400),
    ("level-5-3", "play", "-mrb-story 'Level 5-3' -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986", 1200),
    ("level-5-5", "play", "-mrb-story 'Level 5-5' -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986", 2200),
    ("level-6-1", "play", "-mrb-story 'Level 6-1' -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986", 1200),
    ("level-8-5", "play", "-mrb-story 'Level 8-5' -mrb-bot -mrb-god -mrb-skip -mrb-seed 1986", 1400),
]


def run_route(a, name, kind, spec, frames):
    work = (a.work / name).resolve()
    trace = work / "first-use-trace.tsv"
    if a.reuse and trace.is_file() and trace.stat().st_size:
        print(f"{name}: reusing {trace}", flush=True)
        return trace
    shutil.rmtree(work, ignore_errors=True)
    (work / "out").mkdir(parents=True)
    env = dict(
        os.environ,
        RADICAL_WINDOW="hidden",
        RADICAL_AUDIO="null",
        RADICAL_FIXED_DT=str(FPS),
        RADICAL_AUDIO_CLOCK="frames",
        RADICAL_FIRST_USE="none",
        RADICAL_FIRST_USE_TRACE=str(trace),
    )
    cmd = [
        str(a.radical),
        "--game", str(a.game),
        "--game-assembly", str(a.game_assembly),
        "--schemas", str(a.schemas),
        "--work", str(work / "run-work"),
        "--frames", str(frames),
        "--",
    ]
    if kind == "play":
        cmd += ["-mrb-play", "-mrb-play-out", str(work / "out")] + shlex.split(spec)
    else:
        cmd += ["-mrb-diag", "-mrb-route", spec, "-mrb-out", str(work / "out"),
                "-mrb-no-shots", "-mrb-mute", "-mrb-fps", str(FPS), "-mrb-res", "1280x720", "-mrb-seed", "1986"]
    print(f"{name}: {frames} frames ...", flush=True)
    flags = 0x00000040 | 0x08000000 if os.name == "nt" else 0
    with (work / "stdout.txt").open("wb") as so:
        rc = subprocess.run(cmd, cwd=work, env=env, stdout=so, stderr=subprocess.STDOUT, creationflags=flags).returncode
    if not trace.is_file() or trace.stat().st_size == 0:
        sys.exit(f"{name}: exit {rc}, no trace written ({work / 'run-work' / 'run' / 'radical.log'})")
    if rc != 0:
        sys.exit(f"{name}: exited {rc} ({work / 'stdout.txt'})")
    print(f"{name}: {trace.stat().st_size / 1024:.1f} KiB trace", flush=True)
    return trace


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--radical", type=Path, help="radical.exe (default: located from RADICAL_ROOT)")
    ap.add_argument("--schemas", type=Path, help="Radical typetrees folder (default: MRB_SCHEMAS or <radical>/work/typetrees)")
    ap.add_argument("--game", type=Path, help="Unity 6 player folder (default: MRB_PLAYER or work/build/player)")
    ap.add_argument("--game-assembly", type=Path,
                    help="PC GameAssembly.dll (default: <MRB_RADICAL_WORK or work/radical>/recovered-build/x64-dn2cpp/GameAssembly.dll)")
    ap.add_argument("--work", type=Path, help="trace scratch directory (default: <work>/first-use)")
    ap.add_argument("--out", type=Path, default=REPO / "radical" / "vita" / "radical-first-use.txt")
    ap.add_argument("--reuse", action="store_true", help="reuse traces already in --work")
    ap.add_argument("--device-traces", type=Path, nargs="*", default=[],
                    help="optional PS Vita first-use traces to merge with the PC routes'")
    a = ap.parse_args(argv)

    radical_root = locate.radical(needs=("pipeline",), exe=a.radical is None)
    a.radical = (a.radical or (radical_root / "build" / "radical.exe")).resolve(strict=True)
    a.schemas = (a.schemas or Path(os.environ.get("MRB_SCHEMAS") or (radical_root / "work" / "typetrees"))).resolve(strict=True)
    a.game = (a.game or (Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player")).resolve(strict=True)
    build_work = Path(os.environ["MRB_RADICAL_WORK"]) if os.environ.get("MRB_RADICAL_WORK") else paths.work() / "radical"
    a.game_assembly = (a.game_assembly or (build_work / "recovered-build" / "x64-dn2cpp" / "GameAssembly.dll")).resolve(strict=True)
    a.work = (a.work or (paths.work() / "first-use")).resolve()

    traces = [run_route(a, name, kind, spec, frames) for name, kind, spec, frames in ROUTES]
    for t in a.device_traces:
        if not t.is_file():
            sys.exit(f"{t}: no such trace")
        traces.append(t.resolve())

    a.out.parent.mkdir(parents=True, exist_ok=True)
    tool = radical_root / "tools" / "first_use.py"
    subprocess.run([sys.executable, "-I", str(tool), "make", *map(str, traces), "-o", str(a.out.resolve())], check=True)
    print(f"wrote {a.out} ({a.out.stat().st_size / 1024:.1f} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
