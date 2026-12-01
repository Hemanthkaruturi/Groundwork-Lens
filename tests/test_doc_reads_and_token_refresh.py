"""Regression tests for issues #12 and #13.

#13: opening a document cloned the whole repo (every file in every commit) and
timed out on large repos; the timeout message also showed the clone URL with
the person's token in it.

#12: GitLab OAuth access tokens expire after two hours but Lens sessions last
a week, so background sync and page loads failed with HTTP 401 until someone
clicked "Refresh now".
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from engine.groundwork_approve import approve_document
from lens.config import LensConfig
from lens.engine_runner import get_export_paths, run_read_doc
from lens.hosts.base import HostError, redact_secrets
from lens.hosts.gitlab import GitLabAdapter
from lens.store import LensStore
from lens.sync import SyncWorker
from lens.tokens import fresh_session_token
from lens import writer as writer_mod
from tests.helpers import commit_all, create_minimal_gw_repo, doc_hash, git_run

RFC = "DECISIONS/RFC-0001-lens.md"
RFC_TEXT = "---\nid: RFC-0001\ntitle: Lens\nstatus: in-review\nowner: Maya Chen\napprovers: [Jordan Reyes]\n---\n\n## 1. Summary\n{body}\n"


def _resp(status: int, data: object) -> MagicMock:
    r = MagicMock()
    r.status_code = status
    r.text = json.dumps(data)
    r.json.return_value = data
    return r


class TestTokenRedaction(unittest.TestCase):
    def test_tokens_in_urls_are_removed(self) -> None:
        msg = "Command '['git', 'clone', 'https://oauth2:9cf09ec9b2@gitlab.example.com/g/brain.git', 'repo']' timed out"
        out = redact_secrets(msg)
        self.assertNotIn("9cf09ec9b2", out)
        self.assertIn("https://***@gitlab.example.com/g/brain.git", out)
        self.assertEqual(redact_secrets("https://gitlab.example.com/g/p"), "https://gitlab.example.com/g/p")

    def test_git_timeout_message_has_no_url(self) -> None:
        url = "https://oauth2:secret-token@gitlab.example.com/g/brain.git"
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["git", "clone", url], 45)):
            res = writer_mod._run_git(Path("."), ["clone", url, "repo"], timeout=45)
        self.assertEqual(res.returncode, 124)
        self.assertNotIn("secret-token", res.stderr)
        self.assertIn("git clone took longer than 45 seconds", res.stderr)

    def test_stored_sync_error_is_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = LensStore(Path(td) / "data")
            hid = store.upsert_host("gitlab", "GitLab", "https://gitlab.example.com", "https://gitlab.example.com/api/v4")
            pid = store.upsert_project(hid, "g/p", "p")
            store.update_project_sync(pid, "unreachable", "fatal: https://oauth2:tok123@gitlab.example.com/g/p.git")
            self.assertNotIn("tok123", store.get_project(pid)["last_sync_error"])
            store.close()


class TestPartialCloneForDocuments(unittest.TestCase):
    def test_document_read_skips_other_files_and_still_finds_approved_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = create_minimal_gw_repo(Path(td) / "src")
            git_run(src, ["config", "uploadpack.allowFilter", "true"])
            (src / "data").mkdir()
            (src / "data" / "big.bin").write_bytes(b"x" * 200_000)
            (src / "DECISIONS").mkdir()
            rfc = src / RFC
            rfc.write_text(RFC_TEXT.format(body="First version."), encoding="utf-8")
            commit_all(src, "add rfc")
            self.assertTrue(approve_document(src, RFC, who="jordan@example.com", expect_hash=doc_hash(rfc))["ok"])
            commit_all(src, "approve")
            rfc.write_text(RFC_TEXT.format(body="Second version."), encoding="utf-8")
            commit_all(src, "edit after approval")

            tmp = Path(td) / "clone"
            tmp.mkdir()
            writer_mod._partial_clone(tmp, f"file://{src}", "main", [*get_export_paths(), RFC])
            work = tmp / "repo"

            self.assertTrue((work / RFC).is_file())
            self.assertFalse((work / "data" / "big.bin").exists())
            promisor = subprocess.run(
                ["git", "config", "remote.origin.promisor"], cwd=work, capture_output=True, text=True
            ).stdout.strip()
            self.assertEqual(promisor, "true")  # file contents really were left out

            doc = run_read_doc(work, RFC)
            self.assertIn("Second version.", doc["body"])
            notes = json.dumps(doc)
            self.assertNotIn("not found in local git history", notes)
            self.assertIn("First version.", notes)


def _gitlab_store(td: str) -> tuple[LensStore, int, int]:
    store = LensStore(Path(td) / "data")
    hid = store.upsert_host(
        "gitlab",
        "GitLab",
        "https://gitlab.example.com",
        "https://gitlab.example.com/api/v4",
        sign_in_mode="A",
        credentials={"client_id": "cid", "client_secret": "csec"},
    )
    pid = store.upsert_project(hid, "group/app", "app")
    return store, hid, pid


class TestGitLabTokenRefresh(unittest.TestCase):
    def test_exchange_and_refresh_return_expiry(self) -> None:
        http = MagicMock()
        http.post.side_effect = [
            _resp(200, {"access_token": "a1", "refresh_token": "r1", "expires_in": 7200, "created_at": 1000}),
            _resp(200, {"access_token": "a2", "refresh_token": "r2", "expires_in": 7200, "created_at": 9000}),
        ]
        gl = GitLabAdapter(credentials={"client_id": "cid", "client_secret": "csec"}, session=http)
        self.assertEqual(gl.exchange_oauth_code_full("code", "https://lens.example.com"), {"access_token": "a1", "refresh_token": "r1", "expires_at": 8200})
        self.assertEqual(gl.refresh_oauth_token("r1", "https://lens.example.com")["access_token"], "a2")
        sent = http.post.call_args.kwargs["data"]
        self.assertEqual(sent["grant_type"], "refresh_token")
        self.assertEqual(sent["refresh_token"], "r1")

    def test_expired_session_token_is_renewed_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store, hid, _ = _gitlab_store(td)
            store.create_session("s1", hid, "alice", "Alice", [], user_token="old", refresh_token="r-old", token_expires_at=int(time.time()) - 10)
            new = {"access_token": "new", "refresh_token": "r-new", "expires_at": int(time.time()) + 7200}
            with patch.object(GitLabAdapter, "refresh_oauth_token", return_value=new) as refresh:
                self.assertEqual(fresh_session_token(store, "s1", "https://lens.example.com"), "new")
                self.assertEqual(fresh_session_token(store, "s1", "https://lens.example.com"), "new")
            refresh.assert_called_once_with("r-old", "https://lens.example.com")
            self.assertEqual(store.get_session_refresh_token("s1"), "r-new")
            store.close()

    def test_valid_token_is_not_renewed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store, hid, _ = _gitlab_store(td)
            store.create_session("s1", hid, "alice", "Alice", [], user_token="ok", refresh_token="r", token_expires_at=int(time.time()) + 3600)
            with patch.object(GitLabAdapter, "refresh_oauth_token") as refresh:
                self.assertEqual(fresh_session_token(store, "s1", ""), "ok")
            refresh.assert_not_called()
            store.close()

    def test_background_sync_renews_borrowed_token_and_tries_next_follower(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store, hid, pid = _gitlab_store(td)
            # bob signed in most recently but his GitLab access no longer works;
            # alice's token has expired and must be renewed.
            store.create_session("s-alice", hid, "alice", "Alice", [], user_token="alice-old", refresh_token="ra", token_expires_at=int(time.time()) - 60)
            store._conn.execute("UPDATE sessions SET created_at='2026-01-01T00:00:00Z' WHERE id='s-alice'")
            store._conn.commit()
            store.create_session("s-bob", hid, "bob", "Bob", [], user_token="bob-revoked")
            store.follow_project(f"{hid}:alice", pid)
            store.follow_project(f"{hid}:bob", pid)
            worker = SyncWorker(store, LensConfig(store))

            tried: list[str] = []

            def fake_repo_info(self, repo_full_name: str, user_token: str = ""):  # noqa: ANN001
                tried.append(user_token)
                if user_token != "alice-new":
                    raise HostError(f"Failed to read GitLab project {repo_full_name} (401)")
                raise HostError("stop: reached with a working token")

            new = {"access_token": "alice-new", "refresh_token": "ra2", "expires_at": int(time.time()) + 7200}
            with patch.object(GitLabAdapter, "get_repo_info", fake_repo_info), patch.object(
                GitLabAdapter, "refresh_oauth_token", return_value=new
            ):
                worker.sync_project(pid)
            self.assertEqual(tried, ["bob-revoked", "alice-new"])
            store.close()

    def test_failure_with_only_expired_borrowed_tokens_explains_fix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store, hid, pid = _gitlab_store(td)
            store.create_session("s1", hid, "alice", "Alice", [], user_token="dead")
            store.follow_project(f"{hid}:alice", pid)
            worker = SyncWorker(store, LensConfig(store))

            def fake_repo_info(self, repo_full_name: str, user_token: str = ""):  # noqa: ANN001
                raise HostError(f"Failed to read GitLab project {repo_full_name} (401)")

            with patch.object(GitLabAdapter, "get_repo_info", fake_repo_info):
                worker.sync_project(pid)
            err = store.get_project(pid)["last_sync_error"]
            self.assertIn("Sign in again", err)
            store.close()


if __name__ == "__main__":
    unittest.main()
