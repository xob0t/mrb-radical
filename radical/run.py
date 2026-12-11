"""Runs MRB in Radical through a route of scenes, as tools/upgrade/check.py runs the Unity 6 player, and compares.

    python -I radical/run.py [--scenes "Menu@60,600;Level 1-1@120,600"] [--compare <unity6 check run>] [--frames N]
                             [--wav] [--save <Savegame.nekro>]

radical.exe runs the Unity 6 player's data (work/build/player) with the GameAssembly.dll that radical/build.py built,
hidden and silent (RADICAL_WINDOW=hidden, RADICAL_AUDIO=null), at idle priority, with game time at 1/60 s a frame
(RADICAL_FIXED_DT=60). MrbDiag (tools/diag/MrbDiag.cs), compiled into the build, drives the route: radical.exe passes
everything after `--` to the game unread, and the game reads it back through Environment.GetCommandLineArgs. MrbDiag
takes its own shots through ScreenCapture.CaptureScreenshot, named as in a check run, so tools/upgrade/sheet.py pairs
them with the Unity 6 player's.

Radical runs the game in <run>/work/run as its working directory, with PlayerPrefs and the game's user folders in
<run>/work/sandbox: the game's save (Savegame.nekro, written to the working directory) and the real game's PlayerPrefs
are never touched.

--wav writes the mix to <run>/out.wav instead (RADICAL_AUDIO=wav: frame-driven, so the same route mixes the same
samples every time) and leaves MrbDiag's mute off, so the game's own volumes are heard. Analyse the file; never play it
on this PC. --save starts the run from a copy of a save in this port's format (radical/compat/MrbSaves.cs), for
example one with other volume options.

Per scene, summary.json has MrbDiag's own counts (exceptions the game logs) and the exceptions Radical logged: those
the engine caught around a script call (`exception in`) and Debug.LogException lines, which MrbDiag doesn't see
(Radical doesn't send them to Application.logMessageReceived yet), and the frame time p50/p99 from frames.tsv.
"""

import argparse
import datetime as dt
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import locate  # noqa: E402
import paths  # noqa: E402
from check import DEFAULT_ROUTE  # noqa: E402

FPS = 60
# Unity's persistentDataPath is <LocalLow>/<company>/<product>; Radical's is the same under <work>/sandbox.
SAVE_COMPANY = "Le Cartel Studio"
SAVE_PRODUCT = "Mother Russia Bleeds"


def route_frames(route):
    """Frames the route needs: each scene's last shot and MrbDiag's few frames around a load, plus margin."""
    total = 0
    for part in route.split(";"):
        shots = [int(x) for x in part.split("@", 1)[1].split(",")] if "@" in part else [0]
        total += max(shots) + 8
    return total + 120


def scene_spans(lines):
    """[(scene, first line, last line)] from MrbDiag's load/loaded markers (MrbPlay's scene markers in a play run);
    the boot scene starts at line 0."""
    spans, cur, start = [], None, 0
    for i, line in enumerate(lines):
        m = re.search(r"MRB_DIAG (?:start .*route=([^@;]+)@|load (.+?) frame=)|MRB_PLAY scene (.+?) frame=", line)
        if not m:
            continue
        name = m.group(1) or m.group(2) or m.group(3)
        if cur is not None:
            spans.append((cur, start, i))
        cur, start = name.strip(), i
    if cur is not None:
        spans.append((cur, start, len(lines)))
    return spans


def frame_spans(lines):
    """{scene: (first frame, last frame)} from MrbDiag's load markers (MrbPlay's in a play run: the first span of each
    scene)."""
    loads = []
    for line in lines:
        m = re.search(r"MRB_PLAY scene (.+?) frame=(\d+)", line)
        if m:
            loads.append((m.group(1).strip(), int(m.group(2))))
            continue
        m = re.search(r"MRB_DIAG loaded (.+) frame=(\d+)", line)
        if m:
            loads.append((m.group(1).strip(), int(m.group(2))))
            continue
        m = re.search(r"MRB_DIAG start .*route=([^@;]+)@", line)
        if m:
            loads.append((m.group(1).strip(), 0))
    out = {}
    for i, (name, f) in enumerate(loads):
        out.setdefault(name, (f, loads[i + 1][1] if i + 1 < len(loads) else 1 << 30))
    return out


