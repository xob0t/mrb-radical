"""Unit tests for scripts/vita/bench_full.py (manifest, CLI args, analysis, sustained vs hitch classification)."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def load_bench_full():
    spec = importlib.util.spec_from_file_location("mrb_bench_full", REPO / "scripts" / "vita" / "bench_full.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["mrb_bench_full"] = mod
    spec.loader.exec_module(mod)
    return mod


BENCH = load_bench_full()


def write_synthetic_run(run_dir: Path, scene: str, rows: list[tuple[int, float, float, float, int, int]], end_kind="natural"):
    run_dir.mkdir(parents=True, exist_ok=True)
    log_lines = [
        f"I Debug    MRB_PLAY launch {scene} mode=story index=3 frame=120",
        f"I Debug    MRB_PLAY scene {scene} frame=124",
        f"I Debug    MRB_PLAY end {scene} {end_kind} t=20.0 restarts=0 max_x=42.5 assists=0 exceptions=0 errors=0 next=Menu",
        f"I Debug    MRB_PLAY scene Menu frame={rows[-1][0] + 1}",
        "I shacccg  shader cache at end of run: 131 precompiled, 0 runtime cache, 0 compiled at run time (0 misses); libshacccg.suprx not loaded",
        "I gxm      peak CDRAM 72.5 MiB, peak LPDDR 8.0 MiB (peak LPDDR tex spill 0.0 MiB); 4 vertex",
        "I host     RESULT exit 0",
    ]
    (run_dir / "radical.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    header = "frame\twork_ms\tframe_ms\tdevice_draws\tfixed_steps\tgpu_wait_ms\tdisp_missed\tau_out_gaps\tau_out_gap_ms\tkernel_user_free_mib\tcdram_used_mib\n"
    body = "".join(
        f"{fr}\t{wm:.2f}\t{fm:.2f}\t{dr}\t{st}\t{gw:.2f}\t{1 if fm > 18 else 0}\t0\t0.0\t210.0\t72.0\n"
        for fr, wm, fm, gw, dr, st in rows
    )
    (run_dir / "frames.tsv").write_text(header + body, encoding="utf-8")


class BenchFullTests(unittest.TestCase):
    def test_scene_manifest_integrity(self):
        self.assertEqual(len(BENCH.SCENES), 46)
        names = [s.name for s in BENCH.SCENES]
        self.assertEqual(len(names), len(set(names)))
        for s in BENCH.SCENES:
            self.assertIn(s.mode, ("menu", "bot", "pilot", "survival"))
            if s.mode in ("menu", "survival"):
                self.assertGreater(s.frames, 0, s.name)
            else:
                self.assertTrue(bool(s.until), s.name)
                self.assertGreater(s.level_time, 0, s.name)

    def test_build_run_args_realtime_vs_fixed_dt(self):
        spec = BENCH.SCENE_BY_NAME["Level 3-1"]
        cmd_rt = BENCH.build_run_args(spec, Path("game.vpk"), Path("out"), "192.0.2.1", "auto", 0, [])
        self.assertIn("--screen", cmd_rt)
        self.assertIn("off", cmd_rt)
        self.assertIn("--clear-saves", cmd_rt)
        self.assertNotIn("--frames", cmd_rt)
        self.assertFalse(any("RADICAL_FIXED_DT" in x for x in cmd_rt))
        self.assertIn("--arg=-mrb-bot", cmd_rt)
        self.assertIn("--arg=Level 3-2", cmd_rt)

        cmd_f60 = BENCH.build_run_args(spec, Path("game.vpk"), Path("out"), "192.0.2.1", "none", 60, ["FOO=1"])
        self.assertIn("RADICAL_FIXED_DT=60", cmd_f60)
        self.assertIn("FOO=1", cmd_f60)

        pilot_cmd = BENCH.build_run_args(BENCH.SCENE_BY_NAME["Level 3-4"], Path("game.vpk"), Path("out"), "192.0.2.1", "none", 0, [])
        self.assertIn("--arg=-mrb-pilot", pilot_cmd)
        self.assertNotIn("--arg=-mrb-bot", pilot_cmd)

    def test_sustained_cpu_vs_isolated_hitch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1) Sustained CPU-bound 40 fps scene (25 ms CPU, 0 ms GPU wait)
            rows_cpu = [(fr, 25.0, 25.0, 0.0, 65, 1) for fr in range(0, 600)]
            rd_cpu = root / "runs" / "level-3-1" / "20261217-000001-console"
            write_synthetic_run(rd_cpu, "Level 3-1", rows_cpu)
            rec_cpu = BENCH.analyze_run(BENCH.SCENE_BY_NAME["Level 3-1"], rd_cpu)
            self.assertEqual(rec_cpu["result_exit"], 0)
            self.assertEqual(rec_cpu["shader_misses"], 0)
            self.assertTrue(rec_cpu["worst_5s"]["sustained"])
            self.assertEqual(rec_cpu["worst_5s"]["bound"], "CPU")
            self.assertAlmostEqual(rec_cpu["worst_5s"]["fps"], 40.0, delta=0.5)

            # 2) 60 fps scene with a single 350 ms upload hitch inside a 5 s window
            rows_hitch = [(fr, 16.5, 16.67, 8.0, 40, 1) for fr in range(0, 700)]
            rows_hitch[400] = (400, 350.0, 350.0, 0.0, 40, 1)
            rd_hitch = root / "runs" / "level-3-4" / "20261217-000002-console"
            write_synthetic_run(rd_hitch, "Level 3-4", rows_hitch)
            rec_hitch = BENCH.analyze_run(BENCH.SCENE_BY_NAME["Level 3-4"], rd_hitch)
            self.assertFalse(rec_hitch["worst_5s"]["sustained"])
            self.assertEqual(rec_hitch["worst_5s"]["bound"], "Hitch")
            self.assertLess(rec_hitch["worst_5s"]["fps"], 58.0)

            res_dir = root / "results"
            res_dir.mkdir(parents=True)
            (res_dir / "level-3-1.json").write_text(json.dumps(rec_cpu), encoding="utf-8")
            (res_dir / "level-3-4.json").write_text(json.dumps(rec_hitch), encoding="utf-8")
            BENCH.write_report(root)
            report = (root / "report.md").read_text(encoding="utf-8")
            sec_sus = report.split("## Isolated Hitch Dips")[0]
            sec_hitch = report.split("## Isolated Hitch Dips")[1].split("## All Completed Scenes")[0]
            self.assertIn("| Level 3-1 |", sec_sus)
            self.assertNotIn("| Level 3-4 |", sec_sus)
            self.assertIn("| Level 3-4 |", sec_hitch)


if __name__ == "__main__":
    unittest.main()
