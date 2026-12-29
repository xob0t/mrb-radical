"""Full-game real PS Vita hardware benchmark runner and analyzer for Mother Russia Bleeds.

Runs all 45 playable scenes (Menu, Prologue, Chapters 1-8 end-to-end, and Survival 0-9)
on one or more PS Vita consoles in parallel, each strictly serialized through Radical's
per-console lock (`tools/vita-console/lock.py` + `device.wrapper_env(host)`), using
screen-off mode and sandboxed saves.

Computes not only whole-level p50/p90/p99 FPS, but also sliding 5-second wall-time
worst-window FPS (with exact frame range, estimated CPU, GPU wait, draws, fixed_steps,
and CPU/GPU-bound classification) so localized sub-60 rooms never hide behind a 60 fps
median.

Usage:
    python -I scripts/vita/bench_full.py --hosts <host1>,<host2> --vpk <path> \\
        [--out work/vita-full-bench] [--only "Level 3-1,Level 3-2"] [--resume]
    python -I scripts/vita/bench_full.py --out work/vita-full-bench --analyze-only
"""

import argparse
import csv
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import locate  # noqa: E402

RADICAL = Path(locate.radical(exe=False))
VITA_CONSOLE = RADICAL / "tools" / "vita-console"
sys.path.insert(0, str(VITA_CONSOLE))
import device  # noqa: E402


@dataclass(frozen=True)
class SceneSpec:
    name: str
    group: str
    mode: str          # "menu", "bot", "pilot", "survival"
    until: str = ""    # -mrb-until target scene (story levels)
    level_time: int = 0  # -mrb-level-time cap in game seconds (story levels)
    frames: int = 0    # fixed frame count (menu / survival)
    timeout_s: int = 480


