import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gh_context import config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_init_creates_private_config_and_preserves_existing_content(self):
        path = self.root / "settings/config.json"
        config.init_config(path)
        original = path.read_bytes()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn("profiles", config.load(path))
        with self.assertRaises(config.ContextError):
            config.init_config(path)
        self.assertEqual(path.read_bytes(), original)

    def test_config_location_is_user_scoped_and_overridable(self):
        self.assertEqual(
            config.config_path({"XDG_CONFIG_HOME": str(self.root)}),
            self.root / "gh-context/config.json",
        )
        self.assertEqual(
            config.config_path({"GH_CONTEXT_CONFIG": str(self.root / "custom.json")}),
            self.root / "custom.json",
        )

    def test_invalid_mapping_and_embedded_credentials_are_rejected_without_values(self):
        valid = {"profiles": {"work": {"host": "github.com", "account": "example-user"}}}
        bad = [
            [],
            {"profiles": {}},
            {**valid, "token": "sensitive-value"},
            {**valid, "owners": {"other.example/team": "work"}},
            {**valid, "defaults": {"github.com": "missing"}},
            {**valid, "directories": {"relative/path": "work"}},
            {
                "profiles": {
                    "work": {"host": "https://sensitive-value@github.com", "account": "user"}
                }
            },
        ]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(config.ContextError) as error:
                config.validate(value)
            self.assertNotIn("sensitive-value", str(error.exception))

    def test_invalid_json_does_not_echo_its_content(self):
        path = self.root / "bad.json"
        path.write_text('{"sensitive-value":')
        with self.assertRaises(config.ContextError) as error:
            config.load(path)
        self.assertNotIn("sensitive-value", str(error.exception))

    def test_native_discovery_skips_managed_wrapper_and_current_launcher(self):
        wrappers, native = self.root / "wrappers", self.root / "native"
        wrappers.mkdir()
        native.mkdir()
        (wrappers / "gh").write_text(config.MARKER)
        (native / "gh").write_text("#!/bin/sh\nexit 0\n")
        for path in (wrappers / "gh", native / "gh"):
            path.chmod(0o755)
        env = {"PATH": os.pathsep.join([str(wrappers), str(native)])}
        self.assertEqual(config.find_gh({}, env), str(native / "gh"))
        with (
            patch.object(sys, "argv", [str(native / "gh")]),
            self.assertRaises(config.ContextError),
        ):
            config.find_gh({}, env)
        with self.assertRaises(config.ContextError):
            config.find_gh({"real_gh": str(wrappers / "gh")}, env)

    def test_wrapper_install_and_remove_preserve_other_executables(self):
        target = config.wrap(self.root)
        self.assertTrue(config.managed(target))
        self.assertTrue(os.access(target, os.X_OK))
        self.assertEqual(config.wrap(self.root), target)
        config.unwrap(self.root)
        self.assertFalse(target.exists())
        target.write_text("existing executable")
        for operation in (config.wrap, config.unwrap):
            with self.assertRaises(config.ContextError):
                operation(self.root)
            self.assertEqual(target.read_text(), "existing executable")
        target.unlink()
        original = self.root / "original"
        original.write_text(config.MARKER)
        target.symlink_to(original)
        with self.assertRaises(config.ContextError):
            config.wrap(self.root)
        with self.assertRaises(config.ContextError):
            config.unwrap(self.root)
        self.assertTrue(target.is_symlink())


if __name__ == "__main__":
    unittest.main()
