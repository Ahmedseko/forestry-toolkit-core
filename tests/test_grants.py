"""What stays allowed: per client, per project and per tool, and what never does."""
import tempfile
import unittest
from pathlib import Path

from tests import env  # noqa: F401 - a QGIS with its own profile
from qgis.core import QgsProject

from forestry_toolkit.assist import policy
from forestry_toolkit.assist.grants import Grants, project_key

ME, OTHER = "assistant|https://ai.example.org/v1", "mcp|Some client"


class Rules(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        self.grants = Grants()
        self.folder = Path(tempfile.mkdtemp())
        for name in ("read_only", "assistant_mode", "grants", "trusted"):
            policy.set_setting(name, None)
            self.addCleanup(policy.set_setting, name, None)

    def save(self, name):
        project = QgsProject.instance()
        project.clear()
        self.grants.forget_session()
        self.assertTrue(project.write(str(self.folder / f"{name}.qgz")))

    def test_a_new_installation_only_reads(self):
        for who in (ME, OTHER):
            self.assertEqual(self.grants.run_verdict(who, "write", "create_layer"), "deny")
            self.assertEqual(self.grants.run_verdict(who, "info", "list_layers"), "allow")
            self.assertEqual(self.grants.share_verdict(who, "list_layers", raw=False), "ask")
        self.assertEqual(self.grants.mode(ME), "read_only")

    def test_the_assistant_mode_does_not_open_anything_for_other_clients(self):
        self.save("a")
        self.grants.set_mode(ME, "trusted")
        self.assertEqual(self.grants.run_verdict(ME, "write", "processing_run"), "allow")
        self.assertEqual(self.grants.run_verdict(OTHER, "write", "processing_run"), "deny")
        self.assertEqual(self.grants.run_verdict("assistant|http://127.0.0.1:1/v1", "write", "processing_run"), "deny")

    def test_trust_allows_routine_steps_and_structure_only(self):
        self.save("a")
        for mode in ("trusted", "agent"):
            self.grants.set_mode(ME, mode)
            self.assertEqual(self.grants.mode(ME), mode)
            self.assertEqual([self.grants.run_verdict(ME, t, "x") for t in ("view", "write")], ["allow"] * 2)
            self.assertEqual([self.grants.run_verdict(ME, t, "x") for t in ("network", "edit", "delete")],
                             ["ask", "ask", "deny"])
            self.assertEqual(self.grants.share_verdict(ME, "list_layers", raw=False), "allow")
            self.assertEqual(self.grants.share_verdict(ME, "layer_features", raw=True), "ask")

    def test_trust_stays_with_its_project(self):
        self.save("a")
        self.grants.set_mode(ME, "trusted")
        a = project_key()
        self.save("b")
        self.assertNotEqual(project_key(), a)
        self.assertEqual(self.grants.mode(ME), "read_only", "another project does not inherit the trust")
        QgsProject.instance().clear()
        self.grants.forget_session()
        self.assertEqual(project_key(), "")
        with self.assertRaisesRegex(ValueError, "Save the project"):
            self.grants.set_mode(ME, "trusted")
        self.assertTrue(QgsProject.instance().read(str(self.folder / "a.qgz")))
        self.assertEqual(self.grants.mode(ME), "trusted")
        self.grants.set_mode(ME, "read_only")
        self.assertEqual(self.grants.mode(ME), "read_only")
        self.assertEqual(self.grants.saved(), [], "leaving the mode takes the trust back")

    def test_agent_mode_ends_with_the_project(self):
        self.grants.set_mode(ME, "agent")
        self.grants.forget_session()
        self.assertEqual(self.grants.mode(ME), "read_only")

    def test_what_can_be_remembered(self):
        self.assertEqual(self.grants.choices("write"), ("once", "session", "tool"), "no project scope when unsaved")
        self.save("a")
        self.assertEqual(self.grants.choices("write"), ("once", "session", "project", "tool"))
        self.assertEqual(self.grants.choices("data"), ("once", "session", "project"))
        for tier in ("network", "edit", "delete"):
            self.assertEqual(self.grants.choices(tier), ("once",))
        self.assertEqual(self.grants.choices("data", raw=True), ("once",))
        self.grants.remember(ME, "Assistant", "project", "data", "layer_features", raw=True)
        self.assertEqual(self.grants.saved(), [])

    def test_remembered_choices(self):
        policy.set_setting("read_only", False)
        self.save("a")
        for choice, algorithm in (("session", "s"), ("project", "p"), ("tool", "t")):
            self.grants.remember(OTHER, "Some client", choice, "write", "processing_run", algorithm)
        self.grants.remember(OTHER, "Some client", "session", "edit", "add_features", "")  # not possible

        def allowed():
            return [self.grants.run_verdict(OTHER, "write", "processing_run", a) == "allow" for a in "spt"]
        self.assertEqual(allowed(), [True] * 3)
        self.assertEqual(self.grants.run_verdict(OTHER, "edit", "add_features"), "ask")
        self.assertEqual(self.grants.run_verdict("mcp|Another", "write", "processing_run", "t"), "ask")
        self.assertEqual(self.grants.run_verdict(OTHER, "write", "processing_run", "other"), "ask")
        self.assertEqual(self.grants.run_verdict(OTHER, "network", "processing_run", "t"), "ask")
        self.save("b")
        self.assertEqual(allowed(), [False, False, True])
        self.assertEqual(Grants().run_verdict(OTHER, "write", "processing_run", "t"), "allow", "kept in the profile")
        self.assertNotIn("processing_run", (self.folder / "b.qgz").read_bytes().decode("latin-1"))

    def test_revoking(self):
        policy.set_setting("read_only", False)
        self.save("a")
        self.grants.remember(OTHER, "Some client", "tool", "write", "create_layer", "")
        self.grants.remember(OTHER, "Some client", "session", "write", "layer_style", "")
        rows = self.grants.saved()
        self.assertEqual(sorted(r["scope"] for r in rows), ["session", "tool"])
        for row in rows:
            self.grants.revoke(row)
        self.assertEqual(self.grants.run_verdict(OTHER, "write", "create_layer"), "ask")
        self.assertEqual(self.grants.run_verdict(OTHER, "write", "layer_style"), "ask")
        self.grants.remember(OTHER, "Some client", "tool", "write", "create_layer", "")
        self.grants.revoke_client(OTHER)
        self.assertEqual(self.grants.saved(), [])

    def test_read_only_and_denied_tiers_beat_every_grant(self):
        policy.set_setting("read_only", False)
        self.save("a")
        self.grants.remember(OTHER, "Some client", "tool", "write", "create_layer", "")
        policy.set_setting("read_only", True)
        self.assertEqual(self.grants.run_verdict(OTHER, "write", "create_layer"), "deny")
        self.grants.set_mode(ME, "trusted")
        policy.set_setting("tier_write", "deny")
        self.addCleanup(policy.set_setting, "tier_write", None)
        self.assertEqual(self.grants.run_verdict(ME, "write", "create_layer"), "deny")
        policy.set_setting("tier_data", "deny")
        self.addCleanup(policy.set_setting, "tier_data", None)
        self.assertEqual(self.grants.share_verdict(ME, "list_layers", raw=False), "deny")


if __name__ == "__main__":
    unittest.main()
