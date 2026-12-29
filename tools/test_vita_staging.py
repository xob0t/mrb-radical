"""Staging integration on a synthetic Unity player, without a Vita host or device."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("mrb_stager", REPO / "scripts/vita/stage_data.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


class VitaStaging(unittest.TestCase):
    def test_data_and_schemas_published_together(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            data = root / stage.paths.DATA_DIR_NAME
            (data / "Managed").mkdir(parents=True)
            (data / "Managed/dummy.dll").write_bytes(b"code")
            (data / "level0").write_bytes(b"assets")
            schemas = []
            for version in stage.SCHEMAS:
                path = root / f"{version}.bin"
                path.write_bytes(b"schema")
                schemas.append((path, path.name))
            with patch.object(stage, "ux0", return_value="/test/ux0"), \
                    patch.object(stage, "vita_host", return_value="test"), \
                    patch.object(stage, "lock_path", return_value="/test/mrb.lock"), \
                    patch.object(stage.staging, "Host") as host:
                result = stage.main(["--game", str(root), "--schemas", str(root), "--full",
                                     "--no-first-use", "--dry-run"])
            self.assertEqual(result, 0)
            base = "/test/ux0/radical-data/mrb"
            host.assert_called_once_with("test", base, "/test/mrb.lock")
            host.return_value.stage.assert_called_once_with(
                ([(data / "level0", "level0")], base + "/Data"), (schemas, base + "/typetrees"),
                dry_run=True, force=False, keep=stage.KEEP)