# Ordered with Chapter 3 ("The Squat") first, then full game progression + Survival arenas.
SCENES = [
    # --- Chapter 3: The Squat (priority) ---
    SceneSpec("Level 3-1",     "Ch3 Squat",  "bot",      until="Level 3-2",   level_time=360, timeout_s=600),
    SceneSpec("Level 3-2",     "Ch3 Squat",  "pilot",    until="Level 3-3",   level_time=300, timeout_s=540),
    SceneSpec("Level 3-3",     "Ch3 Squat",  "bot",      until="Level 3-4",   level_time=360, timeout_s=600),
    SceneSpec("Level 3-4",     "Ch3 Squat",  "pilot",    until="Level 4-1",   level_time=420, timeout_s=660),
    SceneSpec("Survival 3",    "Survival",   "survival", frames=3600,                         timeout_s=300),

    # --- Menu & Prologue ---
    SceneSpec("Menu",          "Menu",       "menu",     frames=600,                          timeout_s=180),
    SceneSpec("Tutorial",      "Prologue",   "bot",      until="Level 0-1",   level_time=150, timeout_s=300),
    SceneSpec("Level 0-1",     "Prologue",   "bot",      until="Level 1-Intro", level_time=240, timeout_s=420),
    SceneSpec("Level 1-Intro", "Prologue",   "bot",      until="Level 1-1",   level_time=60,  timeout_s=180),

    # --- Chapter 1 ---
    SceneSpec("Level 1-1",     "Ch1",        "bot",      until="Level 1-2",   level_time=360, timeout_s=600),
    SceneSpec("Level 1-2",     "Ch1",        "bot",      until="Level 1-3",   level_time=360, timeout_s=600),
    SceneSpec("Level 1-3",     "Ch1 Boss",   "pilot",    until="Level 2-1",   level_time=300, timeout_s=540),

    # --- Chapter 2 ---
    SceneSpec("Level 2-1",     "Ch2",        "pilot",    until="Level 2-2",   level_time=300, timeout_s=540),
    SceneSpec("Level 2-2",     "Ch2",        "bot",      until="Level 2-3",   level_time=420, timeout_s=660),
    SceneSpec("Level 2-3",     "Ch2 Boss",   "pilot",    until="Level 3-1",   level_time=420, timeout_s=660),

    # --- Chapter 4 ---
    SceneSpec("Level 4-1",     "Ch4",        "bot",      until="Level 4-2",   level_time=300, timeout_s=540),
    SceneSpec("Level 4-2",     "Ch4",        "pilot",    until="Level 4-3",   level_time=300, timeout_s=540),
    SceneSpec("Level 4-3",     "Ch4",        "bot",      until="Level 4-4",   level_time=540, timeout_s=780),
    SceneSpec("Level 4-4",     "Ch4 Boss",   "pilot",    until="Level 5-1",   level_time=420, timeout_s=660),

    # --- Chapter 5 ---
    SceneSpec("Level 5-1",     "Ch5",        "bot",      until="Level 5-2",   level_time=240, timeout_s=420),
    SceneSpec("Level 5-2",     "Ch5",        "bot",      until="Level 5-3",   level_time=420, timeout_s=660),
    SceneSpec("Level 5-3",     "Ch5",        "bot",      until="Level 5-4",   level_time=120, timeout_s=240),
    SceneSpec("Level 5-4",     "Ch5",        "bot",      until="Level 5-5",   level_time=420, timeout_s=660),
    SceneSpec("Level 5-5",     "Ch5 Boss",   "pilot",    until="Level 6-1",   level_time=420, timeout_s=660),

    # --- Chapter 6 ---
    SceneSpec("Level 6-1",     "Ch6",        "bot",      until="Level 6-2",   level_time=540, timeout_s=780),
    SceneSpec("Level 6-2",     "Ch6",        "bot",      until="Level 6-3",   level_time=540, timeout_s=780),
    SceneSpec("Level 6-3",     "Ch6 Boss",   "pilot",    until="Level 7-1",   level_time=420, timeout_s=660),

    # --- Chapter 7 ---
    SceneSpec("Level 7-1",     "Ch7",        "bot",      until="Level 7-2",   level_time=360, timeout_s=600),
    SceneSpec("Level 7-2",     "Ch7",        "bot",      until="Level 7-3",   level_time=90,  timeout_s=240),
    SceneSpec("Level 7-3",     "Ch7 Boss",   "pilot",    until="Level 7-4",   level_time=540, timeout_s=780),
    SceneSpec("Level 7-4",     "Ch7",        "bot",      until="Level 8-1",   level_time=90,  timeout_s=240),

    # --- Chapter 8 ---
    SceneSpec("Level 8-1",     "Ch8",        "bot",      until="Level 8-2",   level_time=480, timeout_s=720),
    SceneSpec("Level 8-2",     "Ch8",        "bot",      until="Level 8-3",   level_time=600, timeout_s=840),
    SceneSpec("Level 8-3",     "Ch8",        "bot",      until="Level 8-4",   level_time=300, timeout_s=540),
    SceneSpec("Level 8-4",     "Ch8 Boss",   "pilot",    until="Level 8-5",   level_time=420, timeout_s=660),
    SceneSpec("Level 8-5",     "Ch8 Boss",   "pilot",    until="Menu",        level_time=540, timeout_s=780),
    SceneSpec("Level 8-6",     "Ch8",        "bot",      until="Menu",        level_time=120, timeout_s=240),

    # --- Remaining Survival Arenas ---
    SceneSpec("Survival 0",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 1",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 2",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 4",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 5",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 6",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 7",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 8",    "Survival",   "survival", frames=3600,                         timeout_s=300),
    SceneSpec("Survival 9",    "Survival",   "survival", frames=3600,                         timeout_s=300),
]

SCENE_BY_NAME = {s.name: s for s in SCENES}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def quantile(vals, q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(q * (len(s) - 1) + 0.5)))
    return float(s[idx])


def newest_run_dir(parent: Path):
    if not parent.is_dir():
        return None
    runs = sorted(
        [p for p in parent.iterdir() if p.is_dir() and (p / "radical.log").is_file()],
        key=lambda p: p.name,
    )
    return runs[-1] if runs else None


