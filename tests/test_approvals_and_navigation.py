"""What counts as "Ready for approval", reading documents of repos without a
configured name, and the project page's Back link and foldable sections."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from engine.groundwork_board import build_board, format_board_text
from engine.groundwork_export import export_repo
from lens.app import create_app
from lens.wsgi import TestClient
from tests.helpers import commit_all, create_minimal_gw_repo


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _add_specs(repo: Path) -> None:
    # 002 is finished: approved spec, handover written (no front matter), and
    # plan/tasks that never got an approval record. None of it waits on anyone.
    done = repo / "specs" / "002-finished"
    _write(done / "spec.md", "---\ntitle: Finished\nrfc: RFC-0002\nowner: Maya Chen\nstatus: approved\n---\n\n## Summary\nDone.\n")
    _write(done / "plan.md", "---\ntitle: Finished plan\nowner: Maya Chen\n---\n\nPlan.\n")
    _write(done / "tasks.md", "---\ntitle: Finished tasks\nowner: Maya Chen\n---\n\n- [x] T1 do it\n")
    _write(done / "handover.md", "# Handover\n\nShipped.\n")
    # 003 is still being planned: its spec was never signed off (the status line
    # is only a courtesy), and the author asked for sign-off on the plan.
    live = repo / "specs" / "003-live"
    _write(live / "spec.md", "---\ntitle: Live\nrfc: RFC-0003\nowner: Maya Chen\nstatus: approved\n---\n\n## Summary\nLive.\n")
    _write(live / "plan.md", "---\ntitle: Live plan\nowner: Maya Chen\nstatus: in-review\n---\n\nPlan.\n")


class TestReadyForApproval(unittest.TestCase):
    def test_only_documents_asked_for_sign_off_are_waiting(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _add_specs(repo)
            commit_all(repo, "specs")

            snap = export_repo(repo)
            waiting = [a["document"] for a in snap["approvals_waiting"]]
            self.assertEqual(waiting, ["specs/003-live/spec.md", "specs/003-live/plan.md"])

            by_id = {it["id"]: it for it in snap["items"]}
            self.assertEqual(by_id["002-finished"]["stage"], "done")
            docs = {d["path"]: d for d in by_id["002-finished"]["documents"]}
            self.assertEqual(docs["specs/002-finished/plan.md"]["approval"], "draft")
            self.assertFalse(docs["specs/002-finished/plan.md"]["awaiting_approval"])

            text = format_board_text(build_board(repo))
            self.assertIn("Ready for approval:", text)
            self.assertIn("specs/003-live/plan.md", text)
            self.assertNotIn("specs/002-finished/plan.md", text)

    def test_finished_draft_rfc_and_spec_wait_for_their_first_approval(self) -> None:
        # The plugin never writes "in-review" on a new document: a finished RFC
        # waiting for its first /approve is a draft, and must still be listed.
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(
                repo / "DECISIONS" / "RFC-0009-new.md",
                "---\nid: RFC-0009\ntitle: New idea\nowner: Maya Chen\nstatus: draft\n---\n\n## 1. Summary\nNew.\n",
            )
            _write(
                repo / "DECISIONS" / "RFC-0010-unfinished.md",
                "---\nid: RFC-0010\ntitle: Unfinished\nowner: Maya Chen\nstatus: draft\n---\n\n## 1. Summary\n[TODO] write it\n",
            )
            commit_all(repo, "rfcs")
            waiting = [a["document"] for a in export_repo(repo)["approvals_waiting"]]
            self.assertIn("DECISIONS/RFC-0009-new.md", waiting)
            self.assertNotIn("DECISIONS/RFC-0010-unfinished.md", waiting)

    def test_handover_still_being_written_is_not_done(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _add_specs(repo)
            _write(repo / "specs" / "003-live" / "handover.md", "---\nstatus: draft\n---\n\nWriting.\n")
            commit_all(repo, "specs")
            by_id = {it["id"]: it for it in export_repo(repo)["items"]}
            self.assertNotEqual(by_id["003-live"]["stage"], "done")


class LocalProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self.app = create_app(td / "data", start_worker=False)
        self.client = TestClient(self.app)
        self.client.get("/demo", follow_redirects=True)
        host_root = td / "host"
        self.repo = create_minimal_gw_repo(host_root / "brain", name="brain")
        # Like many real repos, the config has no "name".
        (self.repo / ".groundwork" / "config.json").write_text(json.dumps({"kind": "repo"}), encoding="utf-8")
        _add_specs(self.repo)
        commit_all(self.repo, "init")
        self.store = self.app.ctx.store
        hid = self.store.upsert_host("local", "Local", str(host_root), str(host_root))
        self.pid = self.store.upsert_project(hid, "brain", "brain")
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)

    def tearDown(self) -> None:
        self.app.ctx.close()
        self._td.cleanup()


class TestDocumentOfUnnamedRepo(LocalProjectCase):
    def test_items_are_named_after_the_repo(self) -> None:
        snap = self.store.get_latest_snapshot(self.pid, "main")
        repos = {it["repo"] for it in snap["data"]["items"]}
        self.assertEqual(repos, {"brain"})

    def test_document_opens_even_with_an_old_repo_label(self) -> None:
        # Snapshots saved before the fix label items "main" (the temp folder name).
        for label in ("brain", "main"):
            status, headers, body = self.client.get(
                f"/projects/{self.pid}/doc?path=specs%2F003-live%2Fplan.md&repo={label}&ref=main"
            )
            self.assertEqual(status, 200, (label, headers))
            self.assertIn("Live plan", body.decode("utf-8"))


class TestProjectPageNavigation(LocalProjectCase):
    def test_counts_back_link_and_folds(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('class="back-link" href="/portfolio"', html)
        self.assertRegex(html, r'id="approvals" class="section-head">Ready for approval <span class="section-count">2</span>')
        self.assertNotIn(">Draft<", html)
        for fold in ("waiting", "approvals", "building", "bugs", "shipped", "requests"):
            self.assertIn(f'data-fold="{fold}" open', html)

    def test_request_forms_link_back_to_the_project(self) -> None:
        for kind in ("feature", "bug"):
            status, _, body = self.client.get(f"/projects/{self.pid}/request/{kind}")
            self.assertEqual(status, 200)
            self.assertTrue(re.search(rf'class="back-link" href="/projects/{self.pid}"', body.decode("utf-8")))


if __name__ == "__main__":
    unittest.main()