def frame_times(frames_tsv, spans):
    rows = frames_tsv.read_text(encoding="utf-8").splitlines()
    head = rows[0].split("\t")
    fi, wi = head.index("frame"), head.index("work_ms")
    work = {}
    for r in rows[1:]:
        c = r.split("\t")
        work[int(c[fi])] = float(c[wi])
    out = {}
    for name, (a, b) in spans.items():
        # Skip the load frame and the few after it: start-up, not the scene's steady cost.
        v = sorted(w for f, w in work.items() if a + 10 <= f < b)
        if v:
            out[name] = {"p50_ms": round(statistics.median(v), 2), "p99_ms": round(v[min(len(v) - 1, int(len(v) * 0.99))], 2)}
    return out


def summarize(out, log_path):
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    diag = {}
    if (out / "shots" / "diag.json").is_file():
        for s in json.loads((out / "shots" / "diag.json").read_text(encoding="utf-8"))["steps"]:
            diag[s["scene"]] = s
    times = frame_times(out / "work" / "run" / "frames.tsv", frame_spans(lines))
    scenes = []
    for name, a, b in scene_spans(lines):
        span = lines[a:b]
        caught = [l for l in span if l.startswith("E managed  exception in")]
        logged = [l for l in span if l.startswith("E Debug    LogException")]
        kinds = {}
        for l in caught + logged:
            k = re.sub(r"\[frame \d+ ", "[", l.split("]: ", 1)[0].split(" in ", 1)[-1].split("LogException ")[-1])
            e = l.split("]: ", 1)[-1].split(":", 1)[0]
            kinds[f"{k} {e}"] = kinds.get(f"{k} {e}", 0) + 1
        d = diag.get(name, {})
        scenes.append({
            "scene": name,
            "mrbdiag_exceptions": d.get("exceptions"),
            "mrbdiag_errors": d.get("errors"),
            "engine_caught_exceptions": len(caught),
            "logged_exceptions": len(logged),
            "top": sorted(kinds.items(), key=lambda kv: -kv[1])[:8],
            **times.get(name, {}),
        })
    return scenes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenes", default=DEFAULT_ROUTE)
    ap.add_argument("--frames", type=int)
    ap.add_argument("--compare", type=Path, help="a check run of the Unity 6 player (work/check/unity6-*) to put "
                    "side by side with this run's shots")
    ap.add_argument("--name", default="")
    ap.add_argument("--game-assembly", type=Path, help="the GameAssembly.dll to run (default: radical/build.py's, "
                    "under MRB_RADICAL_WORK or work/radical)")
    ap.add_argument("--out", type=Path, help="the run folder (default: work/radical/runs/radical-<stamp>[-<name>]); "
                    "must not exist yet")
    ap.add_argument("--wav", action="store_true", help="mix to <run>/out.wav (frame-driven) and don't mute the game")
    ap.add_argument("--save", type=Path, help="a Savegame.nekro (this port's format) to start the run from")
    ap.add_argument("--play", metavar="ARGS", help="play instead of the scene route: MrbPlay's flags "
                    "(radical/compat/MrbPlay.cs), for example \"-mrb-story 'Level 1-1' -mrb-bot -mrb-god\"; needs --frames")
    ap.add_argument("--input", type=Path, help="a Radical input script (RADICAL_INPUT_SCRIPT) to drive the keyboard and pads")
    ap.add_argument("--shots-at", metavar="FRAMES", help="Radical's own screenshots at these frames (RADICAL_RENDER_SHOT)")
    a = ap.parse_args()
    if a.play is not None and not a.frames:
        sys.exit("--play needs --frames: MrbPlay quits by itself (-mrb-until), --frames caps a run that doesn't get there")

    radical_root = locate.radical(needs=("pipeline",), exe=True)
    exe = radical_root / "build" / "radical.exe"
    game = Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"
    build_work = Path(os.environ["MRB_RADICAL_WORK"]) if os.environ.get("MRB_RADICAL_WORK") else paths.work() / "radical"
    ga = a.game_assembly or build_work / "recovered-build" / "x64-dn2cpp" / "GameAssembly.dll"
    if not ga.is_file():
        sys.exit(f"no {ga}: run python -I radical/build.py first")
    schemas = Path(os.environ.get("MRB_SCHEMAS") or (radical_root / "work" / "typetrees"))
    if not (schemas / "6000.3.23f1.bin").is_file():
        sys.exit(f"no {schemas / '6000.3.23f1.bin'}: generate Radical's schemas (Radical's AGENTS.md) or set MRB_SCHEMAS")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = a.out or paths.work() / "radical" / "runs" / (f"radical-{stamp}" + (f"-{a.name}" if a.name else ""))
    if a.out and out.exists():
        sys.exit(f"{out} exists: give a new run folder (Radical keeps saves in it between runs)")
    (out / "shots").mkdir(parents=True)
    if a.save:
        # The game keeps its save in persistentDataPath (radical/compat/MrbSaves.cs): Radical's sandbox.
        save_dir = out / "work" / "sandbox" / SAVE_COMPANY / SAVE_PRODUCT
        save_dir.mkdir(parents=True)
        (save_dir / "Savegame.nekro").write_bytes(a.save.read_bytes())
    frames = a.frames or route_frames(a.scenes)
    audio = f"wav:{(out / 'out.wav').resolve()}" if a.wav else "null"
    # The mixer on game frames: Radical's default in a deterministic run since radical#497; set here for older ones (a
    # wall-clock mixer changes when the game adds AudioSources, so instance ids shift and the run doesn't replay).
    env = dict(os.environ, RADICAL_WINDOW="hidden", RADICAL_AUDIO=audio, RADICAL_FIXED_DT=str(FPS),
               RADICAL_AUDIO_CLOCK="frames")
    if a.input:
        env["RADICAL_INPUT_SCRIPT"] = str(a.input.resolve())
    if a.shots_at:
        env["RADICAL_RENDER_SHOT"] = a.shots_at
        env["RADICAL_RENDER_PROBE_DIR"] = str((out / "frames").resolve())
    cmd = [str(exe), "--game", str(game), "--game-assembly", str(ga), "--work", str(out / "work"), "--schemas",
           str(schemas), "--frames", str(frames), "--"]
    if a.play is not None:
        cmd += ["-mrb-play", "-mrb-play-out", str((out / "play").resolve())] + shlex.split(a.play)
    else:
        cmd += ["-mrb-diag", "-mrb-route", a.scenes, "-mrb-out", str(out / "shots")] + ([] if a.wav else ["-mrb-mute"]) + [
                "-mrb-fps", str(FPS), "-mrb-res", "1280x720", "-mrb-dump", "-mrb-seed", "1986"]
    print(f"run: {out} ({frames} frames)")
    flags = 0x00000040 | 0x08000000 if os.name == "nt" else 0  # IDLE_PRIORITY_CLASS, CREATE_NO_WINDOW
    with (out / "radical-stdout.txt").open("wb") as so:
        rc = subprocess.run(cmd, env=env, stdout=so, stderr=subprocess.STDOUT, creationflags=flags).returncode
    scenes = summarize(out, out / "work" / "run" / "radical.log")
    summary = {"exit": rc, "frames": frames, "route": a.scenes if a.play is None else None, "play": a.play,
               "sources": locate.sources(), "scenes": scenes}
    if (out / "play" / "play.json").is_file():
        summary["levels"] = json.loads((out / "play" / "play.json").read_text(encoding="utf-8"))["levels"]
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    for lv in summary.get("levels", []):
        print(f"  level {lv['scene']:<14} {lv['end']:<8} {lv['time_s']:>6} s  restarts {lv['restarts']}  "
              f"exceptions {lv['exceptions']}  errors {lv['errors']}")
    for s in scenes:
        print(f"  {s['scene']:<12} engine-caught {s['engine_caught_exceptions']:>4}  logged {s['logged_exceptions']:>4}  "
              f"mrbdiag {s['mrbdiag_exceptions']}  p50 {s.get('p50_ms', '-')} ms  p99 {s.get('p99_ms', '-')} ms")
    if a.compare:
        subprocess.run([sys.executable, "-I", str(REPO / "tools" / "upgrade" / "sheet.py"), str(a.compare),
                        str(out / "shots"), "--out", str(out / "sheet.png")], check=False)
    print(f"exit {rc}; {out / 'summary.json'}")
    sys.exit(rc)


if __name__ == "__main__":
    main()