def build_run_args(spec: SceneSpec, vpk: Path, scene_out: Path, host: str,
                   deploy: str, fixed_dt: int, extra_env: list[str]) -> list[str]:
    cmd = [
        sys.executable, "-I", str(VITA_CONSOLE / "run.py"),
        "--host", host,
        "game",
        "--vpk", str(vpk),
        "--out", str(scene_out),
        "--seconds", str(spec.timeout_s),
        "--deploy", deploy,
        "--clear-saves",
        "--screen", "off",
    ]
    if spec.frames > 0:
        cmd += ["--frames", str(spec.frames)]
    if fixed_dt > 0:
        cmd += ["--env", f"RADICAL_FIXED_DT={fixed_dt}"]
    for e in extra_env:
        cmd += ["--env", e]

    if spec.mode == "menu":
        return cmd

    mrb_args = [
        "-mrb-play",
        "-mrb-play-out", "ux0:data/radical-game/MRBR00001/mrb-play",
        "-mrb-god",
        "-mrb-skip",
        "-mrb-seed", "1986",
        "-mrb-story", spec.name,
    ]
    if spec.mode in ("bot", "survival"):
        mrb_args.append("-mrb-bot")
    elif spec.mode == "pilot":
        mrb_args += ["-mrb-pilot", "-mrb-boss-log"]
    if spec.until:
        mrb_args += ["-mrb-until", spec.until]
    if spec.level_time > 0:
        mrb_args += ["-mrb-level-time", str(spec.level_time)]

    for a in mrb_args:
        cmd.append(f"--arg={a}")
    return cmd


