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

import builder  # noqa: E402
import export_base  # noqa: E402
import export_builtin_cg  # noqa: E402
import livearea  # noqa: E402
import mrb_livearea  # noqa: E402
import mrb_trophies  # noqa: E402
import stage_web  # noqa: E402
import web_site  # noqa: E402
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
    def test_steam_and_gog_builds_schema_and_aot_toolchain_pin(self):
        doc = stage_web.load_builds()
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["app_id"], 361300)
        newest = doc["builds"][-1]
        self.assertTrue(newest["name"].startswith("Steam build "))
        for rel, sha in newest["files"].items():
            self.assertEqual(len(sha), 64, rel)
            int(sha, 16)
        self.assertIn(stage_web.ASSEMBLY, newest["files"])

        gog = stage_web.load_builds(stage_web.GOG_BUILDS_PATH)
        self.assertEqual(gog["game_id"], 1230154140)
        self.assertIn(stage_web.ASSEMBLY, gog["builds"][-1]["files"])

        combined = stage_web.combined_builds_doc()
        self.assertEqual(len(combined["builds"]), 2)

        tc = stage_web.load_aot_toolchain_pin()
        self.assertEqual(tc["repo"], "xob0t/radical")
        self.assertEqual(tc["sdk_variant"], "2d")
        self.assertIn("llvm.wasm.gz", tc["artifacts"])
        self.assertIn("sdk.tar.gz", tc["artifacts"])
        self.assertIn("bcl-win-11.tar.gz", tc["artifacts"])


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
import {{ encodeBlocks }} from {json.dumps((RADICAL / "tools/web-builder/dxt.js").as_uri())};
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

    def test_strided_rgba_matches_packed_bytes(self):
        pixels = np.random.default_rng(42).integers(0, 256, (8, 24, 4), dtype=np.uint8)
        for view in (pixels[:, ::2], memoryview(pixels[::-1])):
            h, w = view.shape[:2]
            for compress in (texture_codecs.compress_bc1, texture_codecs.compress_bc3):
                with self.subTest(strides=view.strides, codec=compress.__name__):
                    self.assertEqual(compress(view, w, h), compress(view.tobytes(), w, h))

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

    def test_worker_batches_reuse_the_verified_inventory_and_preserve_source_order(self):
        entries = [{"path": path, "source_size": size} for path, size in
                   (("level0", 1), ("level1", 3), ("assets", 1))]
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "assets.resS").write_bytes(bytes(280))
            inputs = builder.BuildInputs(0, data, data, data, "test", "build", b"", b"", entries, {})
            batches = json.loads(builder.worker_batches(inputs, 2))
            self.assertEqual(batches, [[entries[2]], entries[:2]])
            self.assertEqual(inputs.prepared["expected_parts"], [0, 1])
            self.assertEqual(json.loads(builder.worker_batches(inputs, 4))[-1], [])
            self.assertEqual(inputs.prepared["expected_parts"], [0, 1, 2])

    def test_early_hints_require_every_converted_file_and_precede_shader_jobs(self):
        from unittest.mock import patch

        events = []
        hints = {"engine_classes": "classes", "persistent_calls": "calls"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(builder, "make_aot_hints", return_value=hints) as scan, \
                patch.object(builder, "make_cg_jobs", side_effect=lambda *args: events.append("shaders") or ([], 0)):
            out = Path(tmp)
            inputs = builder.BuildInputs(0, out, out, out, "test", "build", b"", b"", [{"path": "level0"}], {})
            with self.assertRaisesRegex(builder.Refused, "missing converted file"):
                builder.prepare_converted(inputs, out, print, self.fail)
            scan.assert_not_called()
            (out / "data").mkdir()
            (out / "data" / "level0").touch()
            builder.prepare_converted(inputs, out, print, lambda ec, pc: events.append((ec, pc)))
            self.assertEqual(events, [("classes", "calls"), "shaders"])
            self.assertEqual(inputs.prepared, {"hints": hints, "cg": ([], 0)})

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
                {"format": 1, "builds": [{"name": "Steam build 1", "files": {}}]},
                # Assembly-CSharp.dll missing from files
                {"format": 1, "builds": [{"name": "Steam build 1", "files": {"Mother Russia Bleeds.exe": "a" * 64}}]},
                # Malformed SHA-256
                {"format": 1, "builds": [{"name": "Steam build 1", "files": {key_rel: "not-hex"}}]},
                # Empty builds list
                {"format": 1, "builds": []},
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

            # Unified builds.json (site_build=None) matches the matching store build by Assembly-CSharp.dll sha256,
            # and fails closed when any required AOT Managed DLL (e.g. Rewired_Windows_Lib.dll) is missing.
            good = root / "unified-builds.json"
            asm_sha = sha256_bytes(b"asm")
            good.write_text(json.dumps({
                "format": 1,
                "builds": [
                    {"name": "Steam build 1", "files": {key_rel: "0" * 64}},
                    {"name": "GOG build 2", "files": {key_rel: asm_sha}},
                ],
            }), encoding="utf-8")
            missing_verdict = builder.inspect(game, good)
            self.assertFalse(missing_verdict["ok"])
            self.assertIn("is missing", missing_verdict["error"])
            for dll in ("Assembly-CSharp-firstpass.dll", "Rewired_Core.dll", "Rewired_Windows_Lib.dll", "UnityEngine.UI.dll"):
                (game / builder.DATA_DIR / "Managed" / dll).write_bytes(b"dll")
            verdict = builder.inspect(game, good)
            self.assertEqual(verdict, {"ok": True, "build": "GOG build 2"})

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
        for name in (*web_site.RADICAL_JS, "py_runtime.js", "dxt.js"):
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
                "import etcpak, texture2ddecoder, texture_fallback; "
                "assert texture2ddecoder.unpack_unity_crunch is texture_fallback.unpack_unity_crunch; "
                "assert len(etcpak.compress_bc1(bytes(64), 4, 4)) == 8; "
                "assert len(etcpak.compress_bc3(bytes(64), 4, 4)) == 16; "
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
                f"{builder.DATA_DIR}/Managed/Assembly-CSharp-firstpass.dll": b"fp-bytes",
                f"{builder.DATA_DIR}/Managed/Rewired_Core.dll": b"rc-bytes",
                f"{builder.DATA_DIR}/Managed/Rewired_Windows_Lib.dll": b"rw-bytes",
                f"{builder.DATA_DIR}/Managed/UnityEngine.UI.dll": b"ui-bytes",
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

    def test_pack_aot_sources_and_unity_bundle_are_deterministic_and_js_readable(self):
        b1 = stage_web.pack_mrb_aot_sources(REPO)
        b2 = stage_web.pack_mrb_aot_sources(REPO)
        self.assertEqual(b1, b2)
        with tarfile.open(fileobj=io.BytesIO(b1), mode="r:gz") as tf:
            names = set(tf.getnames())
            self.assertIn("tables/retarget.json", names)
            self.assertIn("tables/retarget-u2.json", names)
            self.assertTrue(any(n.startswith("upgrade-compat/") and n.endswith(".cs") for n in names))
            self.assertTrue(any(n.startswith("diag/") and n.endswith(".cs") for n in names))
            self.assertTrue(any(n.startswith("compat/") and n.endswith(".cs") for n in names))

        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "unity-runtime"
            (rt / "Managed").mkdir(parents=True)
            (rt / "netstandard").mkdir(parents=True)
            for name in stage_web.UNITY_6000_MODULES:
                (rt / "Managed" / name).write_bytes(f"u6-{name}".encode("ascii"))
            for name in stage_web.NETSTANDARD_FACADES:
                (rt / "netstandard" / name).write_bytes(f"ns-{name}".encode("ascii"))
            u1 = stage_web.pack_unity_6000_bundle(rt)
            u2 = stage_web.pack_unity_6000_bundle(rt)
            self.assertEqual(u1, u2)
            node = shutil.which("node")
            if node:
                aot_tar_url = (RADICAL / "tools" / "web-builder" / "aot_tar.js").as_uri()
                src_path = Path(td) / "sources.tar.gz"
                src_path.write_bytes(b1)
                script = (
                    f"import fs from 'node:fs';\n"
                    f"import {{ unpackTarGz }} from {json.dumps(aot_tar_url)};\n"
                    f"const m = await unpackTarGz(new Uint8Array(fs.readFileSync({json.dumps(str(src_path))})));\n"
                    f"if (!m.has('tables/retarget.json') || !m.has('tables/retarget-u2.json')) process.exit(2);\n"
                    f"console.log('TAR_JS_OK');\n"
                )
                r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
                self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
                self.assertEqual(r.stdout.strip(), "TAR_JS_OK")


class TestJsModules(unittest.TestCase):
    def test_node_syntax_and_vpk_manifest_validation(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js_files = [
            *(str(REPO / "web" / f) for f in ("app.js", "install.js", "worker.js", "aot_mrb_worker.js", "pyrun.js", "vpk.js")),
            str(RADICAL / "tools/web-builder/dxt.js"),
            str(REPO / "tools" / "web-aot" / "mrb_aot_wasm.mjs"),
        ]
        for f in js_files:
            r = subprocess.run([node, "--check", f], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, f"{f}: {r.stderr}")

        vpk_url = (REPO / "web" / "vpk.js").as_uri()
        script = f"""
import assert from 'node:assert/strict';
import {{ readBaseManifest, parseDeclaredCgFiles }} from {json.dumps(vpk_url)};
import {{ writeGamePackage }} from {json.dumps((RADICAL / 'tools/web-builder/browser_build.js').as_uri())};
const writeVpk = (target, args) => writeGamePackage(target, {{ ...args, parseCg: parseDeclaredCgFiles }});

function entry(path, ch = 'a') {{
  return {{ path, size: 10, sha256: ch.repeat(64) }};
}}

function validManifest() {{
  return {{
    format: 3,
    aot_mode: 'browser',
    aot_backend: 'dn2cpp',
    layout: 'app0',
    title_id: 'MRBR00001',
    provenance: {{ radical_sources: 'b'.repeat(64) }},
    aot_toolchain: {{
      repo: 'xob0t/radical',
      tag: 'aot-toolchain-v1',
      sdk_variant: '2d',
      llvm_uncompressed: {{ size: 100, sha256: 'c'.repeat(64) }},
    }},
    web: {{ version: 'v1.0.0-test' }},
    files: [
      entry('param.sfo'),
      entry('radical-game.txt'),
      entry('version.txt'),
      entry('builds.json'),
      entry('builtin-cg.json'),
      entry('first-use-hints.json'),
      entry('cg/cg-programs.txt'),
      entry('typetrees/6000.3.23f1.bin'),
      entry('livearea.json'),
      entry('trophies.json'),
      entry('trophy_icons.zip'),
      entry('store/capsule.jpg'),
      entry('aot/sources.tar.gz'),
      entry('aot/unity-6000.tar.gz'),
      entry('aot/bcl-win-11.tar.gz'),
      entry('aot/headers.tar.gz'),
      entry('aot/sdk.tar.gz'),
      entry('aot/llvm.wasm.gz'),
      entry('aot/vita-elf-create.wasm'),
      entry('aot/mrb-aot-wasm/_framework/dotnet.js'),
    ],
  }};
}}

const ok = readBaseManifest(validManifest());
assert.equal(ok.titleId, 'MRBR00001');
assert.equal(ok.vpkEntries.length, 4);

// Reject encrypted manifest or .enc file
const mEnc = validManifest();
mEnc.encryption = {{ cipher: 'AES-256-GCM' }};
assert.throws(() => readBaseManifest(mEnc), /must not declare encrypted/);

const mEncEntry = validManifest();
mEncEntry.files[0].encrypted = {{ path: 'param.sfo.enc', size: 20, sha256: 'e'.repeat(64) }};
assert.throws(() => readBaseManifest(mEncEntry), /must not contain encrypted entry/);

// Reject hosted eboot.bin or legacy game-derived files (top-level or nested under aot/cg/typetrees)
for (const bad of [
  'eboot.bin', 'eboot.bin.enc', 'plan.json', 'cg-jobs.bin', 'layouts-5.3.json', 'app.info', 'first-use.txt', 'shader-cache.bin',
  'aot/eboot.bin', 'aot/plan.json', 'cg/eboot.bin', 'typetrees/plan.json',
]) {{
  const m = validManifest();
  m.files.push(entry(bad, '9'));
  assert.throws(() => readBaseManifest(m), /forbidden game-derived/);
}}

// Reject arbitrary files under aot/, cg/, typetrees/, or non-js/wasm under _framework/
for (const unlisted of [
  'random-leak.json', 'aot/extra.bin', 'cg/extra.json', 'typetrees/other.bin',
  'aot/mrb-aot-wasm/_framework/sub/x.js', 'aot/mrb-aot-wasm/_framework/leak.json',
]) {{
  const m = validManifest();
  m.files.push(entry(unlisted, '9'));
  assert.throws(() => readBaseManifest(m), /unlisted path/);
}}

// Reject missing aot_toolchain.llvm_uncompressed
const mNoTc = validManifest();
delete mNoTc.aot_toolchain;
assert.throws(() => readBaseManifest(mNoTc), /llvm_uncompressed/);

// Reject duplicate case-folded manifest paths
const mDup = validManifest();
mDup.files.push(entry('PARAM.SFO', 'a'));
assert.throws(() => readBaseManifest(mDup), /duplicate/);

// Reject il2cpp_data/ in dn2cpp base
const mIl = validManifest();
mIl.files.push(entry('il2cpp_data/Metadata/global-metadata.dat', '9'));
assert.throws(() => readBaseManifest(mIl), /forbidden game-derived/);

// Reject missing required files
for (const req of ['builtin-cg.json', 'first-use-hints.json', 'aot/llvm.wasm.gz', 'aot/sdk.tar.gz', 'typetrees/6000.3.23f1.bin']) {{
  const m = validManifest();
  m.files = m.files.filter((f) => f.path !== req);
  assert.throws(() => readBaseManifest(m), /doesn't list required/);
}}

// Reject missing mrb-aot-wasm _framework
const mNoFw = validManifest();
mNoFw.files = mNoFw.files.filter((f) => !f.path.startsWith('aot/mrb-aot-wasm/'));
assert.throws(() => readBaseManifest(mNoFw), /mrb-aot-wasm/);

// Reject legacy format 2
const mFmt2 = validManifest();
mFmt2.format = 2;
assert.throws(() => readBaseManifest(mFmt2), /format 3/);

// writeVpk requires browser-compiled eboot.bin, validates cg/ against cg-programs.txt, and rejects collisions
let written = 0;
const target = {{ createWritable: async () => ({{
  async write(data) {{ written += data.byteLength; }}, async close() {{}}, async abort() {{}},
}}) }};
const validCgManifest = new TextEncoder().encode('radical-cg-programs 1\\n');
await assert.rejects(
  () => writeVpk(target, {{
    base: ok,
    readBase: async (rel) => rel === 'cg/cg-programs.txt' ? validCgManifest : new Uint8Array(1),
    outputs: [['data/level0', new Uint8Array(1)]],
    gameFiles: [],
  }}),
  /Missing VPK entry eboot\\.bin/,
);
await assert.rejects(
  () => writeVpk(target, {{
    base: ok,
    readBase: async (rel) => rel === 'cg/cg-programs.txt' ? validCgManifest : new Uint8Array(1),
    outputs: [['eboot.bin', new Uint8Array(1)], ['data/audio.resource', new Uint8Array(1)]],
    gameFiles: [['data/AUDIO.RESOURCE', {{ size: 1 }}]],
  }}),
  /Duplicate VPK entry path/,
);
// Undeclared cg/unused-test.cg must be rejected before entering the VPK
const mUnusedCg = validManifest();
mUnusedCg.files.push(entry('cg/unused-test.cg', '8'));
const baseUnusedCg = readBaseManifest(mUnusedCg);
await assert.rejects(
  () => writeVpk(target, {{
    base: baseUnusedCg,
    readBase: async (rel) => rel === 'cg/cg-programs.txt' ? validCgManifest : new Uint8Array(1),
    outputs: [['eboot.bin', new Uint8Array(4)]],
    gameFiles: [],
  }}),
  /undeclared shader file cg\\/unused-test\\.cg/,
);
const total = await writeVpk(target, {{
  base: ok,
  readBase: async (rel) => rel === 'cg/cg-programs.txt' ? validCgManifest : new Uint8Array(1),
  outputs: [['eboot.bin', new Uint8Array(4)], ['data/level0', new Uint8Array(2)]],
  gameFiles: [],
}});
assert.ok(total > 0);
assert.equal(total, written);

console.log('JS_OK');
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
        self.assertEqual(r.stdout.strip(), "JS_OK")

    def test_mrb_aot_wasm_loader_verified_js_and_resource_loader(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        site = Path(tmp.name)
        shutil.copy2(RADICAL / "tools/web-builder/dotnet_aot.mjs", site)
        shutil.copy2(REPO / "tools/web-aot/mrb_aot_wasm.mjs", site)
        loader_url = (site / "mrb_aot_wasm.mjs").as_uri()
        script = f"""
import assert from 'node:assert/strict';
import {{ loadMrbAotWasm }} from {json.dumps(loader_url)};

const fakeDotnetJs = `
const scriptUrl = import.meta.url;
export const dotnet = {{
  _loader: null,
  withModuleConfig() {{ return this; }},
  withResourceLoader(fn) {{ this._loader = fn; return this; }},
  async create() {{
    const baseDir = scriptUrl.slice(0, scriptUrl.lastIndexOf('/') + 1);
    const resolvedRuntime = new URL('dotnet.runtime.fake.js', baseDir).toString();
    const rtUrl = this._loader('dotnetjs', 'dotnet.runtime.fake.js', resolvedRuntime);
    assert.equal(typeof rtUrl, 'string', 'dotnetjs must return a synchronous URL string');
    const rtMod = await import(rtUrl);
    assert.equal(rtMod.tag, 'verified-runtime');
    const wasmResp = await this._loader('dotnetwasm', 'dotnet.native.wasm', new URL('dotnet.native.wasm', baseDir).toString());
    assert.ok(wasmResp instanceof Response, 'dotnetwasm must return Response');
    const wasmBytes = new Uint8Array(await wasmResp.arrayBuffer());
    assert.deepEqual(Array.from(wasmBytes), [0, 97, 115, 109]);
    // Unverified JS module must throw synchronously
    assert.throws(() => this._loader('dotnetjs', 'evil.js', 'https://example.invalid/_framework/evil.js'), /Unverified \\.NET JS module/);
    return {{
      Module: {{ FS: {{}} }},
      async getAssemblyExports(name) {{
        assert.equal(name, 'dn2cpp.dll');
        return {{ MrbAotExports: {{ RunFullMrbManagedPipeline: () => 0 }} }};
      }},
    }};
  }},
}};
`;
const fakeRuntimeJs = `export const tag = 'verified-runtime';\\nexport const selfUrl = import.meta.url;\\n`;
const enc = new TextEncoder();
const blobs = new Map([
  ['dotnet.js', enc.encode(fakeDotnetJs)],
  ['dotnet.runtime.fake.js', enc.encode(fakeRuntimeJs)],
  ['dotnet.native.wasm', new Uint8Array([0, 97, 115, 109])],
]);
const verified = [];
// Deliberately non-existent origin so any unverified network/FS import would fail.
const mrb = await loadMrbAotWasm('https://verified-only.invalid/base/aot/mrb-aot-wasm/_framework/', {{
  frameworkJsNames: ['dotnet.js', 'dotnet.runtime.fake.js'],
  verifyResource: async (name) => {{
    verified.push(name);
    const b = blobs.get(name);
    if (!b) throw new Error(`unexpected ${{name}}`);
    return b;
  }},
}});
assert.equal(typeof mrb.runPipeline, 'function');
assert.deepEqual(verified.sort(), ['dotnet.js', 'dotnet.native.wasm', 'dotnet.runtime.fake.js']);

// Tampered/failed verifyResource must reject before import
await assert.rejects(
  () => loadMrbAotWasm('https://verified-only.invalid/base/aot/mrb-aot-wasm/_framework/', {{
    frameworkJsNames: ['dotnet.js'],
    verifyResource: async () => {{ throw new Error('sha256 mismatch'); }},
  }}),
  /sha256 mismatch/,
);
console.log('LOADER_UNIT_OK');
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
        self.assertEqual(r.stdout.strip(), "LOADER_UNIT_OK")


class TestOpenBaseAndPages(unittest.TestCase):
    def _make_open_base_fixture(self, root: Path) -> Path:
        """Creates synthetic open-source inputs and runs stage_open_base() end-to-end."""
        # Build synthetic AOT toolchain pin matching synthetic files via monkeypatched pin file
        tc_dir = root / "aot-tc"
        tc_dir.mkdir(parents=True)
        pin = stage_web.load_aot_toolchain_pin()
        fake_pin = json.loads(json.dumps(pin))
        for name, spec in fake_pin["artifacts"].items():
            payload = f"synthetic-{name}".encode("ascii")
            (tc_dir / spec["asset"]).write_bytes(payload)
            spec["size"] = len(payload)
            spec["sha256"] = sha256_bytes(payload)

        wasm_dir = root / "mrb-aot-wasm" / "wwwroot" / "_framework"
        wasm_dir.mkdir(parents=True)
        (wasm_dir / "dotnet.js").write_bytes(b"export const dotnet = {};\n")
        (wasm_dir / "dotnet.native.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        (wasm_dir / "dotnet.native.wasm.br").write_bytes(b"skip-me-br")
        (wasm_dir / "dotnet.native.wasm.gz").write_bytes(b"skip-me-gz")

        unity_rt = root / "unity-runtime"
        (unity_rt / "Managed").mkdir(parents=True)
        (unity_rt / "netstandard").mkdir(parents=True)
        for name in stage_web.UNITY_6000_MODULES:
            (unity_rt / "Managed" / name).write_bytes(f"u6-{name}".encode("ascii"))
        for name in stage_web.NETSTANDARD_FACADES:
            (unity_rt / "netstandard" / name).write_bytes(f"ns-{name}".encode("ascii"))

        schemas_dir = root / "typetrees"
        schemas_dir.mkdir()
        (schemas_dir / "6000.3.23f1.bin").write_bytes(b"RTTS\x01\x00\x00\x00synthetic-schema")

        store_dir = root / "store-src"
        store_dir.mkdir()
        la_cfg = json.loads(stage_web.LIVEAREA_JSON.read_text(encoding="utf-8"))
        for name in la_cfg["sources"]:
            blob = f"fake-store-{name}".encode("ascii")
            (store_dir / name).write_bytes(blob)
            la_cfg["sources"][name][1] = sha256_bytes(blob)
        fake_la = root / "livearea.json"
        fake_la.write_text(json.dumps(la_cfg) + "\n", encoding="utf-8")

        fake_tc_json = root / "aot-toolchain.json"
        fake_tc_json.write_text(json.dumps(fake_pin) + "\n", encoding="utf-8")

        base_out = root / "site" / "web" / "base"
        orig_la = stage_web.LIVEAREA_JSON
        orig_tc = stage_web.AOT_TOOLCHAIN_JSON
        try:
            stage_web.LIVEAREA_JSON = fake_la
            stage_web.AOT_TOOLCHAIN_JSON = fake_tc_json
            stage_web.stage_open_base(
                base_out,
                radical_root=RADICAL,
                aot_toolchain_dir=tc_dir,
                mrb_aot_wasm_dir=root / "mrb-aot-wasm",
                unity_runtime_dir=unity_rt,
                schemas_dir=schemas_dir,
                store_images_dir=store_dir,
                trophies_cache=root / "empty-trophy-cache",
                offline_trophies=True,
                version="v1.7.2",
            )
        finally:
            stage_web.LIVEAREA_JSON = orig_la
            stage_web.AOT_TOOLCHAIN_JSON = orig_tc
        self.assertEqual((base_out / "version.txt").read_text(encoding="utf-8").strip(), "v1.7.2")
        self.assertIn(b"01.72\x00", (base_out / "param.sfo").read_bytes())
        return base_out

    def test_stage_open_base_and_vpk_js_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = self._make_open_base_fixture(root)
            manifest = stage_web.validate_base_dir(base, radical_root=RADICAL)
            self.assertEqual(manifest["format"], 3)
            self.assertEqual(manifest["aot_mode"], "browser")
            self.assertEqual(manifest["title_id"], "MRBR00001")
            self.assertNotIn("encryption", manifest)
            paths = {e["path"] for e in manifest["files"]}
            # Zero .enc files and zero hosted eboot.bin
            self.assertFalse(any(p.endswith(".enc") for p in paths))
            self.assertNotIn("eboot.bin", paths)
            # Redundant .br/.gz sidecars in _framework are skipped
            self.assertIn("aot/mrb-aot-wasm/_framework/dotnet.js", paths)
            self.assertIn("aot/mrb-aot-wasm/_framework/dotnet.native.wasm", paths)
            self.assertNotIn("aot/mrb-aot-wasm/_framework/dotnet.native.wasm.br", paths)
            self.assertNotIn("aot/mrb-aot-wasm/_framework/dotnet.native.wasm.gz", paths)
            # Generated param.sfo matches vita-mksfoex 912-byte layout
            self.assertEqual((base / "param.sfo").stat().st_size, 912)
            self.assertEqual(export_base.read_sfo_title_id((base / "param.sfo").read_bytes()), "MRBR00001")

            # Browser web/vpk.js readBaseManifest must accept the staged format 3 manifest
            node = shutil.which("node")
            if node:
                vpk_url = (REPO / "web" / "vpk.js").as_uri()
                script = (
                    f"import {{ readBaseManifest }} from {json.dumps(vpk_url)};\n"
                    f"const out = readBaseManifest({json.dumps(manifest)});\n"
                    f"if (out.titleId !== 'MRBR00001' || out.vpkEntries.some(([d]) => d === 'eboot.bin')) process.exit(2);\n"
                    f"console.log('VPK_JS_OK');\n"
                )
                r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
                self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
                self.assertEqual(r.stdout.strip(), "VPK_JS_OK")

    def test_validate_open_base_rejects_encrypted_forbidden_extra_and_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = self._make_open_base_fixture(root)
            stage_web.validate_base_dir(base, radical_root=RADICAL)

            # Stray unmanifested file on disk is rejected
            stray = base / "stray.txt"
            stray.write_bytes(b"oops")
            with self.assertRaisesRegex(ValueError, "unexpected files"):
                stage_web.validate_base_dir(base, radical_root=RADICAL)
            stray.unlink()

            mpath = base / "base-manifest.json"
            orig = mpath.read_text(encoding="utf-8")

            # Hosted eboot.bin (top-level or nested under aot/) is forbidden
            for bad_rel in ("eboot.bin", "aot/eboot.bin", "aot/plan.json"):
                m = json.loads(orig)
                bp = base / bad_rel
                bp.write_bytes(b"BAD")
                m["files"].append({"path": bad_rel, "size": 3, "sha256": sha256_bytes(b"BAD")})
                mpath.write_text(json.dumps(m), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "forbidden"):
                    stage_web.validate_base_dir(base, radical_root=RADICAL)
                bp.unlink()

            # Arbitrary extra file under aot/ or cg/ is rejected by strict allowlist
            for extra_rel in ("aot/leak.bin", "cg/leak.json", "aot/mrb-aot-wasm/_framework/leak.json"):
                m = json.loads(orig)
                ep = base / extra_rel
                ep.write_bytes(b"LEAK")
                m["files"].append({"path": extra_rel, "size": 4, "sha256": sha256_bytes(b"LEAK")})
                mpath.write_text(json.dumps(m), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "unlisted path"):
                    stage_web.validate_base_dir(base, radical_root=RADICAL)
                ep.unlink()

            # Undeclared cg/unused-test.cg is rejected by validate_base_dir
            m = json.loads(orig)
            ucg = base / "cg" / "unused-test.cg"
            ucg.write_bytes(b"void main() {}")
            m["files"].append({"path": "cg/unused-test.cg", "size": 14, "sha256": sha256_bytes(b"void main() {}")})
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "shader files do not match cg-programs.txt"):
                stage_web.validate_base_dir(base, radical_root=RADICAL)
            ucg.unlink()

            # Missing aot_toolchain.llvm_uncompressed is rejected
            m = json.loads(orig)
            del m["aot_toolchain"]
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "llvm_uncompressed"):
                stage_web.validate_base_dir(base, radical_root=RADICAL)

            # Encryption block is forbidden
            m = json.loads(orig)
            m["encryption"] = {"cipher": "AES-256-GCM"}
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not declare encryption"):
                stage_web.validate_base_dir(base, radical_root=RADICAL)

            # Tampered file sha256 is rejected
            mpath.write_text(orig, encoding="utf-8")
            sfo_path = base / "param.sfo"
            saved_sfo = sfo_path.read_bytes()
            sfo_path.write_bytes(bytes([saved_sfo[0] ^ 0xFF]) + saved_sfo[1:])
            with self.assertRaisesRegex(ValueError, "sha256"):
                stage_web.validate_base_dir(base, radical_root=RADICAL)
            sfo_path.write_bytes(saved_sfo)

    def test_destination_safeguards(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaisesRegex(ValueError, "protected directory"):
                stage_web.assemble_site(Path("."), radical_root=RADICAL)
            with self.assertRaisesRegex(ValueError, "protected directory"):
                stage_web.assemble_site(REPO, radical_root=RADICAL)

            unrelated = root / "important-user-data"
            unrelated.mkdir()
            sentinel = unrelated / "keep.txt"
            sentinel.write_text("do not delete", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "without expected markers"):
                stage_web.assemble_site(unrelated, radical_root=RADICAL)
            self.assertTrue(sentinel.is_file())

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
            self.assertTrue(created_link)
            try:
                with self.assertRaisesRegex(ValueError, "symlink or reparse point"):
                    stage_web.assemble_site(link_parent / "site", radical_root=RADICAL)
            finally:
                if link_parent.exists() or link_parent.is_symlink():
                    os.rmdir(link_parent) if os.name == "nt" else link_parent.unlink()

    def test_assemble_site_creates_clean_open_ui_without_base_crypto(self):
        with tempfile.TemporaryDirectory() as td:
            site = Path(td) / "site"
            stage_web.assemble_site(site, radical_root=RADICAL)
            self.assertTrue((site / "index.html").is_file())
            self.assertTrue((site / ".nojekyll").is_file())
            self.assertTrue((site / "web" / "index.html").is_file())
            self.assertFalse((site / "web" / "base_crypto.js").exists())
            for js in ("aot_tar.js", "aot_compile.js", "aot_pool.js", "aot_worker.js", "wasi_vfs.js",
                       "relpack.js", "fself.js", "aot_mrb_worker.js", "mrb_aot_wasm.mjs"):
                self.assertTrue((site / "web" / js).is_file(), f"missing {js}")
            for py_rel in ("cg_jobs.py", "unityfs.py", "engine_classes.py", "persistent_calls.py"):
                self.assertTrue((site / "web" / "py" / py_rel).is_file(), f"missing py/{py_rel}")
            self.assertTrue((site / "web" / "py" / "packages.zip").is_file())
            self.assertTrue((site / "web" / "py" / "files.json").is_file())
            self.assertFalse((site / "web" / "base").exists())
            routes = json.loads((site / "web" / "builds.json").read_text())
            self.assertEqual(len(routes), 2)
            for pins in (stage_web.STEAM_BUILDS_PATH, stage_web.GOG_BUILDS_PATH):
                build = stage_web.load_builds(pins)["builds"][-1]
                self.assertEqual(routes[build["files"][stage_web.ASSEMBLY]], "base")
            # Re-assembling over an already-assembled site directory succeeds cleanly.
            stage_web.assemble_site(site, radical_root=RADICAL)
            self.assertTrue((site / "web" / "index.html").is_file())


if __name__ == "__main__":
    unittest.main()
