"""Unit tests for Mother Russia Bleeds' browser VPK builder (web/, scripts/vita/stage_web.py,
tools/textures/texture_build.py, tools/textures/texture_codecs.py, and tools/mrb_trophies.py).

Run with:
    python -I tools/test_web_builder.py
"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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
import livearea  # noqa: E402
import mrb_livearea  # noqa: E402
import mrb_trophies  # noqa: E402
import stage_web  # noqa: E402
import subst  # noqa: E402
import texture_build  # noqa: E402
import texture_codecs  # noqa: E402
import trp  # noqa: E402


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_png_bytes(size, color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestSteamBuildsPin(unittest.TestCase):
    def test_steam_builds_schema_and_key_files(self):
        doc = stage_web.load_steam_builds()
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


class TestBuilderRefusals(unittest.TestCase):
    def test_unknown_how_and_tampered_game_file_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            game = root / "game"
            (game / builder.DATA_DIR).mkdir(parents=True)
            (game / builder.DATA_DIR / "audio.resource").write_bytes(b"real-audio")
            base = root / "base"
            base.mkdir()
            out = root / "out"

            # Unknown `how` must fail closed before reading anything.
            bad_plan = {
                "format": 1,
                "build": "Steam build 1390163",
                "texture_pack": {"build": "player 000", "manifest_sha256": "0" * 64, "fields": [], "records": []},
                "data": [{"path": "x", "size": 1, "sha256": "0" * 64, "how": "mystery"}],
            }
            (base / "plan.json").write_text(json.dumps(bad_plan), encoding="utf-8")
            with self.assertRaisesRegex(builder.Refused, "mystery"):
                builder.build(game, base, out, log=lambda *_: None)

            # Tampered `game` audio file must fail closed on SHA-256 check.
            tampered_plan = {
                "format": 1,
                "build": "Steam build 1390163",
                "texture_pack": {"build": "player 000", "manifest_sha256": "0" * 64, "fields": [], "records": []},
                "data": [{"path": "audio.resource", "size": 10, "sha256": "f" * 64, "how": "game"}],
            }
            (base / "plan.json").write_text(json.dumps(tampered_plan), encoding="utf-8")
            with self.assertRaisesRegex(builder.Refused, "audio.resource"):
                builder.build(game, base, out, log=lambda *_: None)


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
                "import builder, texture_build, rules, texture_codecs, mrb_livearea, mrb_trophies, subst, livearea, trp; "
                "builder.setup(stand_ins=True); "
                f"sys.path.insert(0, {str(py_dir / 'convert')!r}); "
                "import stage, scripts, values, migrate, layouts, inventory, sfile, shaderlab; "
                "assert (stage.HERE / 'defaults.json').is_file(); "
                "print('OK')"
            )
            r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
            self.assertEqual(r.stdout.strip(), "OK")

    def test_verify_steam_install_and_builder_inspect(self):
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

            self.assertEqual(stage_web.verify_steam_install(game, builds_doc), "Steam build 999")
            self.assertEqual(builder.inspect(game, builds_path, "Steam build 999"), {"ok": True, "build": "Steam build 999"})

            bad_site = builder.inspect(game, builds_path, "Steam build 000")
            self.assertFalse(bad_site["ok"])

            (game / f"{builder.DATA_DIR}/Managed/Assembly-CSharp.dll").write_bytes(b"tampered")
            with self.assertRaises(SystemExit):
                stage_web.verify_steam_install(game, builds_doc)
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
                "plan.json": b'{"format":1}\n',
                "first-use.txt": b"Menu\n",
                "layouts-5.3.json": b"{}\n",
                "layouts-6000.3.json": b"{}\n",
                "RuntimeInitializeOnLoads.json": b"{}\n",
                "ScriptingAssemblies.json": b"{}\n",
                "app.info": b"Le Cartel\nMother Russia Bleeds\n",
                "param.sfo": b"PSF-plain",
                "steam-builds.json": builds_path.read_bytes(),
            }
            manifest = {"format": 1, "files": []}
            for rel, data in plain_files.items():
                (base / rel).write_bytes(data)
                manifest["files"].append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})

            encrypted = stage_web.encrypt_base(base, manifest, game, base_crypto, builds_path=builds_path)
            self.assertEqual(manifest["format"], 2)
            self.assertIn("eboot.bin", encrypted)
            self.assertIn("layouts-5.3.json", encrypted)
            self.assertIn("layouts-6000.3.json", encrypted)
            self.assertNotIn("param.sfo", encrypted)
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
        js_files = [str(REPO / "web" / f) for f in ("app.js", "worker.js", "pyrun.js", "vpk.js")]
        for f in js_files:
            r = subprocess.run([node, "--check", f], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, f"{f}: {r.stderr}")

        vpk_url = (REPO / "web" / "vpk.js").as_uri()
        script = f"""
import assert from 'node:assert/strict';
import {{ readBaseManifest }} from {json.dumps(vpk_url)};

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
      {{ path: 'eboot.bin', size: 10, sha256: '1'.repeat(64), encrypted: {{ path: 'eboot.bin.enc', size: 38, sha256: '2'.repeat(64), nonce: '00'.repeat(12) }} }},
      {{ path: 'param.sfo', size: 10, sha256: '3'.repeat(64) }},
      {{ path: 'radical-game.txt', size: 10, sha256: '4'.repeat(64) }},
      {{ path: 'cg/cg-programs.txt', size: 10, sha256: '5'.repeat(64) }},
      {{ path: 'typetrees/6000.3.23f1.bin', size: 10, sha256: '6'.repeat(64) }},
      {{ path: 'shader-cache.bin', size: 10, sha256: '7'.repeat(64), encrypted: {{ path: 'shader-cache.bin.enc', size: 38, sha256: '8'.repeat(64), nonce: '11'.repeat(12) }} }},
    ],
  }};
}}

const ok = readBaseManifest(validManifest());
assert.equal(ok.titleId, 'MRBR00001');
assert.equal(ok.vpkEntries.length, 6);

// Reject unencrypted eboot.bin
const m1 = validManifest();
delete m1.files[0].encrypted;
assert.throws(() => readBaseManifest(m1), /unencrypted/);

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

console.log('JS_OK');
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, f"stdout={r.stdout}\nstderr={r.stderr}")
        self.assertEqual(r.stdout.strip(), "JS_OK")


if __name__ == "__main__":
    unittest.main()
