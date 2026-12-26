"""Unit tests for Mother Russia Bleeds' browser VPK builder (web/, scripts/vita/stage_web.py,
tools/textures/texture_build.py, tools/textures/texture_codecs.py, and tools/mrb_trophies.py).

Run with:
    python -I tools/test_web_builder.py
"""

import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "vita"))
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "textures"))
sys.path.insert(0, str(REPO / "web"))

import locate  # noqa: E402

RADICAL = locate.radical(needs=("texture_subst", "web_builder"), exe=False)
sys.path.insert(0, str(RADICAL / "tools" / "texture-subst"))
sys.path.insert(0, str(RADICAL / "tools" / "web-builder"))

import base_crypto  # noqa: E402
import builder  # noqa: E402
import export_builtin_cg  # noqa: E402
import livearea  # noqa: E402
import mrb_livearea  # noqa: E402
import mrb_trophies  # noqa: E402
import stage_web  # noqa: E402
import subst  # noqa: E402
import texture_build  # noqa: E402
import texture_codecs  # noqa: E402
import trp  # noqa: E402

GENUINE_BUILTIN_CG_BYTES = (
    json.dumps(export_builtin_cg.extract_builtin_cg(RADICAL), separators=(",", ":")) + "\n"
).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_png_bytes(size, color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestSteamBuildsPin(unittest.TestCase):
    def test_steam_builds_schema_and_key_files(self):
        doc = stage_web.load_builds()
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["app_id"], 361300)
        newest = doc["builds"][-1]
        self.assertTrue(newest["name"].startswith("Steam build "))
        files = newest["files"]
        for rel, sha in files.items():
            self.assertEqual(len(sha), 64, rel)
            int(sha, 16)
        keys = stage_web.key_files()
        self.assertTrue(any(k.endswith("/Assembly-CSharp.dll") for k in keys))
        for k in keys:
            self.assertIn(k, files, f"key_file {k} missing from newest build files")


