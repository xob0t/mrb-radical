"""Unit tests for MRB PS Vita LiveArea generation and radical/build.py wrapper integration."""

import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import mrb_livearea as LA  # noqa: E402


def _load_radical_build():
    spec = importlib.util.spec_from_file_location("mrb_radical_build_la", REPO / "radical" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RADICAL_BUILD = _load_radical_build()


def _png_bytes(size, mode="RGB", color=(180, 20, 20)):
    im = Image.new(mode, size, color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _synthetic_sources():
    hero = Image.new("RGB", (1920, 620), (16, 10, 14))
    # Draw distinct colored blocks inside the hero crops so quantization has real palette entries.
    for x in range(880, 1360):
        for y in range(15, 490):
            hero.putpixel((x, y), (220, 20, 30) if (x + y) % 3 == 0 else (240, 200, 30))
    cap = Image.new("RGB", (616, 353), (200, 12, 16))
    for x in range(150, 460):
        for y in range(40, 170):
            cap.putpixel((x, y), (250, 215, 10))
    logo = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    for x in range(120, 1160):
        for y in range(200, 520):
            logo.putpixel((x, y), (210, 16, 16, 255))
    return {"hero.jpg": hero, "capsule.jpg": cap, "logo_2x.png": logo}


class LiveAreaConfigTests(unittest.TestCase):
    def test_shipped_config_valid(self):
        cfg = LA.load_config(LA.DEFAULT_CONFIG)
        self.assertEqual(cfg["steam_app_id"], 361300)
        self.assertEqual(cfg["kmeans"], 8)
        self.assertEqual(set(cfg["images"].keys()), set(LA.REQUIRED_IMAGES))
        for local_name, (remote, sha) in cfg["sources"].items():
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            self.assertTrue(remote)

    def test_rejects_bad_config_variants(self):
        base = json.loads(LA.DEFAULT_CONFIG.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"

            # Bad sha256
            d = json.loads(json.dumps(base))
            d["sources"]["hero.jpg"][1] = "not-a-sha"
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(ValueError):
                LA.load_config(p)

            # Unknown image source
            d = json.loads(json.dumps(base))
            d["images"]["pic0.png"]["source"] = "missing.jpg"
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(ValueError):
                LA.load_config(p)

            # Both logo and crop
            d = json.loads(json.dumps(base))
            d["images"]["startup.png"]["crop"] = [0, 0, 100, 100]
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(ValueError):
                LA.load_config(p)

            # Invalid crop bounds
            d = json.loads(json.dumps(base))
            d["images"]["icon0.png"]["crop"] = [100, 100, 50, 50]
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(ValueError):
                LA.load_config(p)


class LiveAreaCompositionTests(unittest.TestCase):
    def test_make_livearea_files_validates_against_radical(self):
        cfg = LA.load_config(LA.DEFAULT_CONFIG)
        files = LA.make_livearea_files(_synthetic_sources(), cfg, log=None)
        self.assertEqual(
            set(files.keys()),
            {"icon0.png", "bg0.png", "startup.png", "pic0.png", "template.xml"},
        )
        for name, expected_size in LA.SIZES.items():
            with Image.open(io.BytesIO(files[name])) as im:
                self.assertEqual(im.size, expected_size)
                self.assertEqual(im.mode, "P")

    def test_fetch_sources_pinning_and_fallback(self):
        img_bytes = _png_bytes((64, 64), "RGB", (200, 20, 20))
        sha = hashlib.sha256(img_bytes).hexdigest()
        cfg = {
            "steam_app_id": 361300,
            "kmeans": 4,
            "sources": {"test.png": ("test_remote.png", sha)},
            "images": {},
        }
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            # First CDN fails, second returns matching pinned bytes.
            calls = []

            def opener(req, timeout=20):
                calls.append(req.full_url)
                if len(calls) == 1:
                    raise urllib.error.URLError("cdn1 down")
                return io.BytesIO(img_bytes)

            paths = LA.fetch_sources(cfg, cache, log=None, opener=opener)
            self.assertEqual(len(calls), 2)
            self.assertEqual(paths["test.png"].read_bytes(), img_bytes)

            # Second call hits local cache without invoking opener.
            def fail_opener(req, timeout=20):
                raise AssertionError("should not download when cached")

            paths2 = LA.fetch_sources(cfg, cache, log=None, opener=fail_opener)
            self.assertEqual(paths2["test.png"], paths["test.png"])

            # Tampered cache triggers re-download; mismatched CDN bytes raise StoreImageError.
            paths["test.png"].write_bytes(b"corrupted")
            bad_bytes = _png_bytes((64, 64), "RGB", (10, 10, 10))
            with self.assertRaises(LA.StoreImageError) as ctx:
                LA.fetch_sources(cfg, cache, log=None, opener=lambda req, timeout=20: io.BytesIO(bad_bytes))
            self.assertTrue(ctx.exception.changed)

    def test_pack_vpk_injects_all_livearea_entries(self):
        cfg = LA.load_config(LA.DEFAULT_CONFIG)
        files = LA.make_livearea_files(_synthetic_sources(), cfg, log=None)
        livearea_mod = LA._load_radical_livearea()
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "livearea"
            LA._write_dir_atomically(out_dir, files)
            vpk = Path(td) / "dummy.vpk"
            with zipfile.ZipFile(vpk, "w") as z:
                z.writestr("eboot.bin", b"ELF")
            digests = livearea_mod.pack_vpk_livearea(vpk, out_dir)
            self.assertEqual(len(digests), 5)
            with zipfile.ZipFile(vpk, "r") as z:
                names = set(z.namelist())
                for flat_name in files:
                    self.assertIn(livearea_mod.FLAT_LIVEAREA_MAP[flat_name], names)


class BuildWrapperLiveAreaTests(unittest.TestCase):
    def test_shader_default_only_for_vita_package(self):
        def shaders(args):
            return RADICAL_BUILD.with_local_shaders(args, RADICAL_BUILD.pipeline().forwarded_stages(args))

        for tail in ([], ["package"], ["--dn2cpp-trim-reflection", "package", "vpk"],
                     ["--vita-physics3d", "package", "vpk"], ["--vita-navmesh", "package", "vpk"]):
            args = ["--arch", "armv7", *tail]
            self.assertEqual(shaders(args), ["--precompile-shaders", *args])
        for tail in (["link"], ["vpk"], ["--", "recover"], ["--schemas", "package", "recover"],
                     ["--help"], ["--arch", "x64"], ["--first-launch-shaders"], ["--precompile-shaders"],
                     ["--vita-shader-cache", "cache"], ["--vita-shader-cache=cache", "package"]):
            args = ["--arch=armv7", *tail]
            self.assertEqual(shaders(args), args)
        with self.assertRaisesRegex(SystemExit, "package stage"):
            shaders(["--arch=armv7", "--first-launch-shaders", "vpk"])
        self.assertEqual(shaders(["--arch=x64"]), ["--arch=x64"])
        self.assertEqual(shaders([]), [])

    def test_wrapper_flags_stop_at_separator(self):
        args = ["--", "--no-livearea", "--export-livearea", "--no-trophies", "--pack-only"]
        self.assertEqual(RADICAL_BUILD.parse_wrapper_args(args), (args, False, False, None))
        self.assertEqual(RADICAL_BUILD.parse_livearea_args(args), (args, False, None))
        with self.assertRaisesRegex(SystemExit, "conflicts"):
            RADICAL_BUILD.main(["--no-livearea", "--vita-livearea=custom"])

    def test_help_needs_no_player_or_exports(self):
        with mock.patch.object(RADICAL_BUILD, "player") as player, \
                mock.patch.object(RADICAL_BUILD, "build_livearea_pack") as export, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output, self.assertRaises(SystemExit) as exit:
            RADICAL_BUILD.main(["--arch", "armv7", "--export-livearea", "--help"])
        self.assertEqual(exit.exception.code, 0)
        self.assertIn("--schemas", output.getvalue())
        player.assert_not_called()
        export.assert_not_called()

    def test_parse_livearea_args(self):
        fwd, no_la, exp = RADICAL_BUILD.parse_livearea_args(["--arch", "armv7", "--no-livearea", "vpk"])
        self.assertEqual(fwd, ["--arch", "armv7", "vpk"])
        self.assertTrue(no_la)
        self.assertIsNone(exp)

        fwd, no_la, exp = RADICAL_BUILD.parse_livearea_args(["--export-livearea"])
        self.assertEqual(fwd, [])
        self.assertEqual(exp, "")

        fwd, no_la, exp = RADICAL_BUILD.parse_livearea_args(["--export-livearea", "out/la", "--arch", "x64"])
        self.assertEqual(fwd, ["--arch", "x64"])
        self.assertEqual(exp, "out/la")

        fwd, no_la, exp = RADICAL_BUILD.parse_livearea_args(["--export-livearea=out/eq"])
        self.assertEqual(fwd, [])
        self.assertEqual(exp, "out/eq")

        # Must not consume a stage name as the directory argument.
        fwd, no_la, exp = RADICAL_BUILD.parse_livearea_args(["--export-livearea", "vpk"])
        self.assertEqual(fwd, ["vpk"])
        self.assertEqual(exp, "")

    def test_want_livearea_matrix(self):
        def want(args, disabled=False):
            plan = RADICAL_BUILD.pipeline().forwarded_stages(args)
            return RADICAL_BUILD.want_livearea(plan, no_livearea=disabled)

        self.assertFalse(want([]))
        self.assertFalse(want(["--arch", "x64"]))
        self.assertTrue(want(["--arch", "armv7"]))
        self.assertTrue(want(["--arch", "armv7", "--dn2cpp-trim-reflection", "--precompile-shaders"]))
        self.assertTrue(want(["--arch", "armv7", "--vita-heap-mb", "128", "package", "vpk"]))
        self.assertFalse(want(["--arch", "armv7"], disabled=True))
        for tail in (["recover", "repair", "link", "il2cpp"], ["--precompile-shaders", "package"],
                     ["tools"], ["--", "recover"], ["--schemas", "vpk", "recover"],
                     ["--vita-livearea", "custom"], ["--vita-livearea=custom"],
                     ["--help"], ["-h"], ["--api-version"]):
            with self.subTest(tail=tail):
                self.assertFalse(want(["--arch=armv7", *tail]))

    def test_livearea_dirs_respect_mrb_radical_work(self):
        with tempfile.TemporaryDirectory() as td:
            work_dir = Path(td) / "isolated-work"
            with mock.patch.dict(os.environ, {"MRB_RADICAL_WORK": str(work_dir)}):
                self.assertEqual(RADICAL_BUILD.livearea_dir(), (work_dir / "livearea").resolve())
                self.assertEqual(RADICAL_BUILD.livearea_store_dir(), (work_dir / "livearea-store").resolve())
                self.assertEqual(LA.default_out_dir(), (work_dir / "livearea").resolve())
                self.assertEqual(LA.default_store_dir(), (work_dir / "livearea-store").resolve())

    def test_prepend_generated_opts(self):
        self.assertEqual(
            RADICAL_BUILD.prepend_generated_opts(["--arch", "armv7", "package", "--", "vpk"], ["--vita-livearea", "la"]),
            ["--vita-livearea", "la", "--arch", "armv7", "package", "--", "vpk"],
        )
        self.assertEqual(
            RADICAL_BUILD.prepend_generated_opts(["--arch", "armv7", "vpk"], ["--vita-heap-mb", "128"]),
            ["--vita-heap-mb", "128", "--arch", "armv7", "vpk"],
        )

    def test_write_dir_refuses_non_livearea_destination(self):
        files = {
            "icon0.png": b"a",
            "bg0.png": b"b",
            "startup.png": b"c",
            "pic0.png": b"d",
            "template.xml": b"e",
        }
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "work"
            dst.mkdir()
            sentinel = dst / "important-build-artifact.bin"
            sentinel.write_bytes(b"keep-me")
            with self.assertRaises(ValueError):
                LA._write_dir_atomically(dst, files)
            self.assertEqual(sentinel.read_bytes(), b"keep-me")

            # Existing directory with only expected LiveArea files succeeds cleanly.
            clean_dst = Path(td) / "livearea"
            LA._write_dir_atomically(clean_dst, files)
            LA._write_dir_atomically(clean_dst, files)
            self.assertEqual((clean_dst / "icon0.png").read_bytes(), b"a")


if __name__ == "__main__":
    unittest.main()
