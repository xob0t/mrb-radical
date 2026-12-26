"""Unit tests for MRB PS Vita trophies (`tools/mrb_trophies.py`, `trophies.lock`, `MrbTrophies.cs`, `radical/build.py`)."""

from __future__ import annotations

import importlib.util
import io
import json
import math
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import mrb_trophies  # noqa: E402


def _load_radical_build():
    spec = importlib.util.spec_from_file_location("_mrb_radical_build", REPO / "radical" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RADICAL_BUILD = _load_radical_build()


def _make_sample_png(size=(64, 64), color=(180, 32, 48, 255)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


class LockAndCsParityTest(unittest.TestCase):
    def test_lock_matches_mrb_trophies_cs_one_to_one(self):
        lock_entries = mrb_trophies.read_lock(REPO / "trophies.lock")
        self.assertEqual(len(lock_entries), 33)
        self.assertEqual([tid for tid, _ in lock_entries], list(range(1, 34)))

        cs_path = REPO / "radical" / "compat" / "MrbTrophies.cs"
        cs_text = cs_path.read_text(encoding="utf-8")
        pattern = re.compile(
            r"case\s+GameAchievements\.AchievementType\.([A-Z0-9_]+)\s*:\s*trophyId\s*=\s*(\d+)\s*;\s*return\s+true\s*;"
        )
        cs_matches = [(int(tid), key) for key, tid in pattern.findall(cs_text)]
        self.assertEqual(len(cs_matches), 33, "expected 33 switch cases in MrbTrophies.cs")
        self.assertEqual(cs_matches, lock_entries, "trophies.lock and MrbTrophies.cs must match 1:1 in exact order")

    def test_read_lock_validation(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.lock"
            p.write_text("1\tA\n3\tB\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                mrb_trophies.read_lock(p)

            p.write_text("1\tA\n2\tA\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                mrb_trophies.read_lock(p)

            p.write_text("# comment only\n\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                mrb_trophies.read_lock(p)


class FitGradesTest(unittest.TestCase):
    def test_mrb_33_large_budget_and_determinism(self):
        keys = [k for _, k in mrb_trophies.read_lock(REPO / "trophies.lock")]
        pcts = {k: round(1.0 + i * 1.5, 2) for i, k in enumerate(keys)}
        g1 = mrb_trophies.fit_grades(keys, pcts, policy="large")
        # Shuffled dict iteration order must produce identical grades.
        pcts_rev = {k: pcts[k] for k in reversed(keys)}
        g2 = mrb_trophies.fit_grades(keys, pcts_rev, policy="large")
        self.assertEqual(g1, g2)

        pts = sum(mrb_trophies.TROPHY_POINTS[v] for v in g1.values())
        self.assertGreaterEqual(pts, 950)
        self.assertLessEqual(pts, 1050)
        # Monotonic: rarer key (lower pct) never receives a lower grade than a more common key.
        rank = {"G": 3, "S": 2, "B": 1}
        for i in range(len(keys) - 1):
            self.assertGreaterEqual(rank[g1[keys[i]]], rank[g1[keys[i + 1]]])

    def test_small_policy_and_tie_breaking(self):
        keys = [f"ACH_{i:02d}" for i in range(1, 13)]
        # All equal/missing percentages -> deterministic tie break by lock order.
        grades = mrb_trophies.fit_grades(keys, {"ACH_01": math.nan, "ACH_02": None}, policy="small")
        pts = sum(mrb_trophies.TROPHY_POINTS[v] for v in grades.values())
        self.assertGreaterEqual(pts, 285)
        self.assertLessEqual(pts, 315)
        self.assertEqual(grades, mrb_trophies.fit_grades(keys, {}, policy="small"))

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            mrb_trophies.fit_grades([], {}, policy="large")
        with self.assertRaises(ValueError):
            mrb_trophies.fit_grades(["A", "A"], {}, policy="large")
        with self.assertRaises(ValueError):
            mrb_trophies.fit_grades(["A", "B"], {}, policy="large")  # max 180 < 950


class SteamParsersTest(unittest.TestCase):
    def test_parse_ssr_and_percentages(self):
        query_data = {
            "queries": [
                {
                    "queryKey": ["achievements", 361300, "schema_v2"],
                    "state": {
                        "data": {
                            "groups": [
                                {
                                    "achievements": [
                                        {
                                            "internal_key": 512,
                                            "api_name": "TRUE_WARRIOR",
                                            "name": "Synthetic Achievement One",
                                            "description": "Synthetic test description for fixture one.",
                                            "hidden": False,
                                            "icon_achieved": "abc.jpg",
                                        }
                                    ]
                                }
                            ]
                        }
                    },
                },
                {
                    "queryKey": ["achievements", 361300, "globalpercentages"],
                    "state": {"data": {"percentages": {"512": 2.0}}},
                },
                {
                    "queryKey": ["StoreItem", "app_361300", "include_assets_without_overrides"],
                    "state": {
                        "data": {
                            "asset_url_format": "steam/apps/361300/${FILENAME}",
                            "main_capsule": "capsule_616x353.jpg",
                            "header": "header.jpg",
                        }
                    },
                },
            ]
        }
        ssr = {
            "Config": {"STORE_ITEM_BASE_URL": "https://shared.fastly.steamstatic.com/store_item_assets/"},
            "renderContext": {"queryData": json.dumps(query_data)},
        }
        html = f'<html><script id="valve-ssr-data" type="application/json">{json.dumps(ssr)}</script></html>'
        parsed = mrb_trophies.parse_steam_ssr_html(html)
        self.assertIn("TRUE_WARRIOR", parsed["achievements"])
        self.assertEqual(parsed["fallback_percentages"]["TRUE_WARRIOR"], 2.0)
        self.assertEqual(
            parsed["banner_urls"][0],
            "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/361300/capsule_616x353.jpg",
        )

        pct_raw = json.dumps(
            {"achievementpercentages": {"achievements": [{"name": "TRUE_WARRIOR", "percent": "1.95"}]}}
        ).encode("utf-8")
        self.assertAlmostEqual(mrb_trophies.parse_steam_percentages_json(pct_raw)["TRUE_WARRIOR"], 1.95)


class TrpBuildVerifyDumpMetaTest(unittest.TestCase):
    def test_offline_placeholder_build_verify_dump_and_meta(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "trophies"
            trp_path = mrb_trophies.build_trophies(out_dir=out_dir, lock_path=REPO / "trophies.lock", offline=True)
            self.assertTrue(trp_path.is_file())
            self.assertTrue((out_dir / "trophies.tsv").is_file())

            info = mrb_trophies.verify_trp(trp_path, run_pubcmd=False)
            self.assertEqual(info["comm_id"], "MRBR00001_00")
            self.assertEqual(info["trophy_count"], 34)
            self.assertGreaterEqual(info["total_points"], 950)
            self.assertLessEqual(info["total_points"], 1050)

            extracted = Path(td) / "extracted"
            entries = mrb_trophies.dump_trp(trp_path, extract_dir=extracted)
            self.assertIn("TROPCONF.SFM", entries)
            self.assertIn("TROP.SFM", entries)
            self.assertIn("ICON0.PNG", entries)
            self.assertIn("TROP000.PNG", entries)
            self.assertIn("TROP033.PNG", entries)
            self.assertTrue((extracted / "TROP033.PNG").is_file())

            meta_path = Path(td) / "trophies.json"
            icons_zip = Path(td) / "trophy_icons.zip"
            mrb_trophies.export_meta(
                out_path=meta_path,
                icons_zip=icons_zip,
                lock_path=REPO / "trophies.lock",
                cache_dir=out_dir / "cache",
                offline=True,
            )
            manifest = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["np_comm_id"], "MRBR00001_00")
            self.assertEqual(len(manifest["trophies"]), 34)
            self.assertEqual(manifest["trophies"][0]["ttype"], "P")
            with zipfile.ZipFile(icons_zip, "r") as zf:
                names = zf.namelist()
                self.assertEqual(len(names), 35)
                self.assertIn("ICON0.PNG", names)
                self.assertIn("TROP000.PNG", names)
                self.assertIn("TROP033.PNG", names)

    def test_mocked_steam_cache_build_is_deterministic_and_verified(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "trophies"
            cache_dir = out_dir / "cache"
            icons_dir = cache_dir / "icons"
            icons_dir.mkdir(parents=True)

            locked = mrb_trophies.read_lock(REPO / "trophies.lock")
            achs = {}
            pcts = {}
            icon_bytes = _make_sample_png((64, 64), (210, 40, 50, 255))
            banner_bytes = _make_sample_png((616, 353), (90, 20, 25, 255))
            (cache_dir / "store_banner.png").write_bytes(banner_bytes)

            for idx, key in locked:
                achs[key] = {
                    "api_name": key,
                    "name": f"Title {idx}",
                    "description": f"Description for {key}",
                    "hidden": (idx == 33),
                    "icon_achieved": f"{key}.png",
                }
                pcts[key] = float(idx)
                (icons_dir / f"{key}.png").write_bytes(icon_bytes)

            (cache_dir / "steam_achievements.json").write_text(
                json.dumps({"app_id": 361300, "achievements": achs, "percentages": pcts}),
                encoding="utf-8",
            )

            trp1 = mrb_trophies.build_trophies(out_dir=out_dir, lock_path=REPO / "trophies.lock", offline=True)
            bytes1 = trp1.read_bytes()
            trp2 = mrb_trophies.build_trophies(out_dir=out_dir, lock_path=REPO / "trophies.lock", offline=True)
            bytes2 = trp2.read_bytes()
            self.assertEqual(bytes1, bytes2, "TRP build must be byte-for-byte deterministic")

            info = mrb_trophies.verify_trp(trp1, run_pubcmd=False)
            self.assertEqual(info["trophy_count"], 34)
            trp_mod = mrb_trophies._load_trp()
            unpacked = trp_mod.unpack_trp(bytes1)
            self.assertIn(b'id="033" hidden="yes"', unpacked["TROPCONF.SFM"])
            self.assertIn(b"<name>Title 1</name>", unpacked["TROP.SFM"])

    def test_pubcmd_output_filter(self):
        ok_stdout = "\n".join([
            "[Info]\tTROPHY.TRP: NP Comm ID = MRBR00001_00.",
            "[Info]\tTROPHY.TRP: Trophy Set Version = 01.00.",
            "[Debug]\tTROPHY.TRP: Platform = PS Vita.",
            "[Error]\tTROPHY.TRP:TROPCONF.SFM: Not signed.",
            "[Debug]\tOne or more error(s) found.",
        ])
        issues, saw_unsigned = mrb_trophies._check_pubcmd_output(ok_stdout, "")
        self.assertEqual(issues, [])
        self.assertTrue(saw_unsigned)

        bad_stdout = ok_stdout + "\n[Error]\tTROPHY.TRP:TROP.SFM: Invalid XML text(&). (Trophy #014 Name, Default Language)"
        issues, saw_unsigned = mrb_trophies._check_pubcmd_output(bad_stdout, "")
        self.assertEqual(len(issues), 1)
        self.assertIn("Invalid XML text(&)", issues[0])
        self.assertTrue(saw_unsigned)

    def test_interrupted_download_retries_missing_icons_and_custom_cache_dir(self):
        from unittest import mock
        locked = mrb_trophies.read_lock()
        with tempfile.TemporaryDirectory() as td:
            custom_cache = Path(td) / "isolated_cache_name"
            icons_dir = custom_cache / "icons"
            icons_dir.mkdir(parents=True)
            # Pre-seed metadata JSON and only half the icons (simulating interrupted download).
            achs = {}
            pcts = {}
            for tid, key in locked:
                achs[key] = {
                    "api_name": key,
                    "name": f"Title '{tid}'",
                    "description": f'Desc "{tid}" & <ok>',
                    "hidden": False,
                    "icon_achieved": f"{key.lower()}.png",
                }
                pcts[key] = float(tid)
                if tid <= 16:
                    (icons_dir / f"{key}.png").write_bytes(_make_sample_png((64, 64), (tid * 7 % 256, 80, 120, 255)))
            (custom_cache / "steam_achievements.json").write_text(
                json.dumps({"app_id": 361300, "achievements": achs, "percentages": pcts, "banner_urls": []}),
                encoding="utf-8",
            )
            (custom_cache / "store_banner.jpg").write_bytes(_make_sample_png((320, 176), (50, 20, 20, 255)))

            fetched_urls = []
            def fake_http_get(url: str) -> bytes:
                fetched_urls.append(url)
                return _make_sample_png((64, 64), (200, 100, 50, 255))

            with mock.patch.object(mrb_trophies, "_http_get", side_effect=fake_http_get):
                out_json = Path(td) / "meta" / "trophies.json"
                mrb_trophies.export_meta(out_path=out_json, cache_dir=custom_cache, offline=False)

            # Should have resumed downloading ONLY the 17 missing icons directly into custom_cache (not sibling "cache").
            self.assertEqual(len(fetched_urls), 17)
            self.assertFalse((Path(td) / "cache").exists())
            for _, key in locked:
                self.assertTrue((icons_dir / f"{key}.png").is_file())

            # An empty HTTP icon response must fail instead of writing a 0-byte file and falling back to a placeholder.
            missing_key = locked[-1][1]
            (icons_dir / f"{missing_key}.png").unlink()
            with mock.patch.object(mrb_trophies, "_http_get", return_value=b""):
                with self.assertRaisesRegex(ValueError, "empty icon response"):
                    mrb_trophies.export_meta(out_path=Path(td) / "meta" / "fail.json", cache_dir=custom_cache, offline=False)
            self.assertFalse((icons_dir / f"{missing_key}.png").exists())

    def test_verify_rejects_inconsistent_sfm_and_abnormal_pubcmd_exit(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "trp"
            trp_path = mrb_trophies.build_trophies(out_dir=out_dir, offline=True)
            trp_mod = mrb_trophies._load_trp()
            entries = trp_mod.unpack_trp(trp_path.read_bytes())

            # Mismatched <npcommid> in TROP.SFM must fail even with --no-pubcmd.
            bad_cid = dict(entries)
            bad_cid["TROP.SFM"] = bad_cid["TROP.SFM"].replace(b"MRBR00001_00", b"OTHR00001_00")
            p_cid = Path(td) / "bad_cid.trp"
            p_cid.write_bytes(trp_mod.pack_trp(list(bad_cid.items())))
            with self.assertRaisesRegex(ValueError, "npcommid"):
                mrb_trophies.verify_trp(p_cid, run_pubcmd=False)

            # Detached regular trophies (pid="-1" instead of "000") must fail.
            bad_pid = dict(entries)
            bad_pid["TROPCONF.SFM"] = bad_pid["TROPCONF.SFM"].replace(b'pid="000"', b'pid="-1"')
            bad_pid["TROP.SFM"] = bad_pid["TROP.SFM"].replace(b'pid="000"', b'pid="-1"')
            p_pid = Path(td) / "bad_pid.trp"
            p_pid.write_bytes(trp_mod.pack_trp(list(bad_pid.items())))
            with self.assertRaisesRegex(ValueError, "pid='000'"):
                mrb_trophies.verify_trp(p_pid, run_pubcmd=False)

            # Abnormal exit code (17 with empty output) and exit 1 without unsigned notice must fail.
            fake_exe = Path(td) / "psp2pubcmd.exe"
            fake_exe.write_bytes(b"")
            for rc, out in (
                (17, ""),
                (1, "[Info]\tTROPHY.TRP: NP Comm ID = MRBR00001_00.\n"),
                (-1, "[Error]\tTROPHY.TRP:TROPCONF.SFM: Not signed.\n"),
            ):
                with mock.patch.object(mrb_trophies, "find_psp2pubcmd", return_value=fake_exe), \
                        mock.patch.object(mrb_trophies.subprocess, "run", return_value=mock.Mock(returncode=rc, stdout=out, stderr="")):
                    with self.assertRaises(ValueError):
                        mrb_trophies.verify_trp(trp_path, run_pubcmd=True)


class RadicalBuildWrapperTest(unittest.TestCase):
    def test_parse_wrapper_args(self):
        fwd, pack_only, no_trp, exp = RADICAL_BUILD.parse_wrapper_args(["--arch", "armv7", "--no-trophies", "vpk"])
        self.assertEqual(fwd, ["--arch", "armv7", "vpk"])
        self.assertFalse(pack_only)
        self.assertTrue(no_trp)
        self.assertIsNone(exp)

        fwd, pack_only, no_trp, exp = RADICAL_BUILD.parse_wrapper_args(["--export-trophies"])
        self.assertEqual(fwd, [])
        self.assertEqual(exp, "")

        fwd, pack_only, no_trp, exp = RADICAL_BUILD.parse_wrapper_args(["--export-trophies", "out/dir", "--arch", "x64"])
        self.assertEqual(fwd, ["--arch", "x64"])
        self.assertEqual(exp, "out/dir")

        fwd, pack_only, no_trp, exp = RADICAL_BUILD.parse_wrapper_args(["--export-trophies=out/eq"])
        self.assertEqual(fwd, [])
        self.assertEqual(exp, "out/eq")

        # --export-trophies immediately before a stage name must not consume the stage name.
        fwd, pack_only, no_trp, exp = RADICAL_BUILD.parse_wrapper_args(["--export-trophies", "vpk"])
        self.assertEqual(fwd, ["vpk"])
        self.assertEqual(exp, "")

    def test_want_trophies_matrix(self):
        # PC x64 never wants trophies.
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "x64"], is_armv7=False, no_trophies=False))
        # Vita default all stages -> wants trophies.
        self.assertTrue(RADICAL_BUILD.want_trophies(["--arch", "armv7"], is_armv7=True, no_trophies=False))
        # Vita with boolean flags + default stages -> wants trophies.
        self.assertTrue(
            RADICAL_BUILD.want_trophies(
                ["--arch", "armv7", "--dn2cpp-trim-reflection", "--precompile-shaders"],
                is_armv7=True,
                no_trophies=False,
            )
        )
        # Vita explicit vpk stage -> wants trophies.
        self.assertTrue(
            RADICAL_BUILD.want_trophies(["--arch", "armv7", "--vita-heap-mb", "128", "package", "vpk"], is_armv7=True, no_trophies=False)
        )
        # Vita pre-vpk stages (used by gate.py) -> must NOT require trophies.
        self.assertFalse(
            RADICAL_BUILD.want_trophies(
                ["--arch", "armv7", "recover", "repair", "link", "il2cpp"],
                is_armv7=True,
                no_trophies=False,
            )
        )
        self.assertFalse(
            RADICAL_BUILD.want_trophies(["--arch", "armv7", "--precompile-shaders", "package"], is_armv7=True, no_trophies=False)
        )
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "armv7", "tools"], is_armv7=True, no_trophies=False))
        # Opt-out via --no-trophies.
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "armv7"], is_armv7=True, no_trophies=True))
        # Explicit --vita-trophy overrides auto-generation.
        self.assertFalse(
            RADICAL_BUILD.want_trophies(
                ["--arch", "armv7", "--vita-trophy", "MRBR00001_00=custom.trp"],
                is_armv7=True,
                no_trophies=False,
            )
        )
        self.assertFalse(
            RADICAL_BUILD.want_trophies(
                ["--arch", "armv7", "--vita-trophy=MRBR00001_00=custom.trp"],
                is_armv7=True,
                no_trophies=False,
            )
        )
        # Informational flags never trigger trophy generation.
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "armv7", "--help"], is_armv7=True, no_trophies=False))
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "armv7", "-h"], is_armv7=True, no_trophies=False))
        self.assertFalse(RADICAL_BUILD.want_trophies(["--arch", "armv7", "--api-version"], is_armv7=True, no_trophies=False))

    def test_export_trophy_meta_passes_isolated_cache_dir(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            work_dir = Path(td) / "isolated-work"
            out_dir = Path(td) / "export"
            seen = []
            with mock.patch.dict(os.environ, {"MRB_RADICAL_WORK": str(work_dir)}), \
                    mock.patch.object(RADICAL_BUILD.subprocess, "run", side_effect=lambda cmd, **kw: (seen.append(cmd), mock.Mock(returncode=0))[1]):
                RADICAL_BUILD.export_trophy_meta(out_dir, dict(os.environ))
            self.assertEqual(len(seen), 1)
            cmd = seen[0]
            self.assertIn("--cache-dir", cmd)
            self.assertEqual(Path(cmd[cmd.index("--cache-dir") + 1]), (work_dir / "trophies" / "cache").resolve())

    def test_armv7_does_not_inject_vita_heap_mb_default_and_forwards_explicit(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            work_dir = td_path / "isolated-work"
            fake_game = td_path / "player"
            fake_pack = td_path / "pack"
            fake_radical = td_path / "radical"
            fake_cecil = td_path / "cecil.dll"

            def run_main(argv):
                seen = []
                with mock.patch.dict(os.environ, {"MRB_RADICAL_WORK": str(work_dir)}), \
                        mock.patch.object(RADICAL_BUILD, "player", return_value=fake_game), \
                        mock.patch.object(RADICAL_BUILD, "write_pack", return_value=fake_pack), \
                        mock.patch.object(RADICAL_BUILD.locate, "radical", return_value=fake_radical), \
                        mock.patch.object(RADICAL_BUILD.locate, "sources", return_value={}), \
                        mock.patch.object(RADICAL_BUILD.paths, "cecil", return_value=fake_cecil), \
                        mock.patch.object(RADICAL_BUILD.subprocess, "run", side_effect=lambda cmd, **kw: (seen.append(cmd), mock.Mock(returncode=0))[1]):
                    with self.assertRaises(SystemExit) as ctx:
                        RADICAL_BUILD.main(argv)
                self.assertEqual(ctx.exception.code, 0)
                self.assertEqual(len(seen), 1)
                return seen[0]

            default_cmd = run_main(["--arch", "armv7", "--no-livearea", "--no-trophies", "vpk"])
            self.assertFalse(
                any(a == "--vita-heap-mb" or a.startswith("--vita-heap-mb=") for a in default_cmd),
                f"unexpected --vita-heap-mb in default armv7 command: {default_cmd}",
            )

            explicit_cmd = run_main(["--arch", "armv7", "--no-livearea", "--no-trophies", "--vita-heap-mb", "160", "vpk"])
            idx = explicit_cmd.index("--vita-heap-mb")
            self.assertEqual(explicit_cmd[idx + 1], "160")

            explicit_eq_cmd = run_main(["--arch", "armv7", "--no-livearea", "--no-trophies", "--vita-heap-mb=144", "vpk"])
            self.assertIn("--vita-heap-mb=144", explicit_eq_cmd)


if __name__ == "__main__":
    unittest.main()