class TestTextureCodecs(unittest.TestCase):
    def test_bc1_and_bc3_parity_and_stand_in(self):
        rng = np.random.default_rng(1986)
        samples = [
            np.full((8, 8, 4), (120, 40, 200, 255), dtype=np.uint8),
            rng.integers(0, 256, size=(16, 16, 4), dtype=np.uint8),
            np.zeros((4, 4, 4), dtype=np.uint8),
        ]
        try:
            import etcpak as real_etcpak  # type: ignore
        except ImportError:
            real_etcpak = None

        for arr in samples:
            h, w, _ = arr.shape
            bc1 = texture_codecs.compress_bc1(arr.tobytes(), w, h)
            bc3 = texture_codecs.compress_bc3(arr.tobytes(), w, h)
            self.assertEqual(len(bc1), (w // 4) * (h // 4) * 8)
            self.assertEqual(len(bc3), (w // 4) * (h // 4) * 16)
            if real_etcpak is not None and not (getattr(real_etcpak, "__doc__", None) or "").startswith("tools/textures/texture_codecs.py"):
                self.assertEqual(bc1, real_etcpak.compress_bc1(arr.tobytes(), w, h))
                self.assertEqual(bc3, real_etcpak.compress_bc3(arr.tobytes(), w, h))

    def test_browser_dxt_matches_reference(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        # Cover mixed, clear, opaque and solid 565 blocks, including alpha
        # values at the cutout threshold and endpoints with tied brightness.
        pixels = np.random.default_rng(1986).integers(0, 256, (128, 256, 4), dtype=np.uint8)
        pixels[:4, :, 3] = 0
        pixels[4:8, :, 3] = 255
        pixels[8:12, :, :] = (211, 174, 38, 127)
        pixels[12:16, :, :3] &= np.uint8(3)
        pixels[16:20, :, :3] = (128, 64, 32)
        pixels[16:20, ::2, 3] = 128
        pixels[16:20, 1::2, 3] = 127
        pixels[20:24, :, 3] = 120

        def bc1(a):
            return texture_codecs.compress_bc1(a.tobytes(), a.shape[1], a.shape[0])

        expected = (bc1(pixels) + subst.bc1a_encode(pixels, bc1)
                    + texture_codecs.compress_bc3(pixels.tobytes(), 256, 128))
        script = f"""
import {{ encodeBlocks }} from {json.dumps((REPO / "web" / "dxt.js").as_uri())};
import {{ readFileSync }} from 'node:fs';
const input = readFileSync(0);
for (const fmt of ['DXT1', 'DXT1A', 'DXT5']) {{
  const size = 128 * 256 / (fmt === 'DXT5' ? 1 : 2);
  const dst = new Uint8Array(size + 16).subarray(8, size + 8);
  encodeBlocks(input, 256, 128, fmt, dst);
  process.stdout.write(dst);
}}
"""
        result = subprocess.run([node, "--input-type=module", "-e", script], input=pixels.tobytes(),
                                capture_output=True, check=True)
        self.assertEqual(sha256_bytes(result.stdout), sha256_bytes(expected))

    def test_setup_stand_ins(self):
        installed = builder.setup(stand_ins=True)
        self.assertIn("etcpak", installed)
        self.assertIn("texture2ddecoder", installed)

    def test_texture_build_rules_not_shadowed_by_upgrade_rules(self):
        """Importing texture_build with tools/upgrade first on sys.path must still bind tools/textures/rules.py."""
        code = (
            f"import sys; sys.path.insert(0, {str(REPO / 'tools' / 'upgrade')!r}); "
            f"sys.path.insert(1, {str(REPO / 'tools' / 'textures')!r}); "
            f"sys.path.insert(2, {str(RADICAL / 'tools' / 'texture-subst')!r}); "
            "import rules as upgrade_rules, texture_build; "
            "assert not hasattr(upgrade_rules, 'decide'); "
            "assert callable(texture_build.rules.decide); "
            "print('OK')"
        )
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
        self.assertEqual(r.stdout.strip(), "OK")


class TestParallelBuild(unittest.TestCase):
    def test_texture_memory_error_reaches_worker_retry(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        tex = SimpleNamespace(m_Name="sprite", m_Width=8, m_Height=8, m_IsReadable=False)
        obj = SimpleNamespace(assets_file=SimpleNamespace(name="sprites"), type=SimpleNamespace(name="Texture2D"),
                              read=lambda: tex, path_id=1)
        with tempfile.TemporaryDirectory() as tmp, \
                patch("UnityPy.load", return_value=SimpleNamespace(objects=[obj])), \
                patch.object(texture_build, "texture_bytes", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                texture_build.build_file((tmp, "sprites", None, None))

    def test_split_keeps_textures_with_their_source_file(self):
        entries = [{"path": name, "source_size": size} for name, size in (("level0", 7), ("assets", 1), ("level1", 3))]
        stream_sizes = {"assets.ress": 280}
        self.assertEqual(builder.split_work(entries, 2, stream_sizes), [["assets"], ["level0", "level1"]])
        self.assertEqual(builder.split_work(entries, 1, stream_sizes), [["assets", "level0", "level1"]])

    def test_merge_matches_serial_and_rejects_missing_duplicate_or_damaged_parts(self):
        pack_build = "player example"
        records = [["b.assets", 2], ["a.assets", 1]]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            serial = subst.Writer(pack_build)
            for i, (name, pid) in enumerate(records):
                pixels = bytes([pid] * 256) if i else bytes(range(256))
                asset = subst.AssetInfo(name, 8, 8, 4, 1, len(pixels), subst.INLINE, None, 0, len(pixels),
                                        hashlib.sha256(pixels).digest())
                part = subst.Writer(pack_build)
                for writer in (serial, part):
                    writer.add(name, pid, asset, subst.RGBA8, 8, 8, 1, pixels)
                src_dir = root / f"source-{1 - i}"
                part.write(src_dir)
                (src_dir / "part.json").write_text(
                    json.dumps({"textures": 1, "texture_keys": [[name, pid]], "streams": []}),
                    encoding="utf-8",
                )
            serial.items.sort(key=lambda it: (it[0].lower(), it[1]))
            serial.write(root / "serial")

            def merge(n, damage=False, drop_part=None, extra_expected_key=False):
                for i in range(n):
                    if i == drop_part:
                        continue
                    shutil.copytree(root / f"source-{i % 2}", root / f"part-{i}", dirs_exist_ok=True)
                if extra_expected_key:
                    mp = root / "part-0" / "part.json"
                    meta = json.loads(mp.read_text(encoding="utf-8"))
                    meta["texture_keys"].append(["missing.assets", 99])
                    meta["textures"] = len(meta["texture_keys"])
                    mp.write_text(json.dumps(meta), encoding="utf-8")
                if damage:
                    (root / "part-0" / subst.CONTAINER).write_bytes(b"damaged")
                builder.merge_parts(pack_build, root, n, lambda *_: None, expected_parts=list(range(n)))

            merge(2)
            self.assertFalse(list(root.glob("part-*")))
            for name in ("manifest.bin", subst.CONTAINER):
                self.assertEqual((root / "serial" / name).read_bytes(),
                                 (root / "data" / "radical-textures" / name).read_bytes())
            with self.assertRaisesRegex(builder.Refused, "missing texture pack metadata"):
                merge(2, drop_part=1)
            shutil.rmtree(root / "part-0", ignore_errors=True)
            with self.assertRaisesRegex(builder.Refused, "texture keys mismatch"):
                merge(2, extra_expected_key=True)
            for p in root.glob("part-*"):
                shutil.rmtree(p, ignore_errors=True)
            with self.assertRaisesRegex(builder.Refused, "duplicate texture"):
                merge(3)
            for p in root.glob("part-*"):
                shutil.rmtree(p, ignore_errors=True)
            with self.assertRaisesRegex(builder.Refused, "damaged texture"):
                merge(2, damage=True)

    def test_build_texture_pack_rejects_dropped_texture_from_inventory(self):
        import dataclasses
        from unittest.mock import patch

        pixels = bytes(range(256))
        info = dataclasses.asdict(subst.AssetInfo(
            "tex", 8, 8, 4, 1, len(pixels), subst.INLINE, None, 0, len(pixels),
            hashlib.sha256(pixels).digest(),
        ))
        fake_inv = {
            "textures": [
                {"file": "a.assets", "path_id": 1, "info": info},
                {"file": "a.assets", "path_id": 2, "info": info},
            ],
            "streams": [],
        }
        # Simulate build_file silently omitting path_id 2 despite inventory discovering both.
        one_result = [(("a.assets", 1), info, "RGBA8", 8, 8, 1, pixels, {"name": "tex"})]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(subst, "inventory", return_value=fake_inv), \
                patch.object(texture_build, "plan_jobs", return_value=[("dummy",)]), \
                patch.object(texture_build, "build_file", return_value=one_result):
            with self.assertRaisesRegex(builder.Refused, "texture pack key mismatch"):
                builder.build_texture_pack(Path(tmp), Path(tmp), "player test", Path(tmp) / "out",
                                           lambda *_: None, lambda *_: None)

        # Readable and zero-dimension textures must be excluded from expected keys while preserving streams.
        readable_info = dict(info, readable=True)
        zero_w_info = dict(info, width=0)
        zero_h_info = dict(info, height=0)
        stream_ref = {"file": "a.assets", "path_id": 10, "class": "Texture2D",
                      "path": "a.assets.resS", "offset": 0, "size": 256}
        mixed_inv = {
            "textures": [
                {"file": "a.assets", "path_id": 1, "info": info},
                {"file": "a.assets", "path_id": 10, "info": readable_info},
                {"file": "a.assets", "path_id": 11, "info": zero_w_info},
                {"file": "a.assets", "path_id": 12, "info": zero_h_info},
            ],
            "streams": [stream_ref],
        }
        self.assertEqual(
            [t["path_id"] for t in mixed_inv["textures"] if texture_build.substitutable_inventory_entry(t)],
            [1],
        )
        jobs = texture_build.plan_jobs(mixed_inv["textures"], Path("."), stream_dir=Path("."))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0][3], {1})
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(subst, "inventory", return_value=mixed_inv), \
                patch.object(texture_build, "build_file", return_value=one_result):
            m, _sha, stats, streams = builder.build_texture_pack(
                Path(tmp), Path(tmp), "player test", Path(tmp) / "out",
                lambda *_: None, lambda *_: None,
            )
            self.assertEqual(stats["textures"], 1)
            self.assertEqual([(r.file, r.path_id) for r in m.textures], [("a.assets", 1)])
            self.assertEqual(streams, [stream_ref])

    def test_discover_convertible_validates_buildsettings_scenes_and_externals(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for name in ("globalgamemanagers", "globalgamemanagers.assets", "level0", "sharedassets0.assets"):
                (data / name).write_bytes(b"stub")

            def fake_load(path: Path):
                name = path.name
                if name == "globalgamemanagers":
                    return SimpleNamespace(
                        objects={1: SimpleNamespace(class_id=141, get_raw_data=lambda: b"bs")},
                        externals=[],
                    )
                if name == "level0":
                    return SimpleNamespace(
                        objects={},
                        externals=[SimpleNamespace(path="sharedassets0.assets"), SimpleNamespace(path="library/unity default resources")],
                    )
                return SimpleNamespace(objects={}, externals=[])

            sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
            import migrate
            import sfile

            # Missing level1 when BuildSettings declares 2 scenes must fail.
            with patch.object(sfile, "load", side_effect=fake_load), \
                    patch.object(migrate, "read_partial", return_value={"scenes": ["a.unity", "b.unity"]}):
                with self.assertRaisesRegex(builder.Refused, "level1 is missing"):
                    builder.discover_convertible(data)

            # With level1 present, missing library/unity default resources (Resources/unity default resources) must fail.
            (data / "level1").write_bytes(b"stub")
            with patch.object(sfile, "load", side_effect=fake_load), \
                    patch.object(migrate, "read_partial", return_value={"scenes": ["a.unity", "b.unity"]}):
                with self.assertRaisesRegex(builder.Refused, "unity default resources is missing"):
                    builder.discover_convertible(data)

            # With Resources/unity default resources present, missing sharedassets0.assets must fail, else pass.
            (data / "Resources").mkdir()
            (data / "Resources" / "unity default resources").write_bytes(b"stub")
            with patch.object(sfile, "load", side_effect=fake_load), \
                    patch.object(migrate, "read_partial", return_value={"scenes": ["a.unity", "b.unity"]}):
                found = builder.discover_convertible(data)
            self.assertEqual(len(found), 6)

            (data / "sharedassets0.assets").unlink()
            with patch.object(sfile, "load", side_effect=fake_load), \
                    patch.object(migrate, "read_partial", return_value={"scenes": ["a.unity", "b.unity"]}):
                with self.assertRaisesRegex(builder.Refused, "sharedassets0.assets is missing"):
                    builder.discover_convertible(data)


class TestBuilderRefusals(unittest.TestCase):
    def test_first_use_hints_refuses_game_strings_extra_keys_and_bad_rows(self):
        sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
        import first_use_hints

        valid = {
            "format": 1,
            "kinds": ["tex", "obj", "var"],
            "flags": ["-", "L", "LP", "S"],
            "files": ["resources.assets", "sharedassets0.assets"],
            "var_specs": ["vs PIXELSNAP_ON"],
            "rows": [
                [0, 0, 1, 42, 2, 28, 152, -1],
                [0, 2, 0, 520, 1, 48, 0, 0],
            ],
        }
        first_use_hints.validate_hints(valid)

        # Extra document property must be rejected.
        with self.assertRaisesRegex(ValueError, "unexpected schema keys"):
            first_use_hints.validate_hints(dict(valid, extra="SecretScene"))

        # Dict instead of list for kinds/flags must be rejected.
        with self.assertRaisesRegex(ValueError, "invalid kinds"):
            first_use_hints.validate_hints(dict(valid, kinds={"tex": "leak", "obj": 1, "var": 2}))
        with self.assertRaisesRegex(ValueError, "invalid flags"):
            first_use_hints.validate_hints(dict(valid, flags={"-": "leak", "L": 1, "LP": 2, "S": 3}))

        # Non-standard file name (could leak game asset name) must be rejected.
        with self.assertRaisesRegex(ValueError, "non-standard Unity file name"):
            first_use_hints.validate_hints(dict(valid, files=["secret_level.assets"]))

        # Arbitrary uppercase keyword outside Unity's built-in allowlist must be rejected.
        with self.assertRaisesRegex(ValueError, "non-standard shader variant spec"):
            first_use_hints.validate_hints(dict(valid, var_specs=["vs SECRET_GAME_SHADER"]))

        # Non-var row with var_spec_idx != -1 must be rejected.
        with self.assertRaisesRegex(ValueError, "var_spec_idx == -1"):
            first_use_hints.validate_hints(dict(valid, rows=[[0, 0, 1, 42, 2, 28, 152, 0]]))

    def test_missing_data_dir_or_managed_dir_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            game.mkdir()
            base = root / "base"
            base.mkdir()
            out = root / "out"
            with self.assertRaisesRegex(builder.Refused, "folder is missing"):
                builder.build(game, base, out, log=lambda *_: None)
            (game / builder.DATA_DIR).mkdir()
            with self.assertRaisesRegex(builder.Refused, "Managed is missing"):
                builder.build(game, base, out, log=lambda *_: None)

    def test_empty_and_incomplete_steam_pins_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            (game / builder.DATA_DIR / "Managed").mkdir(parents=True)
            key_rel = f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll"
            (game / key_rel).write_bytes(b"asm")

            bad_docs = [
                # Empty files map
                {"format": 1, "key_files": [key_rel], "builds": [{"name": "Steam build 1", "files": {}}]},
                # key_file missing from files
                {"format": 1, "key_files": [key_rel], "builds": [{"name": "Steam build 1", "files": {"Mother Russia Bleeds.exe": "a" * 64}}]},
                # Malformed SHA-256
                {"format": 1, "key_files": [key_rel], "builds": [{"name": "Steam build 1", "files": {key_rel: "not-hex"}}]},
                # Empty key_files
                {"format": 1, "key_files": [], "builds": [{"name": "Steam build 1", "files": {key_rel: "a" * 64}}]},
            ]
            for i, doc in enumerate(bad_docs):
                p = root / f"bad-{i}.json"
                p.write_text(json.dumps(doc), encoding="utf-8")
                with self.assertRaises(SystemExit, msg=f"load_builds accepted bad doc {i}"):
                    stage_web.load_builds(p)
                with self.assertRaises(SystemExit, msg=f"verify_install accepted bad doc {i}"):
                    stage_web.verify_install(game, doc)
                res = builder.inspect(game, p, "Steam build 1")
                self.assertFalse(res["ok"], f"builder.inspect accepted bad doc {i}: {res}")

    def test_client_metadata_and_first_use_hints_round_trip(self):
        rt = json.loads(builder.RUNTIME_INIT_JSON.decode("utf-8"))
        self.assertEqual(len(rt["root"]), 1)
        self.assertEqual(rt["root"][0]["assemblyName"], "MrbCompat")
        sa = json.loads(builder.SCRIPTING_ASSEMBLIES_JSON.decode("utf-8"))
        self.assertEqual(len(sa["names"]), len(sa["types"]))
        self.assertIn("MRB.Game.dll", sa["names"])

        # Validate zero-IP first-use hints round-trip against a mocked BuildSettings scene list.
        sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
        import first_use_hints
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fu = root / "first-use.txt"
            fu.write_text(
                "# radical first-use v1\n"
                "Menu\ttex\tsharedassets0.assets\t42\tLP\t28\t152\tSecretGameAssetName\n"
                "Level 1-1\tvar\tresources.assets\t520\tL\t48\t0\tvs PIXELSNAP_ON POINT\n",
                encoding="utf-8",
            )
            with patch.object(first_use_hints, "build_settings_scenes", return_value=["Menu", "Level 1-1"]):
                doc = first_use_hints.encode_hints(fu, root)
                serialized = json.dumps(doc)
                self.assertNotIn("SecretGameAssetName", serialized)
                self.assertNotIn("Menu", serialized)
                self.assertNotIn("Level 1-1", serialized)
                expanded = first_use_hints.expand_hints(doc, root).decode("utf-8")
            rows = [ln.split("\t") for ln in expanded.splitlines() if ln and not ln.startswith("#")]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0][:7], ["Menu", "tex", "sharedassets0.assets", "42", "LP", "28", "152"])
            self.assertEqual(rows[0][7], "-")
            self.assertEqual(rows[1], ["Level 1-1", "var", "resources.assets", "520", "L", "48", "0", "vs PIXELSNAP_ON POINT"])

    def test_make_cg_jobs_uses_real_radical_api_and_encodes_rcgj(self):
        from unittest.mock import patch
        import cg_jobs
        import export_builtin_cg

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base, out_data, out_dir = root / "base", root / "data", root / "out"
            (base / "cg").mkdir(parents=True)
            out_data.mkdir()
            (base / "cg" / "cg-programs.txt").write_text("radical-cg-programs 1\n", encoding="utf-8")
            doc = export_builtin_cg.extract_builtin_cg(RADICAL)
            (base / "builtin-cg.json").write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(cg_jobs.CgJobsError):
                builder.make_cg_jobs(base, out_data, out_dir, log=lambda *_: None)
            with patch.object(cg_jobs, "collect_shaders_from_data_dir", return_value=[]):
                entries, n_jobs = builder.make_cg_jobs(base, out_data, out_dir, log=lambda *_: None)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0][0], "cg-jobs.bin")
            blob = Path(entries[0][2]).read_bytes()
            decoded = cg_jobs.decode_cg_jobs(blob)
            self.assertEqual(len(decoded), n_jobs)
            self.assertGreaterEqual(n_jobs, 2)  # at least clear internal jobs

    def test_stream_verification_rejects_missing_and_truncated_audio(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            data = game / builder.DATA_DIR
            data.mkdir(parents=True)
            (data / "sharedassets0.resource").write_bytes(b"0123456789")
            refs = [{"file": "sharedassets0.assets", "path_id": 7, "class": "AudioClip",
                     "path": "sharedassets0.resource", "offset": 2, "size": 8}]
            ok = builder._discover_and_verify_streams(game, data, refs, set(), subst)
            self.assertEqual(len(ok), 1)

            # Truncated audio stream fails closed.
            (data / "sharedassets0.resource").write_bytes(b"01234")
            with self.assertRaisesRegex(builder.Refused, "truncated"):
                builder._discover_and_verify_streams(game, data, refs, set(), subst)

            # Missing audio stream fails closed.
            (data / "sharedassets0.resource").unlink()
            with self.assertRaisesRegex(builder.Refused, "is missing"):
                builder._discover_and_verify_streams(game, data, refs, set(), subst)

    def test_cil_layouts_edge_cases(self):
        sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
        import cil_layouts

        # Reserved compressed uint prefix 0xE0..0xFF and truncated buffers must raise ValueError.
        with self.assertRaisesRegex(ValueError, "reserved"):
            cil_layouts._read_compressed_uint(b"\xe0\x00\x00\x00", 0)
        with self.assertRaisesRegex(ValueError, "truncated"):
            cil_layouts._read_compressed_uint(b"\x80", 0)
        with self.assertRaisesRegex(ValueError, "truncated"):
            cil_layouts._read_compressed_uint(b"", 0)

        # Nested generic substitution inside T[] and List<T>.
        gargs = (("prim", "System.Int32"),)
        self.assertEqual(cil_layouts._subst_gargs(("array", ("var", 0)), gargs), ("array", ("prim", "System.Int32")))
        self.assertEqual(
            cil_layouts._subst_gargs(("generic", None, 42, (("var", 0),)), gargs),
            ("generic", None, 42, (("prim", "System.Int32"),)),
        )

    def test_legacy_five_tuple_build_pack_job_dispatches_radical_root(self):
        import build_pack
        calls = []
        orig = build_pack._worker_build_file
        try:
            build_pack._worker_build_file = lambda job: calls.append(job) or []
            res = build_pack.build_file(("data_dir", "sharedassets0.assets", None, {1}, str(RADICAL)))
            self.assertEqual(res, [])
            self.assertEqual(calls, [("data_dir", "sharedassets0.assets", None, {1}, None, str(RADICAL))])
        finally:
            build_pack._worker_build_file = orig

    def test_read_stream_case_insensitive_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "SharedAssets0.Assets.ResS").write_bytes(b"0123456789abcdef")

            class _SD:
                path = "archive:/sharedassets0.assets.resS"
                offset = 4
                size = 6

            class _Tex:
                m_StreamData = _SD()

            self.assertEqual(texture_build.read_stream(root, _Tex()), b"456789")
            index = texture_build._stream_index(root)
            self.assertEqual(texture_build.read_stream(root, _Tex(), index), b"456789")
            index["sharedassets0.assets.ress"].append(root / "sharedassets0.assets.resS")
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                texture_build.read_stream(root, _Tex(), index)


class TestStageWebHelpers(unittest.TestCase):
    def test_stage_web_file_manifests_exist(self):
        for site_rel, repo_rel in stage_web.PORT_PY.items():
            self.assertTrue((REPO / repo_rel).is_file(), f"missing PORT_PY {site_rel} -> {repo_rel}")
        for site_rel, rad_rel in stage_web.RADICAL_PY.items():
            self.assertTrue((RADICAL / rad_rel).is_file(), f"missing RADICAL_PY {site_rel} -> {rad_rel}")
        for name in stage_web.WEB_FILES:
            self.assertTrue((REPO / "web" / name).is_file(), f"missing WEB_FILES {name}")
        for name in stage_web.RADICAL_JS:
            self.assertTrue((RADICAL / "tools" / "web-builder" / name).is_file(), f"missing RADICAL_JS {name}")

    def test_isolated_pyodide_layout_imports(self):
        """Copies PORT_PY + RADICAL_PY into an isolated temp dir matching Pyodide's /py and verifies imports."""
        with tempfile.TemporaryDirectory() as td:
            py_dir = Path(td) / "py"
            for site_rel, repo_rel in stage_web.PORT_PY.items():
                dst = py_dir / site_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO / repo_rel, dst)
            for site_rel, rad_rel in stage_web.RADICAL_PY.items():
                dst = py_dir / site_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(RADICAL / rad_rel, dst)

            code = (
                f"import sys; sys.path.insert(0, {str(py_dir)!r}); "
                "import builder, texture_build, rules, texture_codecs, mrb_livearea, mrb_trophies, subst, livearea, trp, cg_jobs; "
                "builder.setup(stand_ins=True); "
                f"sys.path.insert(0, {str(py_dir / 'convert')!r}); "
                "import cil_layouts, first_use_hints, stage, scripts, values, migrate, layouts, inventory, sfile, shaderlab; "
                "assert (stage.HERE / 'defaults.json').is_file(); "
                "print('OK')"
            )
            r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
            self.assertEqual(r.stdout.strip(), "OK")

    def test_verify_install_and_builder_inspect(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            (game / builder.DATA_DIR / "Managed").mkdir(parents=True)
            files = {
                "Mother Russia Bleeds.exe": b"exe-bytes",
                f"{builder.DATA_DIR}/globalgamemanagers": b"ggm-bytes",
                f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll": b"asm-bytes",
            }
            for rel, data in files.items():
                (game / rel).write_bytes(data)
            builds_doc = {
                "format": 1,
                "steam_app_id": 361300,
                "key_files": [f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll"],
                "builds": [{"name": "Steam build 999", "files": {k: sha256_bytes(v) for k, v in files.items()}}],
            }
            builds_path = root / "steam-builds.json"
            builds_path.write_text(json.dumps(builds_doc), encoding="utf-8")

            self.assertEqual(stage_web.verify_install(game, builds_doc), "Steam build 999")
            self.assertEqual(builder.inspect(game, builds_path, "Steam build 999"), {"ok": True, "build": "Steam build 999"})

            bad_site = builder.inspect(game, builds_path, "Steam build 000")
            self.assertFalse(bad_site["ok"])

            (game / f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll").write_bytes(b"tampered")
            with self.assertRaises(SystemExit):
                stage_web.verify_install(game, builds_doc)
            bad_copy = builder.inspect(game, builds_path, "Steam build 999")
            self.assertFalse(bad_copy["ok"])
            self.assertIn("Assembly-CSharp.dll differs", bad_copy["error"])

    def test_store_images_and_make_livearea(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hero = make_png_bytes((1920, 640), (140, 20, 24))
            logo = make_png_bytes((320, 120), (240, 220, 60))
            capsule = make_png_bytes((616, 353), (80, 10, 14))
            store_dir = root / "store-in"
            store_dir.mkdir()
            (store_dir / "hero.jpg").write_bytes(hero)
            (store_dir / "logo_2x.png").write_bytes(logo)
            (store_dir / "capsule.jpg").write_bytes(capsule)

            cfg = json.loads((REPO / "radical" / "livearea.json").read_text(encoding="utf-8"))
            cfg["sources"] = {
                "hero.jpg": ["library_hero.jpg", sha256_bytes(hero)],
                "logo_2x.png": ["logo_2x.png", sha256_bytes(logo)],
                "capsule.jpg": ["capsule_616x353.jpg", sha256_bytes(capsule)],
            }
            cfg["kmeans"] = 1
            cfg_path = root / "livearea.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

            art = stage_web.store_images(cfg_path, from_dir=store_dir)
            self.assertEqual(set(art), {"hero.jpg", "logo_2x.png", "capsule.jpg"})

            # Populate base/ and run builder.make_livearea()
            base = root / "base"
            (base / "store").mkdir(parents=True)
            (base / "livearea.json").write_bytes(cfg_path.read_bytes())
            for name, blob in art.items():
                (base / "store" / name).write_bytes(blob)

            out = root / "out"
            entries = builder.make_livearea(base, out, log=lambda *_: None)
            vpk_names = {e[0] for e in entries}
            self.assertEqual(vpk_names, {
                "sce_sys/icon0.png",
                "sce_sys/pic0.png",
                "sce_sys/livearea/contents/bg0.png",
                "sce_sys/livearea/contents/startup.png",
                "sce_sys/livearea/contents/template.xml",
            })
            for _vpk_name, kind, path in entries:
                self.assertEqual(kind, "out")
                self.assertTrue(Path(path).is_file())

            # Tampered store image must fail closed.
            (base / "store" / "hero.jpg").write_bytes(hero + b"x")
            with self.assertRaises(builder.Refused):
                builder.make_livearea(base, out, log=lambda *_: None)

            # Tampered store input to stage_web.store_images() must raise StoreImagesChanged.
            (store_dir / "hero.jpg").write_bytes(hero + b"x")
            with self.assertRaises(stage_web.StoreImagesChanged):
                stage_web.store_images(cfg_path, from_dir=store_dir)

    def test_trophies_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "base"
            out = Path(td) / "out"
            meta_bytes, zip_bytes = stage_web.trophy_assets(base, offline=True)
            self.assertTrue(len(meta_bytes) > 100)
            self.assertTrue(len(zip_bytes) > 100)

            entries = builder.make_trophies(base, out, log=lambda *_: None)
            self.assertEqual(len(entries), 1)
            vpk_name, kind, trp_path = entries[0]
            self.assertEqual(vpk_name, f"sce_sys/trophy/{mrb_trophies.NP_COMM_ID}/TROPHY.TRP")
            self.assertEqual(kind, "out")
            trp_bytes = Path(trp_path).read_bytes()
            parsed = trp.unpack_trp(trp_bytes)
            names = set(parsed.keys()) if isinstance(parsed, dict) else {name for name, _ in parsed}
            self.assertIn("TROPCONF.SFM", names)
            self.assertIn("TROP.SFM", names)
            self.assertIn("ICON0.PNG", names)
            self.assertIn("TROP000.PNG", names)
            self.assertIn("TROP033.PNG", names)

    def test_encrypt_base_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            managed = game / builder.DATA_DIR / "Managed"
            managed.mkdir(parents=True)
            key_rel = f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll"
            (game / key_rel).write_bytes(b"fake-managed-assembly-bytes")
            builds_path = root / "steam-builds.json"
            builds_path.write_text(json.dumps({
                "format": 1,
                "steam_app_id": 361300,
                "key_files": [key_rel],
                "builds": [{"name": "Steam build 1", "files": {key_rel: sha256_bytes(b"fake-managed-assembly-bytes")}}],
            }), encoding="utf-8")

            base = root / "base"
            base.mkdir()
            plain_files = {
                "eboot.bin": b"ELF-fake",
                "shader-cache.bin": b"GXP-cache",
                "Shader-Cache.extra.bin": b"GXP-extra",
                "param.sfo": b"PSF-plain",
                "builtin-cg.json": b'{"programs":[]}\n',
                "first-use-hints.json": b'{"format":1}\n',
                "steam-builds.json": builds_path.read_bytes(),
            }
            manifest = {"format": 1, "files": []}
            for rel, data in plain_files.items():
                (base / rel).write_bytes(data)
                manifest["files"].append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})

            encrypted = stage_web.encrypt_base(base, manifest, game, base_crypto, builds_path=builds_path)
            self.assertEqual(manifest["format"], 2)
            self.assertIn("eboot.bin", encrypted)
            self.assertIn("Shader-Cache.extra.bin", encrypted)
            self.assertNotIn("param.sfo", encrypted)
            self.assertNotIn("builtin-cg.json", encrypted)
            self.assertNotIn("first-use-hints.json", encrypted)
            self.assertTrue((base / "param.sfo").is_file())
            for rel in encrypted:
                self.assertFalse((base / rel).exists(), f"plaintext {rel} survived encryption")

            master, _ = base_crypto.derive_key_from_files(game, [key_rel])
            for rel in encrypted:
                dec = base_crypto.decrypt_base_file(base, manifest, rel, master)
                self.assertEqual(dec, plain_files[rel])


class TestJsModules(unittest.TestCase):
    def test_node_syntax_and_vpk_manifest_validation(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js_files = [str(REPO / "web" / f) for f in ("app.js", "install.js", "worker.js", "pyrun.js", "vpk.js", "dxt.js")]
        for f in js_files:
            r = subprocess.run([node, "--check", f], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, f"{f}: {r.stderr}")

        vpk_url = (REPO / "web" / "vpk.js").as_uri()
        script = f"""
import assert from 'node:assert/strict';
import {{ readBaseManifest, writeVpk }} from {json.dumps(vpk_url)};

function encEntry(path, ch = '1') {{
  return {{
    path,
    size: 10,
    sha256: ch.repeat(64),
    encrypted: {{ path: path + '.enc', size: 38, sha256: 'e'.repeat(64), nonce: '00'.repeat(12) }},
  }};
}}

function validManifest() {{
  return {{
    format: 2,
    aot_backend: 'dn2cpp',
    layout: 'app0',
    title_id: 'MRBR00001',
    build: 'Steam build 1390163',
    player_build: 'player deadbeef',
    provenance: {{ vpk_sha256: 'a'.repeat(64), radical_sources: 'b'.repeat(64) }},
    encryption: {{ kdf: 'sha256', key_files: ['Mother Russia Bleeds_Data/Managed/Assembly-CSharp.dll'], check: {{}} }},
    files: [
      encEntry('eboot.bin', '1'),
      {{ path: 'param.sfo', size: 10, sha256: 'a'.repeat(64) }},
      {{ path: 'radical-game.txt', size: 10, sha256: 'b'.repeat(64) }},
      {{ path: 'cg/cg-programs.txt', size: 10, sha256: 'c'.repeat(64) }},
      {{ path: 'builtin-cg.json', size: 10, sha256: 'e'.repeat(64) }},
      {{ path: 'first-use-hints.json', size: 10, sha256: 'f'.repeat(64) }},
      {{ path: 'typetrees/6000.3.23f1.bin', size: 10, sha256: 'd'.repeat(64) }},
    ],
  }};
}}

const ok = readBaseManifest(validManifest());
assert.equal(ok.titleId, 'MRBR00001');
assert.equal(ok.vpkEntries.length, 5);

// Reject unencrypted eboot.bin or local shader-cache.bin
const mEb = validManifest();
delete mEb.files.find((f) => f.path === 'eboot.bin').encrypted;
assert.throws(() => readBaseManifest(mEb), /unencrypted/, 'accepted unencrypted eboot.bin');

const mSc = validManifest();
mSc.files.push({{ path: 'Shader-Cache.extra.bin', size: 10, sha256: '9'.repeat(64) }});
assert.throws(() => readBaseManifest(mSc), /unencrypted/);

// Reject missing builtin-cg.json or first-use-hints.json
for (const req of ['builtin-cg.json', 'first-use-hints.json']) {{
  const m = validManifest();
  m.files = m.files.filter((f) => f.path !== req);
  assert.throws(() => readBaseManifest(m), new RegExp(req.replace('.', '\\\\.')));
}}

// Reject obsolete game-derived entries (encrypted or plain) and unlisted plaintext entries
for (const legacy of ['plan.json', 'cg-jobs.bin', 'layouts-5.3.json', 'app.info', 'first-use.txt']) {{
  const m = validManifest();
  m.files.push({{ path: legacy, size: 10, sha256: '9'.repeat(64) }});
  assert.throws(() => readBaseManifest(m), /obsolete game-derived/);
}}
const mExtra = validManifest();
mExtra.files.push({{ path: 'random-leak.json', size: 10, sha256: '9'.repeat(64) }});
assert.throws(() => readBaseManifest(mExtra), /unlisted plaintext/);

// Reject duplicate case-folded manifest paths
const mDup = validManifest();
mDup.files.push({{ path: 'PARAM.SFO', size: 10, sha256: 'a'.repeat(64) }});
assert.throws(() => readBaseManifest(mDup), /duplicate/);

// Reject il2cpp_data/ in dn2cpp base
const m2 = validManifest();
m2.files.push({{ path: 'il2cpp_data/Metadata/global-metadata.dat', size: 1, sha256: '9'.repeat(64) }});
assert.throws(() => readBaseManifest(m2), /il2cpp_data/);

// Reject missing cg-programs.txt
const m3 = validManifest();
m3.files = m3.files.filter((f) => f.path !== 'cg/cg-programs.txt');
assert.throws(() => readBaseManifest(m3), /cg-programs\\.txt/);

// Reject missing typetrees/
const m4 = validManifest();
m4.files = m4.files.filter((f) => !f.path.startsWith('typetrees/'));
assert.throws(() => readBaseManifest(m4), /type-tree schema/);

// Reject non-format-2
const m5 = validManifest();
m5.format = 1;
assert.throws(() => readBaseManifest(m5), /incomplete or not encrypted/);

// Reject case-insensitive VPK entry collision across base + outputs + gameFiles in writeVpk
const fakeZip = {{ addBytes: async () => {{}}, addBlob: async () => {{}}, finish: async () => 0 }};
await assert.rejects(
  () => writeVpk(fakeZip, {{
    base: ok,
    readBase: async () => new Uint8Array(1),
    outputs: [['EBOOT.BIN', new Uint8Array(1)]],
    gameFiles: [],
  }}),
  /Duplicate VPK entry path/,
);
await assert.rejects(
  () => writeVpk(fakeZip, {{
    base: ok,
    readBase: async () => new Uint8Array(1),
    outputs: [['data/audio.resource', new Uint8Array(1)]],
    gameFiles: [['data/AUDIO.RESOURCE', {{ size: 1 }}]],
  }}),
  /Duplicate VPK entry path/,
);

console.log('JS_OK');
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
        self.assertEqual(r.stdout.strip(), "JS_OK")


class TestBaseBundleAndPages(unittest.TestCase):
    def _make_encrypted_base(self, root: Path, shader_files=(), pins=stage_web.STEAM_BUILDS_PATH) -> Path:
        base = root / "base"
        base.mkdir(parents=True, exist_ok=True)
        game = root / "steam"
        builds_doc = stage_web.load_builds(pins)
        build_name = builds_doc["builds"][-1]["name"]
        kfiles = stage_web.key_files(pins)
        for idx, rel in enumerate(kfiles):
            p = game / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(f"managed-dll-{idx}".encode("ascii"))

        manifest = {
            "format": 1,
            "title_id": "MRBR00001",
            "aot_backend": "dn2cpp",
            "layout": "app0",
            "build": build_name,
            "player_build": "player deadbeef1234",
            "provenance": {
                "vpk_sha256": "b" * 64,
                "radical_sources": "c" * 64,
            },
            "web": {"version": "v0.1.0-test", "stale_radical": False},
            "files": [],
        }

        def add_file(rel: str, data: bytes):
            p = base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            manifest["files"].append({
                "path": rel,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })

        for rel in stage_web.REQUIRED_ENCRYPTED_BASE_FILES:
            add_file(rel, f"secret-{rel}".encode("ascii"))
        for shader_file in shader_files:
            add_file(shader_file, b"shader-blob-bytes")

        # Build valid pre-decryption plaintext inputs (livearea.json + store/*, steam-builds.json, trophies.json + zip).
        store_blobs = {
            "capsule.jpg": b"fake-capsule-bytes",
            "hero.jpg": b"fake-hero-bytes",
            "logo_2x.png": b"fake-logo-bytes",
        }
        la_cfg = json.loads(stage_web.LIVEAREA_JSON.read_text(encoding="utf-8"))
        for name, blob in store_blobs.items():
            la_cfg["sources"][name][1] = hashlib.sha256(blob).hexdigest()
        trophies_json, trophy_icons_zip = stage_web.trophy_assets(
            root / "trophies-tmp", cache_dir=root / "trophies-empty-cache", offline=True,
        )

        plain_payloads = {
            "steam-builds.json": pins.read_bytes(),
            "livearea.json": (json.dumps(la_cfg) + "\n").encode("utf-8"),
            "trophies.json": trophies_json,
            "trophy_icons.zip": trophy_icons_zip,
            "builtin-cg.json": GENUINE_BUILTIN_CG_BYTES,
            "first-use-hints.json": (json.dumps({
                "format": 1,
                "kinds": ["tex", "obj", "var"],
                "flags": ["-", "L", "LP", "S"],
                "files": ["sharedassets0.assets"],
                "var_specs": [],
                "rows": [[0, 0, 0, 1, 2, 28, 152, -1]],
            }) + "\n").encode("utf-8"),
        }
        for rel in stage_web.REQUIRED_PLAIN_BASE_FILES:
            add_file(rel, plain_payloads.get(rel, f"plain-{rel}".encode("ascii")))
        for name, blob in sorted(store_blobs.items()):
            add_file(f"store/{name}", blob)

        stage_web.encrypt_base(base, manifest, game, base_crypto, pins)
        (base / "base-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return base

    def test_gog_bundle_requires_exact_store_pins(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pins = stage_web.GOG_BUILDS_PATH
            doc = stage_web.load_builds(pins)
            self.assertEqual(doc["game_id"], 1230154140)
            self.assertEqual(len(doc["builds"][-1]["files"]), 6)
            self.assertEqual(stage_web.key_files(pins), stage_web.key_files())
            bundle, dest = root / "gog.tar.gz", root / "dest"
            stage_web.pack_base_bundle(self._make_encrypted_base(root, pins=pins), bundle)
            for store in ("steam", "other"):
                with self.assertRaises(ValueError):
                    stage_web.verify_and_extract_base_bundle(bundle, dest, store=store)
            stage_web.verify_and_extract_base_bundle(bundle, dest, store="gog")
            for case in ("fewer_keys", "duplicate_name"):
                changed = stage_web.load_builds(pins)
                if case == "fewer_keys":
                    changed["key_files"] = [stage_web.ASSEMBLY]
                else:
                    changed["builds"].insert(0, dict(changed["builds"][0]))
                alternate = root / "alternate.json"
                alternate.write_text(json.dumps(changed), encoding="utf-8")
                stage_web.pack_base_bundle(self._make_encrypted_base(root / case, pins=alternate), bundle)
                with self.assertRaisesRegex(ValueError, "exact file pins"):
                    stage_web.verify_and_extract_base_bundle(bundle, dest, store="gog")
                self.assertEqual(stage_web.load_builds(dest / "steam-builds.json"), doc)

    def test_pack_verify_and_extract_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = self._make_encrypted_base(root)
            bundle = root / "out" / "mrb-web-base.tar.gz"
            info1 = stage_web.pack_base_bundle(base, bundle)
            digest1 = info1["sha256"]
            self.assertTrue(bundle.is_file())
            sha_file = Path(info1["sha256_file"])
            self.assertTrue(sha_file.is_file())

            # Packing twice produces byte-identical archives (deterministic mtime/order).
            bundle2 = root / "out" / "mrb-web-base-2.tar.gz"
            info2 = stage_web.pack_base_bundle(base, bundle2)
            self.assertEqual(digest1, info2["sha256"])

            # Verify and extract with .sha256 sidecar.
            dest = root / "site" / "web" / "base"
            with self.assertRaisesRegex(ValueError, "expected GOG"):
                stage_web.verify_and_extract_base_bundle(bundle, dest, sha256_file=sha_file, store="gog")
            self.assertFalse(dest.exists())
            manifest = stage_web.verify_and_extract_base_bundle(bundle, dest, sha256_file=sha_file, store="steam")
            self.assertEqual(manifest["title_id"], "MRBR00001")
            self.assertEqual(manifest["aot_backend"], "dn2cpp")
            self.assertTrue((dest / "eboot.bin.enc").is_file())
            self.assertFalse((dest / "eboot.bin").exists())

            # Browser web/vpk.js readBaseManifest must accept the same manifest.
            node = shutil.which("node")
            if node:
                vpk_url = (REPO / "web" / "vpk.js").as_uri()
                manifest_json = json.dumps(manifest)
                script = (
                    f"import {{ readBaseManifest }} from {json.dumps(vpk_url)};\n"
                    f"const out = readBaseManifest({manifest_json});\n"
                    f"if (out.titleId !== 'MRBR00001' || out.build !== {json.dumps(manifest['build'])}) process.exit(2);\n"
                    f"console.log('VPK_JS_OK');\n"
                )
                r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
                self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
                self.assertEqual(r.stdout.strip(), "VPK_JS_OK")

            # Re-extracting over an existing staged base directory (has base-manifest.json) succeeds.
            stage_web.verify_and_extract_base_bundle(bundle, dest, sha256_file=sha_file)

            # Bad sidecar hash is rejected and leaves existing dest intact.
            bad_sha = root / "bad.sha256"
            bad_sha.write_text("0" * 64 + "  mrb-web-base.tar.gz\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                stage_web.verify_and_extract_base_bundle(bundle, dest, sha256_file=bad_sha)
            self.assertTrue((dest / "base-manifest.json").is_file())

    def test_first_launch_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = self._make_encrypted_base(root)
            bundle = root / "base.tar.gz"
            stage_web.pack_base_bundle(base, bundle)
            with tarfile.open(bundle, "r:gz") as archive:
                names = set(archive.getnames())
                self.assertIn("eboot.bin.enc", names)
                self.assertIn("builtin-cg.json", names)
                self.assertIn("first-use-hints.json", names)
                # Only eboot.bin is encrypted; zero non-eboot encrypted files in release bundles.
                self.assertEqual([n for n in names if n.endswith(".enc")], ["eboot.bin.enc"])

    def test_only_client_cg_jobs_can_be_released(self):
        for shaders in (("shader-cache.bin",), ("shader-cache/example.gxp",)):
            with self.subTest(shaders=shaders), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                base = self._make_encrypted_base(root, shaders)
                stage_web.validate_base_dir(base)
                bundle = root / "base.tar.gz"
                with self.assertRaisesRegex(ValueError, "--first-launch-shaders"):
                    stage_web.pack_base_bundle(base, bundle)
                self.assertFalse(bundle.exists())

    def test_validate_base_rejects_unencrypted_extra_missing_and_il2cpp(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = self._make_encrypted_base(root)
            stage_web.validate_base_dir(base)

            # Extra unmanifested file on disk is rejected.
            extra = base / "stray.txt"
            extra.write_bytes(b"oops")
            with self.assertRaisesRegex(ValueError, "unexpected files"):
                stage_web.validate_base_dir(base)
            extra.unlink()

            mpath = base / "base-manifest.json"
            orig = mpath.read_text(encoding="utf-8")

            # Unlisted plaintext file outside the allowlist (e.g. extra layouts-*.json) is rejected.
            m = json.loads(orig)
            extra_layout = base / "layouts-99.json"
            extra_layout.write_bytes(b"{}")
            m["files"].append({"path": "layouts-99.json", "size": 2, "sha256": hashlib.sha256(b"{}").hexdigest()})
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be encrypted"):
                stage_web.validate_base_dir(base)
            extra_layout.unlink()

            # Missing build or provenance is rejected (matches web/vpk.js).
            m = json.loads(orig)
            del m["provenance"]
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "provenance"):
                stage_web.validate_base_dir(base)

            m = json.loads(orig)
            del m["build"]
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "build"):
                stage_web.validate_base_dir(base)

            # Wrong-case required filename (Param.sfo instead of param.sfo) is rejected.
            m = json.loads(orig)
            for e in m["files"]:
                if e["path"] == "param.sfo":
                    e["path"] = "Param.sfo"
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be encrypted|missing required base files"):
                stage_web.validate_base_dir(base)

            # Unencrypted Shader-Cache variant in manifest is rejected.
            m = json.loads(orig)
            sc = base / "Shader-Cache.extra.bin"
            sc.write_bytes(b"plain")
            m["files"].append({"path": "Shader-Cache.extra.bin", "size": 5, "sha256": hashlib.sha256(b"plain").hexdigest()})
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be encrypted"):
                stage_web.validate_base_dir(base)
            sc.unlink()

            # Unencrypted eboot.bin is rejected.
            m = json.loads(orig)
            for e in m["files"]:
                if e["path"] == "eboot.bin":
                    del e["encrypted"]
            (base / "eboot.bin").write_bytes(b"x" * next(e["size"] for e in m["files"] if e["path"] == "eboot.bin"))
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be encrypted"):
                stage_web.validate_base_dir(base)
            (base / "eboot.bin").unlink()

            # Non-RWEB .enc payload with matching sha256 is rejected.
            m = json.loads(orig)
            eboot_enc = base / "eboot.bin.enc"
            saved_eboot_enc = eboot_enc.read_bytes()
            fake_enc = b"NOTRWEB!" + b"\x00" * (len(saved_eboot_enc) - 8)
            eboot_enc.write_bytes(fake_enc)
            for e in m["files"]:
                if e["path"] == "eboot.bin":
                    e["encrypted"]["size"] = len(fake_enc)
                    e["encrypted"]["sha256"] = hashlib.sha256(fake_enc).hexdigest()
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "RWEB"):
                stage_web.validate_base_dir(base)
            eboot_enc.write_bytes(saved_eboot_enc)

            # il2cpp_data/ entry is rejected.
            m = json.loads(orig)
            m["files"].append({"path": "il2cpp_data/Metadata/global-metadata.dat", "size": 1, "sha256": "a" * 64})
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "il2cpp_data"):
                stage_web.validate_base_dir(base)

            # Missing required LiveArea store artwork is rejected.
            m = json.loads(orig)
            m["files"] = [e for e in m["files"] if e["path"] != "store/hero.jpg"]
            hero = base / "store" / "hero.jpg"
            saved_hero = hero.read_bytes()
            hero.unlink()
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "LiveArea store images"):
                stage_web.validate_base_dir(base)
            hero.write_bytes(saved_hero)

            # Reordered encryption.key_files is rejected (browser derives key in manifest order).
            m = json.loads(orig)
            m["encryption"]["key_files"] = list(reversed(m["encryption"]["key_files"]))
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "key_files"):
                stage_web.validate_base_dir(base)

            # Invalid trophies.json (rejected by mrb_trophies.build_trp_from_web_base) is rejected.
            m = json.loads(orig)
            tpath = base / "trophies.json"
            saved_trophies = tpath.read_bytes()
            bad_trophies = json.dumps({
                "np_comm_id": "MRBR00001_00",
                "trophies": [{"id": 0, "ttype": "P", "name": "Platinum", "detail": "Only plat"}],
            }).encode("utf-8")
            tpath.write_bytes(bad_trophies)
            for e in m["files"]:
                if e["path"] == "trophies.json":
                    e["size"] = len(bad_trophies)
                    e["sha256"] = hashlib.sha256(bad_trophies).hexdigest()
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid trophy assets"):
                stage_web.validate_base_dir(base)
            tpath.write_bytes(saved_trophies)

            # Stale Radical base is rejected by default (release validation) but allowed when opt-in.
            m = json.loads(orig)
            m["web"] = {"version": "test", "stale_radical": True}
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stale Radical"):
                stage_web.validate_base_dir(base)
            stage_web.validate_base_dir(base, allow_stale_radical=True)

            # Malformed builtin-cg.json (missing cache_schema etc.) is rejected by Radical's load_builtin_cg().
            m = json.loads(orig)
            bcg_path = base / "builtin-cg.json"
            saved_bcg = bcg_path.read_bytes()
            bad_bcg = json.dumps({"format": 1, "programs": [{"shader": "Sprites/Default"}]}).encode("utf-8")
            bcg_path.write_bytes(bad_bcg)
            for e in m["files"]:
                if e["path"] == "builtin-cg.json":
                    e["size"] = len(bad_bcg)
                    e["sha256"] = hashlib.sha256(bad_bcg).hexdigest()
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid builtin-cg.json"):
                stage_web.validate_base_dir(base)
            bcg_path.write_bytes(saved_bcg)

            # Obsolete encrypted entry (e.g. plan.json.enc) is rejected in both validate_base_dir and release packing.
            m = json.loads(orig)
            plan_enc = base / "plan.json.enc"
            plan_enc.write_bytes(saved_eboot_enc)
            eboot_entry = next(e for e in m["files"] if e["path"] == "eboot.bin")
            m["files"].append({
                "path": "plan.json",
                "size": eboot_entry["size"],
                "sha256": eboot_entry["sha256"],
                "encrypted": dict(eboot_entry["encrypted"], path="plan.json.enc"),
            })
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected encrypted entry"):
                stage_web.validate_base_dir(base)
            with self.assertRaisesRegex(ValueError, "unexpected encrypted entry"):
                stage_web.pack_base_bundle(base, root / "bad-plan.tar.gz")
            plan_enc.unlink()

            # Corrupted ciphertext byte is rejected.
            mpath.write_text(orig, encoding="utf-8")
            eboot_enc.write_bytes(bytes([saved_eboot_enc[0] ^ 0xFF]) + saved_eboot_enc[1:])
            with self.assertRaisesRegex(ValueError, "sha256"):
                stage_web.validate_base_dir(base)

    def test_verify_bundle_rejects_traversal_symlink_and_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "dest"

            def make_tar(path: Path, members):
                with open(path, "wb") as raw_fh:
                    with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz:
                        with tarfile.open(fileobj=gz, mode="w") as tf:
                            for info, data in members:
                                tf.addfile(info, io.BytesIO(data) if data is not None else None)

            # Path traversal
            t_trav = root / "trav.tar.gz"
            info = tarfile.TarInfo(name="../escape.txt")
            info.size = 3
            make_tar(t_trav, [(info, b"bad")])
            with self.assertRaisesRegex(ValueError, "unsafe archive member"):
                stage_web.verify_and_extract_base_bundle(t_trav, dest)

            # Symlink member
            t_sym = root / "sym.tar.gz"
            sinfo = tarfile.TarInfo(name="link.txt")
            sinfo.type = tarfile.SYMTYPE
            sinfo.linkname = "base-manifest.json"
            make_tar(t_sym, [(sinfo, None)])
            with self.assertRaisesRegex(ValueError, "non-regular archive member"):
                stage_web.verify_and_extract_base_bundle(t_sym, dest)

            # Case-folded duplicate archive members
            t_dup = root / "dup.tar.gz"
            i1 = tarfile.TarInfo(name="param.sfo")
            i1.size = 1
            i2 = tarfile.TarInfo(name="PARAM.SFO")
            i2.size = 1
            make_tar(t_dup, [(i1, b"a"), (i2, b"b")])
            with self.assertRaisesRegex(ValueError, "duplicate archive member"):
                stage_web.verify_and_extract_base_bundle(t_dup, dest)

    def test_destination_safeguards_and_cli_stale_bundle_refusal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = self._make_encrypted_base(root)
            bundle = root / "mrb-web-base.tar.gz"
            stage_web.pack_base_bundle(base, bundle)

            # Protected directories (cwd / repo root) must be refused.
            with self.assertRaisesRegex(ValueError, "protected directory"):
                stage_web.assemble_site(Path("."), radical_root=RADICAL)
            with self.assertRaisesRegex(ValueError, "protected directory"):
                stage_web.assemble_site(REPO, radical_root=RADICAL)
            with self.assertRaisesRegex(ValueError, "protected directory"):
                stage_web.verify_and_extract_base_bundle(bundle, Path("."))

            # Arbitrary non-empty directory without site/base markers must be refused and preserved.
            unrelated = root / "important-user-data"
            unrelated.mkdir()
            sentinel = unrelated / "keep.txt"
            sentinel.write_text("do not delete", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "without expected markers"):
                stage_web.assemble_site(unrelated, radical_root=RADICAL)
            with self.assertRaisesRegex(ValueError, "without expected markers"):
                stage_web.verify_and_extract_base_bundle(bundle, unrelated)
            self.assertTrue(sentinel.is_file())

            # Parent Windows junction or symlink redirecting to a staged directory must be refused.
            real_parent = root / "real-parent"
            real_site = real_parent / "site"
            stage_web.assemble_site(real_site, radical_root=RADICAL)
            link_parent = root / "link-parent"
            created_link = False
            if os.name == "nt":
                r = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link_parent), str(real_parent)],
                    capture_output=True, text=True, check=False,
                )
                created_link = r.returncode == 0
            else:
                link_parent.symlink_to(real_parent, target_is_directory=True)
                created_link = True
            self.assertTrue(created_link, "failed to create parent directory link/junction for safeguard test")
            try:
                with self.assertRaisesRegex(ValueError, "symlink or reparse point"):
                    stage_web.assemble_site(link_parent / "site", radical_root=RADICAL)
                with self.assertRaisesRegex(ValueError, "symlink or reparse point"):
                    stage_web.verify_and_extract_base_bundle(bundle, link_parent / "base")
            finally:
                if link_parent.exists() or link_parent.is_symlink():
                    os.rmdir(link_parent) if os.name == "nt" else link_parent.unlink()

            # --bundle with --allow-stale-radical must fail immediately before staging touches disk.
            with self.assertRaises(SystemExit) as cm:
                stage_web.main([
                    "--staged", str(root / "nonexistent-staged"),
                    "--bundle", str(root / "out.tar.gz"),
                    "--allow-stale-radical",
                ])
            self.assertIn("allow-stale-radical", str(cm.exception))

    def test_assemble_site_creates_clean_ui_without_base(self):
        with tempfile.TemporaryDirectory() as td:
            site = Path(td) / "site"
            stage_web.assemble_site(site, radical_root=RADICAL)
            self.assertTrue((site / "index.html").is_file())
            self.assertTrue((site / ".nojekyll").is_file())
            self.assertTrue((site / "web" / "index.html").is_file())
            self.assertTrue((site / "web" / "base_crypto.js").is_file())
            self.assertTrue((site / "web" / "py" / "packages.zip").is_file())
            self.assertTrue((site / "web" / "py" / "files.json").is_file())
            self.assertFalse((site / "web" / "base").exists())
            self.assertTrue((site / "web" / "install.js").is_file())
            routes = json.loads((site / "web" / "builds.json").read_text())
            self.assertEqual(len(routes), 2)
            for pins, folder in [(stage_web.STEAM_BUILDS_PATH, "base"), (stage_web.GOG_BUILDS_PATH, "base-gog")]:
                build = stage_web.load_builds(pins)["builds"][-1]
                self.assertEqual(routes[build["files"][stage_web.ASSEMBLY]], folder)
            # Re-assembling over an already-assembled site directory succeeds cleanly.
            stage_web.assemble_site(site, radical_root=RADICAL)
            self.assertTrue((site / "web" / "index.html").is_file())


if __name__ == "__main__":
    unittest.main()