def analyze_run(spec: SceneSpec, run_dir: Path) -> dict:
    log_path = run_dir / "radical.log"
    tsv_path = run_dir / "frames.tsv"
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""

    res_matches = re.findall(r"RESULT exit (-?\d+)", log)
    result_exit = int(res_matches[-1]) if res_matches else None

    # Locate target scene start and end frames from MRB_PLAY logs.
    start_frame = 0
    end_frame = None
    launch_frame = None
    m_launch = re.search(rf"MRB_PLAY launch {re.escape(spec.name)} .*?frame=(\d+)", log)
    if m_launch:
        launch_frame = int(m_launch.group(1))
    m_scene = re.search(rf"MRB_PLAY scene {re.escape(spec.name)} frame=(\d+)", log)
    if m_scene:
        start_frame = int(m_scene.group(1))

    mrb_end = None
    m_end = re.search(
        rf"MRB_PLAY end {re.escape(spec.name)} (\S+) t=([\d.]+) restarts=(\d+) "
        rf"max_x=([-\d.eE+infInfNaN]+) assists=(\d+) exceptions=(\d+) errors=(\d+) next=(.*)",
        log,
    )
    if m_end:
        mrb_end = {
            "kind": m_end.group(1),
            "game_time_s": float(m_end.group(2)),
            "restarts": int(m_end.group(3)),
            "max_x": m_end.group(4),
            "assists": int(m_end.group(5)),
            "exceptions": int(m_end.group(6)),
            "errors": int(m_end.group(7)),
            "next": m_end.group(8).strip(),
        }
        # Find the frame of the next scene entry (just after MRB_PLAY end).
        m_next = re.search(r"MRB_PLAY scene .+? frame=(\d+)", log[m_end.end():])
        if m_next:
            end_frame = int(m_next.group(1))

    # Parse health metrics from radical.log.
    shader_misses = None
    m_sh = re.search(r"(\d+) compiled at run time \((\d+) misses\)", log)
    if m_sh:
        shader_misses = int(m_sh.group(2))
    no_cg_warns = len(re.findall(r"drawn with no Cg program", log))

    peak_cdram = None
    peak_spill = None
    m_gxm = re.search(r"peak CDRAM ([\d.]+) MiB, peak LPDDR [\d.]+ MiB \(peak LPDDR tex spill ([\d.]+) MiB\)", log)
    if m_gxm:
        peak_cdram = float(m_gxm.group(1))
        peak_spill = float(m_gxm.group(2))

    # Read frames.tsv.
    rows = []
    if tsv_path.is_file():
        with tsv_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for r in reader:
                try:
                    rows.append({
                        "frame": int(r["frame"]),
                        "work_ms": float(r["work_ms"]),
                        "frame_ms": float(r["frame_ms"]),
                        "draws": int(float(r.get("device_draws", 0))),
                        "fixed_steps": int(float(r.get("fixed_steps", 0))),
                        "gpu_wait_ms": float(r.get("gpu_wait_ms", 0.0)),
                        "disp_missed": int(float(r.get("disp_missed", 0))),
                        "au_out_gaps": int(float(r.get("au_out_gaps", 0))),
                        "au_out_gap_ms": float(r.get("au_out_gap_ms", 0.0)),
                        "free_ram_mib": float(r.get("kernel_user_free_mib", 0.0)),
                        "cdram_mib": float(r.get("cdram_used_mib", 0.0)),
                    })
                except (KeyError, ValueError):
                    continue

    total_frames = len(rows)
    if end_frame is None and rows:
        end_frame = rows[-1]["frame"]

    # Scene load time: sum of frame_ms from launch_frame..start_frame (or max spike near start_frame).
    load_s = None
    if launch_frame is not None and start_frame > launch_frame:
        load_ms = sum(r["frame_ms"] for r in rows if launch_frame <= r["frame"] <= start_frame + 1)
        load_s = round(load_ms / 1000.0, 2)

    # Steady gameplay slice: skip load + initial 2 s fade-in (120 frames) and final 10 transition frames.
    # For very short cutscenes, keep a smaller warmup margin so we still measure the scene.
    if spec.mode == "menu":
        lo = 60
        hi = max(lo, (end_frame or 600) - 5)
    else:
        span = (end_frame or 0) - start_frame
        warmup = 120 if span > 240 else max(15, span // 5)
        lo = start_frame + warmup
        hi = max(lo, (end_frame or lo) - 10)

    win = [r for r in rows if lo <= r["frame"] <= hi]
    if not win:
        win = [r for r in rows if r["frame"] >= start_frame]

    fms = [r["frame_ms"] for r in win]
    wms = [r["work_ms"] for r in win]
    gws = [r["gpu_wait_ms"] for r in win]
    cpus = [max(0.0, r["work_ms"] - r["gpu_wait_ms"]) for r in win]
    draws = [r["draws"] for r in win]
    fsteps = [r["fixed_steps"] for r in win]

    p50_ms = quantile(fms, 0.50)
    p90_ms = quantile(fms, 0.90)
    p95_ms = quantile(fms, 0.95)
    p99_ms = quantile(fms, 0.99)
    mean_ms = (sum(fms) / len(fms)) if fms else 0.0
    max_ms = max(fms) if fms else 0.0
    fps_p50 = (1000.0 / p50_ms) if p50_ms > 0 else 0.0
    fps_mean = (1000.0 / mean_ms) if mean_ms > 0 else 0.0
    fps_p90 = (1000.0 / p90_ms) if p90_ms > 0 else 0.0
    fps_1pct = (1000.0 / p99_ms) if p99_ms > 0 else 0.0
    cpu_p50 = quantile(cpus, 0.50)
    cpu_p90 = quantile(cpus, 0.90)
    gw_p50 = quantile(gws, 0.50)
    gw_p90 = quantile(gws, 0.90)
    draws_p50 = int(round(quantile(draws, 0.50))) if draws else 0
    draws_p90 = int(round(quantile(draws, 0.90))) if draws else 0
    fsteps_mean = (sum(fsteps) / len(fsteps)) if fsteps else 0.0
    fsteps_max = max(fsteps) if fsteps else 0

    over_18 = sum(1 for x in fms if x > 18.0)
    over_33 = sum(1 for x in fms if x > 33.4)
    over_50 = sum(1 for x in fms if x > 50.0)
    missed_total = sum(r["disp_missed"] for r in win)
    audio_gaps = sum(r["au_out_gaps"] for r in win)
    audio_gap_ms = sum(r["au_out_gap_ms"] for r in win)
    min_free_ram = min((r["free_ram_mib"] for r in rows if r["free_ram_mib"] > 0), default=None)

    # Sliding 5-second wall-time window (two-pointer over win) to catch localized drops.
    worst_5s = None
    if win:
        j = 0
        acc_ms = 0.0
        acc_cpu = 0.0
        acc_gw = 0.0
        acc_draws = 0
        acc_steps = 0
        for i in range(len(win)):
            while j < len(win) and acc_ms < 5000.0:
                acc_ms += win[j]["frame_ms"]
                acc_cpu += max(0.0, win[j]["work_ms"] - win[j]["gpu_wait_ms"])
                acc_gw += win[j]["gpu_wait_ms"]
                acc_draws += win[j]["draws"]
                acc_steps += win[j]["fixed_steps"]
                j += 1
            n = j - i
            if acc_ms >= 5000.0 and n >= 10:
                # Ignore windows dominated by a single >500ms load/restart stall (reported via frame_ms_max).
                win_fms = [win[k]["frame_ms"] for k in range(i, j)]
                win_max = max(win_fms)
                if win_max < 500.0:
                    w_fps = (n * 1000.0) / acc_ms
                    if worst_5s is None or w_fps < worst_5s["fps"]:
                        w_cpu = acc_cpu / n
                        w_gw = acc_gw / n
                        w_dr = acc_draws / n
                        w_st = acc_steps / n
                        w_p50 = quantile(win_fms, 0.50)
                        w_slow = 100.0 * sum(1 for x in win_fms if x > 18.0) / n
                        sustained = (w_p50 > 18.0) or (w_slow >= 30.0)
                        if w_fps >= 58.0:
                            bound = "60fps"
                        elif not sustained:
                            bound = "Hitch"
                        elif w_cpu >= 16.0 and w_gw >= 4.0:
                            bound = "Dual"
                        elif w_cpu >= 16.0:
                            bound = "CPU"
                        elif w_gw >= 5.0:
                            bound = "GPU"
                        else:
                            bound = "Mixed"
                        worst_5s = {
                            "fps": round(w_fps, 2),
                            "frame_lo": win[i]["frame"],
                            "frame_hi": win[j - 1]["frame"],
                            "frames": n,
                            "wall_s": round(acc_ms / 1000.0, 2),
                            "frame_ms_p50": round(w_p50, 2),
                            "frame_ms_max": round(win_max, 2),
                            "pct_over_18ms": round(w_slow, 1),
                            "sustained": sustained,
                            "est_cpu_ms": round(w_cpu, 2),
                            "gpu_wait_ms": round(w_gw, 2),
                            "draws_mean": round(w_dr, 1),
                            "fixed_steps_mean": round(w_st, 2),
                            "bound": bound,
                        }
            acc_ms -= win[i]["frame_ms"]
            acc_cpu -= max(0.0, win[i]["work_ms"] - win[i]["gpu_wait_ms"])
            acc_gw -= win[i]["gpu_wait_ms"]
            acc_draws -= win[i]["draws"]
            acc_steps -= win[i]["fixed_steps"]

    # Fallback if scene was shorter than 5 s: use the whole steady window.
    if worst_5s is None and win:
        w_ms = sum(fms)
        w_fps = (len(win) * 1000.0 / w_ms) if w_ms > 0 else 0.0
        w_cpu = sum(cpus) / len(win)
        w_gw = sum(gws) / len(win)
        w_p50 = quantile(fms, 0.50)
        w_slow = 100.0 * sum(1 for x in fms if x > 18.0) / len(win)
        sustained = (w_p50 > 18.0) or (w_slow >= 30.0)
        worst_5s = {
            "fps": round(w_fps, 2),
            "frame_lo": win[0]["frame"],
            "frame_hi": win[-1]["frame"],
            "frames": len(win),
            "wall_s": round(w_ms / 1000.0, 2),
            "frame_ms_p50": round(w_p50, 2),
            "frame_ms_max": round(max(fms), 2),
            "pct_over_18ms": round(w_slow, 1),
            "sustained": sustained,
            "est_cpu_ms": round(w_cpu, 2),
            "gpu_wait_ms": round(w_gw, 2),
            "draws_mean": round(sum(draws) / len(win), 1),
            "fixed_steps_mean": round(fsteps_mean, 2),
            "bound": "60fps" if w_fps >= 58.0 else ("Hitch" if not sustained else ("CPU" if w_cpu >= 16.0 and w_gw < 4.0 else ("Dual" if w_cpu >= 16.0 else "GPU"))),
        }

    return {
        "scene": spec.name,
        "group": spec.group,
        "mode": spec.mode,
        "run_dir": str(run_dir),
        "result_exit": result_exit,
        "total_frames": total_frames,
        "window": [lo, hi],
        "window_frames": len(win),
        "window_wall_s": round(sum(fms) / 1000.0, 1) if fms else 0.0,
        "load_s": load_s,
        "fps_mean": round(fps_mean, 2),
        "fps_p50": round(fps_p50, 2),
        "fps_p90": round(fps_p90, 2),
        "fps_1pct": round(fps_1pct, 2),
        "frame_ms_p50": round(p50_ms, 2),
        "frame_ms_p90": round(p90_ms, 2),
        "frame_ms_p95": round(p95_ms, 2),
        "frame_ms_p99": round(p99_ms, 2),
        "frame_ms_max": round(max_ms, 2),
        "est_cpu_p50": round(cpu_p50, 2),
        "est_cpu_p90": round(cpu_p90, 2),
        "gpu_wait_p50": round(gw_p50, 2),
        "gpu_wait_p90": round(gw_p90, 2),
        "draws_p50": draws_p50,
        "draws_p90": draws_p90,
        "fixed_steps_mean": round(fsteps_mean, 2),
        "fixed_steps_max": fsteps_max,
        "pct_over_18ms": round(100.0 * over_18 / len(win), 1) if win else 0.0,
        "frames_over_33ms": over_33,
        "frames_over_50ms": over_50,
        "disp_missed": missed_total,
        "worst_5s": worst_5s,
        "shader_misses": shader_misses,
        "no_cg_warns": no_cg_warns,
        "peak_cdram_mib": peak_cdram,
        "peak_spill_mib": peak_spill,
        "min_free_ram_mib": round(min_free_ram, 1) if min_free_ram is not None else None,
        "audio_gaps": audio_gaps,
        "audio_gap_ms": round(audio_gap_ms, 2),
        "mrb_end": mrb_end,
    }


def write_report(out_root: Path):
    results_dir = out_root / "results"
    if not results_dir.is_dir():
        return
    records = []
    for p in sorted(results_dir.glob("*.json")):
        try:
            records.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue

    # Preserve canonical scene order for full table, plus worst-5s ranked table.
    order = {s.name: i for i, s in enumerate(SCENES)}
    records.sort(key=lambda r: order.get(r.get("scene", ""), 999))
    (out_root / "summary.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")

    ranked = sorted(
        records,
        key=lambda r: (
            (r.get("worst_5s") or {}).get("fps", 999.0),
            r.get("fps_mean", 999.0),
        ),
    )

    lines = [
        "# Mother Russia Bleeds — Full-Game PS Vita Hardware Benchmark",
        "",
        f"Scenes completed: **{len(records)} / {len(SCENES)}**",
        "",
        "## Sustained Sub-60 Scenes (Worst 5s `p50 > 18 ms` or `>=30%` Slow Frames, or Non-Zero Exit)",
        "",
        "| Scene | Group | Mode | Worst 5s FPS (frames) | Bound | Worst CPU / GPUw / Dr / Steps | Mean FPS | p50 / p90 / 1% low | %>18ms | End (t / max_x) | Health |",
        "|---|---|---|---:|---|---|---:|---|---:|---|---|",
    ]

    def fmt_row(r):
        w5 = r.get("worst_5s") or {}
        w5_str = f"**{w5.get('fps', 0):.1f}** (f{w5.get('frame_lo', 0)}–{w5.get('frame_hi', 0)})" if w5 else "—"
        w5_det = (
            f"{w5.get('est_cpu_ms', 0):.1f} / {w5.get('gpu_wait_ms', 0):.1f} / "
            f"{w5.get('draws_mean', 0):.0f} / {w5.get('fixed_steps_mean', 0):.2f}"
        ) if w5 else "—"
        end = r.get("mrb_end")
        if end:
            end_str = f"{end['kind']} ({end['game_time_s']:.0f}s, x={end['max_x']})"
        else:
            end_str = f"{r.get('window_wall_s', 0):.0f}s"
        health = []
        if r.get("result_exit") != 0:
            health.append(f"exit={r.get('result_exit')}")
        if r.get("shader_misses"):
            health.append(f"sh_miss={r['shader_misses']}")
        if r.get("peak_spill_mib"):
            health.append(f"spill={r['peak_spill_mib']}")
        if r.get("audio_gaps"):
            health.append(f"au_gap={r['audio_gaps']}")
        if end and end.get("exceptions"):
            health.append(f"exc={end['exceptions']}")
        h_str = ", ".join(health) if health else "OK"
        return (
            f"| {r['scene']} | {r['group']} | {r['mode']} | {w5_str} | {w5.get('bound', '—')} | "
            f"{w5_det} | {r.get('fps_mean', 0):.1f} | "
            f"{r.get('fps_p50', 0):.1f} / {r.get('fps_p90', 0):.1f} / {r.get('fps_1pct', 0):.1f} | "
            f"{r.get('pct_over_18ms', 0):.1f}% | {end_str} | {h_str} |"
        )

    sustained = [
        r for r in ranked
        if r.get("result_exit") != 0
        or (
            (r.get("worst_5s") or {}).get("fps", 60.0) < 58.0
            and ((r.get("worst_5s") or {}).get("sustained", False) or r.get("fps_mean", 60.0) < 56.0)
        )
    ]
    sustained_names = {r["scene"] for r in sustained}
    hitch_only = [
        r for r in ranked
        if r["scene"] not in sustained_names
        and (r.get("worst_5s") or {}).get("fps", 60.0) < 58.0
    ]

    if sustained:
        for r in sustained:
            lines.append(fmt_row(r))
    else:
        lines.append("| *(none — all completed scenes sustain >= 58 fps)* | | | | | | | | | | |")

    lines += [
        "",
        "## Isolated Hitch Dips (60 fps Median, Single-Frame Upload/GC Spike Inside Worst 5s Window)",
        "",
        "| Scene | Group | Mode | Worst 5s FPS (frames) | Bound | Worst CPU / GPUw / Dr / Steps | Mean FPS | p50 / p90 / 1% low | %>18ms | End (t / max_x) | Health |",
        "|---|---|---|---:|---|---|---:|---|---:|---|---|",
    ]
    if hitch_only:
        for r in hitch_only:
            lines.append(fmt_row(r))
    else:
        lines.append("| *(none)* | | | | | | | | | | |")

    lines += [
        "",
        "## All Completed Scenes (Canonical Order)",
        "",
        "| Scene | Group | Mode | Worst 5s FPS (frames) | Bound | Worst CPU / GPUw / Dr / Steps | Mean FPS | p50 / p90 / 1% low | %>18ms | End (t / max_x) | Health |",
        "|---|---|---|---:|---|---|---:|---|---:|---|---|",
    ]
    for r in records:
        lines.append(fmt_row(r))

    (out_root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_one_scene(spec: SceneSpec, host: str, env: dict, vpk: Path, out_root: Path,
                  deploy: str, fixed_dt: int, extra_env: list[str],
                  print_lock: threading.Lock) -> dict:
    s = slug(spec.name)
    scene_out = out_root / "runs" / s
    scene_out.mkdir(parents=True, exist_ok=True)
    cmd_inner = build_run_args(spec, vpk, scene_out, host, deploy, fixed_dt, extra_env)
    cmd = [
        sys.executable, "-I", str(VITA_CONSOLE / "lock.py"),
        "run", "vita-device", f"mrb-bench: {spec.name}", "--wait", "1800", "--",
    ] + cmd_inner
    t0 = time.time()
    with print_lock:
        print(f"[{time.strftime('%H:%M:%S')}] START {spec.name:14s} ({spec.mode:8s}) on {host} (deploy={deploy})", flush=True)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    wall = time.time() - t0
    (scene_out / "bench-stdout.log").write_text(proc.stdout or "", encoding="utf-8", errors="replace")
    (scene_out / "bench-stderr.log").write_text(proc.stderr or "", encoding="utf-8", errors="replace")

    run_dir = newest_run_dir(scene_out)
    if run_dir is not None:
        rec = analyze_run(spec, run_dir)
    else:
        rec = {
            "scene": spec.name,
            "group": spec.group,
            "mode": spec.mode,
            "run_dir": "",
            "result_exit": None,
            "error": f"no run dir produced (rc={proc.returncode})",
        }
    rec["rc"] = proc.returncode
    rec["host_tag"] = f"console-{host.split('.')[-1]}"
    rec["wall_s"] = round(wall, 1)

    res_dir = out_root / "results"
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / f"{s}.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    w5 = rec.get("worst_5s") or {}
    with print_lock:
        print(
            f"[{time.strftime('%H:%M:%S')}] DONE  {spec.name:14s} rc={proc.returncode} exit={rec.get('result_exit')} "
            f"mean={rec.get('fps_mean', 0):5.1f} p50={rec.get('fps_p50', 0):5.1f} "
            f"worst5s={w5.get('fps', 0):5.1f} ({w5.get('bound', '?'):5s}, cpu={w5.get('est_cpu_ms', 0):4.1f}, "
            f"gw={w5.get('gpu_wait_ms', 0):4.1f}) wall={wall:5.1f}s",
            flush=True,
        )
        write_report(out_root)
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hosts", help="Comma-separated PS Vita host addresses (explicit, no default)")
    ap.add_argument("--vpk", help="Path to MRBR00001 VPK")
    ap.add_argument("--out", default=str(REPO / "work" / "vita-full-bench"), help="Output directory")
    ap.add_argument("--only", help="Comma-separated subset of scene names to run")
    ap.add_argument("--fixed-dt", type=int, default=0, help="RADICAL_FIXED_DT value (0 = real-time stepping)")
    ap.add_argument("--env", action="append", default=[], help="Extra --env KEY=VAL passed to run.py")
    ap.add_argument("--deploy", choices=("auto", "none", "full"), default="auto",
                    help="Deploy mode for first run on each console (subsequent runs use none)")
    ap.add_argument("--resume", action="store_true", help="Skip scenes with existing PASS result JSON")
    ap.add_argument("--analyze-only", action="store_true", help="Rebuild summary.json and report.md from existing runs")
    a = ap.parse_args(argv)

    out_root = Path(a.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    if a.analyze_only:
        runs_root = out_root / "runs"
        res_dir = out_root / "results"
        res_dir.mkdir(parents=True, exist_ok=True)
        for spec in SCENES:
            rd = newest_run_dir(runs_root / slug(spec.name))
            if rd is not None:
                rec = analyze_run(spec, rd)
                (res_dir / f"{slug(spec.name)}.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        write_report(out_root)
        print(f"Wrote {out_root / 'report.md'} and {out_root / 'summary.json'}")
        return 0

    if not a.hosts:
        ap.error("--hosts is required unless --analyze-only is set")
    if not a.vpk:
        ap.error("--vpk is required unless --analyze-only is set")
    vpk = Path(a.vpk).resolve()
    if not vpk.is_file():
        sys.exit(f"VPK not found: {vpk}")

    hosts = [h.strip() for h in a.hosts.split(",") if h.strip()]
    if a.only:
        wanted = [n.strip() for n in a.only.split(",") if n.strip()]
        unknown = [n for n in wanted if n not in SCENE_BY_NAME]
        if unknown:
            sys.exit(f"Unknown scene(s): {unknown}")
        selected = [SCENE_BY_NAME[n] for n in wanted]
    else:
        selected = list(SCENES)

    if a.resume:
        todo = []
        for spec in selected:
            rp = out_root / "results" / f"{slug(spec.name)}.json"
            if rp.is_file():
                try:
                    prev = json.loads(rp.read_text(encoding="utf-8"))
                    if prev.get("rc") == 0 and prev.get("result_exit") == 0:
                        continue
                except Exception:
                    pass
            todo.append(spec)
        print(f"Resuming: {len(selected) - len(todo)} already passed, {len(todo)} remaining", flush=True)
        selected = todo

    if not selected:
        write_report(out_root)
        print("All selected scenes already completed.")
        return 0

    work_q: queue.Queue[SceneSpec] = queue.Queue()
    for spec in selected:
        work_q.put(spec)

    # Pre-resolve per-console lock environments on the main thread (avoids lazy-import race in device.py).
    host_envs = {h: device.wrapper_env(h) for h in hosts}

    print_lock = threading.Lock()
    failures = []

    def worker(host: str):
        first = True
        env = host_envs[host]
        while True:
            try:
                spec = work_q.get_nowait()
            except queue.Empty:
                return
            dep = a.deploy if first else "none"
            try:
                rec = run_one_scene(spec, host, env, vpk, out_root, dep, a.fixed_dt, a.env, print_lock)
                if rec.get("rc") == 0 and rec.get("result_exit") == 0:
                    first = False
                else:
                    with print_lock:
                        failures.append((spec.name, rec.get("rc"), rec.get("result_exit")))
            except Exception as e:
                with print_lock:
                    print(f"ERROR on {host} running {spec.name}: {e}", flush=True)
                    failures.append((spec.name, -1, str(e)))
            finally:
                work_q.task_done()

    threads = [threading.Thread(target=worker, args=(h,), daemon=False) for h in hosts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    write_report(out_root)
    print(f"\nBenchmark finished. Report: {out_root / 'report.md'}", flush=True)
    if failures:
        print(f"Failures ({len(failures)}): {failures}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
