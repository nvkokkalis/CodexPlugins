import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install
from install import setup


class SetupTests(unittest.TestCase):
    def test_public_marketplace_matches_installer_and_manifest(self):
        catalog = json.loads((install.ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(catalog["name"], install.MARKETPLACE)
        self.assertEqual(catalog["interface"]["displayName"], "NVKokkalis Plugins")
        install.check_catalog(catalog)
        entry = next(item for item in catalog["plugins"] if item["name"] == install.PLUGIN_NAME)
        source = install.ROOT / entry["source"]["path"]
        manifest = json.loads((source / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(entry["name"], manifest["name"])
        self.assertEqual(install.PLUGIN, f'{manifest["name"]}@{catalog["name"]}')
        self.assertEqual(install.PLUGIN, "codex-todo@nvkokkalis-plugins")

    def test_catalog_accepts_neighbors_but_requires_one_valid_todo(self):
        todo = {"name": install.PLUGIN_NAME, "source": {"source": "local", "path": "./plugins/codex-todo"}}
        other = {"name": "example"}
        catalog = {"name": install.MARKETPLACE, "plugins": [other, todo]}
        install.check_catalog(catalog)
        for entries in ([other], [todo, other, todo], [other, dict(todo, source={"path": "./plugins/example"})]):
            with self.assertRaises(ValueError):
                install.check_catalog(dict(catalog, plugins=entries))

    def test_migration_requires_exclusive_ownership(self):
        entry = {"source_type": "local", "source": str(install.ROOT)}
        old = {"marketplaces": {install.LEGACY_MARKETPLACE: entry},
               "plugins": {install.LEGACY_PLUGIN: {"enabled": True}}}
        self.assertTrue(install.check_marketplaces(old, old, install.ROOT))
        self.assertFalse(install.check_marketplaces({}, {}, install.ROOT))
        # A previous attempt may already have removed the old plugin.
        partial = {"marketplaces": old["marketplaces"], "plugins": {install.PLUGIN: {"enabled": True}}}
        self.assertTrue(install.check_marketplaces(partial, partial, install.ROOT))
        other = dict(old, plugins={**old["plugins"], "other@local-todos": {"enabled": False}})
        bare = {"marketplaces": old["marketplaces"]}
        for config, user in [(old, {}), ({}, old), (other, old), (old, other), (bare, bare),
                             ({"plugins": old["plugins"]}, {"plugins": old["plugins"]})]:
            with self.assertRaisesRegex(ValueError, "Cannot safely migrate"):
                install.check_marketplaces(config, user, install.ROOT)

    def test_different_or_remote_sources_are_never_replaced(self):
        for name in (install.LEGACY_MARKETPLACE, install.MARKETPLACE):
            for kind, path in (("local", install.ROOT.parent), ("git", install.ROOT),
                               ("local", install.ROOT / "missing-checkout")):
                config = {"marketplaces": {name: {"source_type": kind, "source": str(path)}}}
                with self.assertRaisesRegex(ValueError, "different or unavailable source"):
                    install.check_marketplaces(config, config, install.ROOT)

    def test_native_presets_differ_only_in_task_progress(self):
        items = ["model", "task-progress", "run-state", "thread-name"]
        changes = setup.display_settings({"status_line": items, "presets": {"5": {"input": "/status"}}})
        self.assertNotIn("tui.status_line", changes)
        self.assertNotIn("tui.presets.5", changes)
        self.assertEqual(changes["tui.presets.1"]["input"],
                         "/statusline model task-progress run-state thread-name")
        self.assertEqual(changes["tui.presets.2"]["input"], "/statusline model run-state thread-name")
        self.assertEqual(setup.display_settings({
            "status_line": items, "status_line_provider": setup.PROVIDER,
            "presets": {k: changes[f"tui.presets.{k}"] for k in ("1", "2")},
        }), {})

    def test_missing_fields_and_conflicting_slots(self):
        self.assertIn("task-progress", setup.display_settings({})["tui.status_line"])
        self.assertEqual(setup.display_settings({"status_line": []})["tui.presets.2"]["input"],
                         "/statusline --clear")
        for key in ("1", "2"):
            with self.assertRaisesRegex(ValueError, "already in use"):
                setup.display_settings({"presets": {key: {"input": "/review"}}})

    def test_existing_unrelated_commands_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "todo.cmd"
            with patch("shutil.which", return_value=os.path.join(td, "other.cmd")):
                with self.assertRaises(ValueError):
                    setup.check_launcher(target)
            target.write_bytes(b"personal tool")
            with self.assertRaises(ValueError):
                setup.check_launcher(target)
            self.assertEqual(target.read_bytes(), b"personal tool")

    def test_launcher_uses_only_fixed_quoted_paths(self):
        script = setup.launcher_script(r"C:\Python 3\pythonw.exe", r"C:\Test %folder%\viewer.py")
        self.assertIn(r'"C:\Python 3\pythonw.exe"', script)
        self.assertIn(r'"C:\Test %%folder%%\viewer.py"', script)
        self.assertIn("if not defined CODEX_THREAD_ID", script)
        self.assertNotIn("%CODEX_THREAD_ID%", script)
        self.assertNotIn("%*", script)


if __name__ == "__main__":
    unittest.main()
