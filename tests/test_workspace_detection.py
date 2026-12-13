"""A repo whose .gitmodules lists other repos is marked and shown as a workspace."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lens.app import create_app
from lens.wsgi import TestClient
from tests.helpers import commit_all, create_minimal_gw_repo, git_run


class WorkspaceDetectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self.app = create_app(td / "data", start_worker=False)
        self.client = TestClient(self.app)
        self.client.get("/demo", follow_redirects=True)

        host_root = td / "host"
        commit_all(create_minimal_gw_repo(host_root / "svc", name="svc"), "init")
        self.ws = create_minimal_gw_repo(host_root / "ws", name="ws")
        commit_all(self.ws, "init")

        self.store = self.app.ctx.store
        self.hid = self.store.upsert_host("local", "Local", str(host_root), str(host_root))
        self.ws_pid = self.store.upsert_project(self.hid, "ws", "ws")
        self.svc_pid = self.store.upsert_project(self.hid, "svc", "svc")

    def tearDown(self) -> None:
        self.app.ctx.close()
        self._td.cleanup()

    def _add_submodule_entry(self) -> None:
        (self.ws / ".gitmodules").write_text(
            '[submodule "svc"]\n\tpath = svc\n\turl = ../svc\n', encoding="utf-8"
        )
        commit_all(self.ws, "add svc")

    def test_repo_with_submodules_becomes_workspace(self) -> None:
        self.app.ctx.sync_worker.sync_project(self.ws_pid, force=True)
        self.assertFalse(self.store.get_project(self.ws_pid)["is_workspace"])

        self._add_submodule_entry()
        self.app.ctx.sync_worker.sync_project(self.ws_pid, force=True)
        self.assertTrue(self.store.get_project(self.ws_pid)["is_workspace"])

        self.app.ctx.sync_worker.sync_project(self.svc_pid, force=True)
        self.assertFalse(self.store.get_project(self.svc_pid)["is_workspace"])

    def test_removing_submodules_clears_workspace(self) -> None:
        self._add_submodule_entry()
        self.app.ctx.sync_worker.sync_project(self.ws_pid, force=True)
        self.assertTrue(self.store.get_project(self.ws_pid)["is_workspace"])

        git_run(self.ws, ["rm", "-q", ".gitmodules"])
        commit_all(self.ws, "drop svc")
        self.app.ctx.sync_worker.sync_project(self.ws_pid, force=True)
        self.assertFalse(self.store.get_project(self.ws_pid)["is_workspace"])

    def test_portfolio_names_the_workspace_on_member_repos(self) -> None:
        self._add_submodule_entry()
        self.app.ctx.sync_worker.sync_project(self.ws_pid, force=True)
        self.app.ctx.sync_worker.sync_project(self.svc_pid, force=True)
        # Follow both as the signed-in demo person, alongside the demo project.
        with self.store._lock:
            user_key = self.store._conn.execute("SELECT user_key FROM user_projects LIMIT 1").fetchone()[0]
        self.store.follow_project(user_key, self.ws_pid)
        self.store.follow_project(user_key, self.svc_pid)
        _, _, body = self.client.get("/portfolio")
        html = body.decode("utf-8")
        self.assertIn("portfolio-card-workspace", html)
        self.assertRegex(html, rf'Part of\s*<a href="/projects/{self.ws_pid}">ws</a>')
        # Only the member repo says it is part of the workspace.
        self.assertEqual(html.count("Part of"), 1)
