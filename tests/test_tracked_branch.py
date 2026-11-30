"""Following a branch other than the repo's default branch, and several branches of one repo."""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from lens.app import _valid_branch_name, create_app
from lens.store import _MIGRATIONS, LensStore, project_branch
from lens.wsgi import TestClient
from tests.helpers import commit_all, create_minimal_gw_repo, git_run


def _csrf(html: bytes) -> str:
    m = re.search(rb'name="_csrf"\s+value="([^"]+)"', html)
    assert m, "no CSRF token on page"
    return m.group(1).decode("utf-8")


class TrackedBranchCase(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self.app = create_app(td / "data", start_worker=False)
        self.client = TestClient(self.app)
        self.client.get("/demo", follow_redirects=True)

        host_root = td / "host"
        self.repo = create_minimal_gw_repo(host_root / "branchy", name="branchy")
        self.main_sha = commit_all(self.repo, "init")
        git_run(self.repo, ["checkout", "-b", "feature/login"])
        (self.repo / "NOTES.md").write_text("# Feature work\n", encoding="utf-8")
        self.feature_sha = commit_all(self.repo, "feature work")
        git_run(self.repo, ["checkout", "main"])

        self.store = self.app.ctx.store
        self.hid = self.store.upsert_host("local", "Local", str(host_root), str(host_root))
        self.pid = self.store.upsert_project(self.hid, "branchy", "branchy")

    def tearDown(self) -> None:
        self.app.ctx.close()
        self._td.cleanup()


class TestSyncReadsTrackedBranch(TrackedBranchCase):
    def test_default_branch_when_nothing_chosen(self) -> None:
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)
        snap = self.store.get_latest_snapshot(self.pid, "main")
        self.assertIsNotNone(snap)
        self.assertEqual(snap["commit_sha"], self.main_sha)

    def test_chosen_branch_is_read_and_shown(self) -> None:
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)
        fpid = self.store.upsert_project(self.hid, "branchy", "branchy", tracked_branch="feature/login")
        self.assertNotEqual(fpid, self.pid)
        self.app.ctx.sync_worker.sync_project(fpid)

        proj = self.store.get_project(fpid)
        self.assertEqual(proj["last_sync_status"], "ok", proj["last_sync_error"])
        self.assertEqual(project_branch(proj), "feature/login")
        self.assertEqual(proj["display_name"], "branchy (feature/login)")
        snap = self.store.get_latest_snapshot(fpid, "feature/login")
        self.assertIsNotNone(snap)
        self.assertEqual(snap["commit_sha"], self.feature_sha)
        # The default-branch project is untouched.
        self.assertEqual(self.store.get_latest_snapshot(self.pid, "main")["commit_sha"], self.main_sha)

        status, _, body = self.client.get(f"/projects/{fpid}")
        self.assertEqual(status, 200)
        self.assertIn("Following branch", body.decode("utf-8"))
        self.assertIn("feature/login", body.decode("utf-8"))

    def test_deleted_branch_is_reported(self) -> None:
        gpid = self.store.upsert_project(self.hid, "branchy", "branchy", tracked_branch="gone")
        self.assertIsNone(self.app.ctx.sync_worker.sync_project(gpid, force=True))
        proj = self.store.get_project(gpid)
        self.assertEqual(proj["last_sync_status"], "error")
        self.assertIn("'gone'", proj["last_sync_error"])
        self.assertIn("no longer exists", proj["last_sync_error"])


