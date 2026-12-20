import importlib.util
from pathlib import Path
import tempfile
import os
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("ekocode", Path(__file__).resolve().parents[1] / "ekocode_1.py")
eko = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eko)


class PublicDefaultsTests(unittest.TestCase):
    def test_provider_switch_does_not_reuse_saved_key_or_model(self):
        saved = {"base_url": "https://old.example/v1", "api_key": "old-key", "model": "old-model"}
        with patch.dict(os.environ, {"EKO_BASE_URL": "https://new.example/v1"}, clear=True), \
                patch.object(eko, "load_config", return_value=saved), \
                patch.object(eko.getpass, "getpass", return_value="new-key"), \
                patch("builtins.input", return_value="n"), \
                patch.object(eko, "pick_model", return_value="new-model"), \
                patch.object(eko, "save_config"):
            client, model, cfg = eko.setup_session()
        self.assertEqual(client.api_key, "new-key")
        self.assertEqual(model, "new-model")
        self.assertNotIn("api_key", cfg)

    def test_unsafe_remote_endpoint_is_rejected(self):
        with patch.dict(os.environ, {"EKO_BASE_URL": "http://remote.example/v1"}, clear=True), \
                patch.object(eko, "load_config", return_value={}):
            with self.assertRaises(ValueError):
                eko.setup_session()

    def test_disabled_mcp_server_does_not_start(self):
        with patch.object(eko, "MCPServer") as server:
            self.assertEqual(eko.connect_mcp_servers({"sample": {"enabled": False}}, quiet=True), {})
            server.assert_not_called()

    def test_hooks_require_opt_in(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(eko, "_load_hooks") as hooks:
            self.assertEqual(eko._run_hooks("session_start", {}, {}), ("", ""))
            hooks.assert_not_called()

    def test_legacy_project_instructions_remain_supported(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(eko.Path, "cwd", return_value=Path(tmp)):
            (Path(tmp) / "EKOCLOUD.md").write_text("legacy instructions", encoding="utf-8")
            self.assertIn("legacy instructions", eko.load_project_instructions())


if __name__ == "__main__":
    unittest.main()