class TestChooseBranchInPicker(TrackedBranchCase):
    key = ""

    def _save(self, *branches: str) -> tuple[int, dict[str, str], bytes]:
        _, _, page = self.client.get("/projects/select")
        self.key = f"{self.hid}:branchy"
        self.assertIn(f'name="branch:{self.key}"'.encode(), page)
        self.assertIn(b"data-repo-search", page)
        self.assertIn(b'data-repo-name="branchy"', page)
        self.assertIn(b"data-add-branch", page)
        return self.client.post(
            "/projects/select",
            form={"_csrf": _csrf(page), "repo_keys": self.key, f"branch:{self.key}": list(branches)},
        )

    def _followed(self) -> dict[str, dict]:
        user_key = next(iter(self._user_keys()))
        return {
            p["tracked_branch"]: p
            for p in self.store.list_followed_projects(user_key)
            if p["repo_full_name"] == "branchy"
        }

    def _user_keys(self) -> set[str]:
        rows = self.store._conn.execute("SELECT DISTINCT user_key FROM user_projects").fetchall()
        return {r["user_key"] for r in rows}

    def test_picker_saves_branch(self) -> None:
        self._save("feature/login")
        followed = self._followed()
        self.assertEqual(set(followed), {"feature/login"})
        fpid = followed["feature/login"]["id"]
        self.assertEqual(self.store.get_latest_snapshot(fpid, "feature/login")["commit_sha"], self.feature_sha)

        _, _, page = self.client.get("/projects/select")
        self.assertIn(b'value="feature/login"', page)

    def test_follow_several_branches_of_one_repo(self) -> None:
        self._save("main", "feature/login", "")  # an empty extra field is ignored
        followed = self._followed()
        self.assertEqual(set(followed), {"", "feature/login"})
        self.assertEqual(followed[""]["id"], self.pid)
        self.assertEqual(followed[""]["display_name"], "branchy")
        self.assertEqual(followed["feature/login"]["display_name"], "branchy (feature/login)")
        self.assertEqual(self.store.get_latest_snapshot(self.pid, "main")["commit_sha"], self.main_sha)
        self.assertEqual(
            self.store.get_latest_snapshot(followed["feature/login"]["id"], "feature/login")["commit_sha"],
            self.feature_sha,
        )

        _, _, page = self.client.get("/projects/select")
        self.assertIn(b'value="main"', page)
        self.assertIn(b'value="feature/login"', page)
        _, _, portfolio = self.client.get("/portfolio")
        self.assertIn(b"branchy (feature/login)", portfolio)

        # Dropping a branch unfollows just that one.
        self._save("feature/login")
        self.assertEqual(set(self._followed()), {"feature/login"})

    def test_naming_the_default_branch_follows_default(self) -> None:
        self._save("main")
        self.assertEqual(set(self._followed()), {""})
        self.assertEqual(self._followed()[""]["id"], self.pid)

    def test_no_branch_named_follows_default(self) -> None:
        self._save("")
        self.assertEqual(set(self._followed()), {""})

    def test_invalid_branch_name_is_refused(self) -> None:
        status, headers, _ = self._save("--upload-pack=evil")
        self.assertIn(status, (302, 303))
        self.assertIn("not%20valid", headers.get("Location", "").replace("+", "%20"))
        self.assertEqual(set(self._followed()), {""})
        self.assertFalse(any(p["tracked_branch"] for p in self.store.list_projects()))

    def test_branch_list_api(self) -> None:
        status, _, body = self.client.get(f"/api/branches?host_id={self.hid}&repo=branchy")
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["branches"], ["feature/login", "main"])


class TestBranchNameValidation(unittest.TestCase):
    def test_names(self) -> None:
        for ok in ("main", "feature/login", "release-1.2", "user/jo_x"):
            self.assertTrue(_valid_branch_name(ok), ok)
        for bad in ("-x", "--upload-pack=x", "a..b", "a b", "/a", "a/", "a.lock", "a//b", ".hidden", "a;b", ""):
            self.assertFalse(_valid_branch_name(bad), bad)


class TestMigration(unittest.TestCase):
    def test_v1_database_gains_tracked_branch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data = Path(td)
            conn = sqlite3.connect(str(data / "lens.db"))
            conn.executescript(_MIGRATIONS[0][1])
            conn.execute("INSERT INTO schema_meta(version) VALUES (1)")
            conn.execute("INSERT INTO hosts(kind, name, base_url, api_url, created_at) VALUES ('local','L','x','x','t')")
            conn.execute("INSERT INTO projects(host_id, repo_full_name, display_name) VALUES (1, 'a/b', 'b')")
            conn.commit()
            conn.close()

            store = LensStore(data)
            proj = store.get_project(1)
            self.assertEqual(proj["tracked_branch"], "")
            self.assertEqual(project_branch(proj), "main")
            self.assertTrue(any((data / "backups").glob("lens-v1-*.db")))
            store.close()

    def test_v2_database_keeps_snapshots_and_follows_and_allows_more_branches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data = Path(td)
            conn = sqlite3.connect(str(data / "lens.db"))
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(_MIGRATIONS[0][1])
            conn.executescript(_MIGRATIONS[1][1])
            conn.execute("INSERT INTO schema_meta(version) VALUES (2)")
            conn.execute("INSERT INTO hosts(kind, name, base_url, api_url, created_at) VALUES ('local','L','x','x','t')")
            conn.execute(
                "INSERT INTO projects(host_id, repo_full_name, display_name, tracked_branch) VALUES (1, 'a/b', 'b', 'dev')"
            )
            conn.execute(
                "INSERT INTO snapshots(project_id, ref_name, commit_sha, snapshot_json, created_at) "
                "VALUES (1, 'dev', 'abc', '{}', 't')"
            )
            conn.execute("INSERT INTO user_projects(user_key, project_id) VALUES ('1:maya', 1)")
            conn.commit()
            conn.close()

            store = LensStore(data)
            proj = store.get_project(1)
            self.assertEqual(proj["tracked_branch"], "dev")
            self.assertEqual(proj["display_name"], "b (dev)")
            self.assertIsNotNone(store.get_latest_snapshot(1, "dev"))
            self.assertEqual([p["id"] for p in store.list_followed_projects("1:maya")], [1])
            self.assertEqual(store.upsert_project(1, "a/b", "b", tracked_branch="dev"), 1)
            main_pid = store.upsert_project(1, "a/b", "b")
            self.assertNotEqual(main_pid, 1)
            fk = store._conn.execute("PRAGMA foreign_keys").fetchone()[0]
            self.assertEqual(fk, 1)
            self.assertEqual(store._conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            store.close()


if __name__ == "__main__":
    unittest.main()
