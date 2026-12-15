"""The "Next action" on each item, and contracts waiting for sign-off."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from engine import groundwork_next as NEXT
from engine.groundwork_export import export_repo
from lens.app import create_app
from lens.wsgi import TestClient
from tests.helpers import commit_all, create_minimal_gw_repo

CONTRACT = (
    "---\nid: billing-api\ntitle: Billing API\nprovider: billing\nconsumers: [web]\nversion: 1.0.0\n"
    "status: draft\nprovider_reviewer: Maya Chen\nconsumer_reviewers: [Jordan Reyes]\nsignoffs_required: 2\n---\n\n"
    "# Contract: Billing API\n\n## 1. Provider and consumers\nBilling serves the web app.\n"
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _feature(
    repo: Path, slug: str, tasks: str, spec_extra: str = "", handover: str | None = None, evals: str = "passed"
) -> None:
    f = repo / "specs" / slug
    _write(f / "spec.md", f"---\ntitle: {slug}\nrfc: (none)\nowner: Maya Chen\nstatus: approved\n{spec_extra}---\n\nBody.\n")
    _write(f / "plan.md", "Written.\n")
    _write(f / "evals.md", (f"---\nstatus: {evals}\n---\n\n" if evals else "") + "Written.\n")
    _write(f / "tasks.md", tasks)
    if handover is not None:
        _write(f / "handover.md", handover)


def _items(repo: Path) -> dict[str, dict]:
    commit_all(repo, "work")
    return {it["id"]: it for it in export_repo(repo)["items"]}


class TestFeatureNextAction(unittest.TestCase):
    def test_each_stage_says_what_to_do(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            rfc = "rfc: RFC-0001\n"
            _write(repo / "DECISIONS" / "RFC-0001-x.md", "---\nid: RFC-0001\ntitle: X\nstatus: approved\n---\n\nX.\n")
            _feature(repo, "001-built", "- [x] **T001** — Code\n", rfc)
            _feature(repo, "002-building", "- [x] **T001** — Code\n- [ ] **T002** — Page\n", rfc)
            _feature(repo, "003-skeleton", "- [ ] **T001** — [TODO]\n", rfc)
            _feature(repo, "004-shipped", "- [x] **T001** — Code\n", rfc, handover="# Handover\n\nShipped.\n")
            items = _items(repo)
            self.assertEqual(items["001-built"]["next_action"], "Write the handover: specs/001-built/handover.md.")
            self.assertEqual(items["002-building"]["next_action"], "Next step: T002 Page")
            self.assertEqual(
                items["003-skeleton"]["next_action"],
                "Fill in tasks.md, or delete specs/003-skeleton/ if this work is not going ahead.",
            )
            self.assertEqual(items["004-shipped"]["next_action"], "")
            self.assertEqual(items["002-building"]["stage"], "build")

    def test_task_legend_is_not_an_open_task(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "DECISIONS" / "RFC-0001-x.md", "---\nid: RFC-0001\ntitle: X\nstatus: approved\n---\n\nX.\n")
            _feature(repo, "001-old-format", "- [ ] not started · [~] in progress · [x] done\n\n- [x] **T001** — Code\n", "rfc: RFC-0001\n")
            item = _items(repo)["001-old-format"]
            self.assertEqual(item["progress"]["total"], 1)
            self.assertEqual(item["stage"], "handover")

    def test_spec_written_before_groundwork_is_to_be_classified(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "specs" / "001-old" / "spec.md", "# Spec: Old\n\n**Status:** Approved\n")
            item = _items(repo)["001-old"]
            self.assertTrue(item["legacy"])
            self.assertIn("Written before GroundWork", item["next_action"])
            self.assertIn("adopt-specs", item["next_action"])

    def test_lineage(self) -> None:
        self.assertEqual(NEXT.lineage({}), NEXT.PRE_GROUNDWORK)
        self.assertEqual(NEXT.lineage({"rfc": ""}), NEXT.PLANNED)
        self.assertEqual(NEXT.lineage({"origin": "baseline"}), NEXT.BASELINE)
        self.assertEqual(NEXT.lineage({"origin": "imported", "adoption_state": "pending"}), NEXT.IMPORTED)
        self.assertEqual(NEXT.lineage({"origin": "imported", "adoption_state": "archived"}), NEXT.ARCHIVED)

    def test_bugs(self) -> None:
        self.assertIn("Find the cause", NEXT.bug(stage="open"))
        self.assertEqual(NEXT.bug(stage="fixed", verifier="Maya Chen"), "Maya Chen: check the fix live, then close the bug.")
        self.assertIn("Check the fix live", NEXT.bug(stage="fixed"))  # nobody named: nobody guessed
        self.assertEqual(NEXT.bug(stage="closed"), "")


class TestContracts(unittest.TestCase):
    def test_unsigned_contract_waits_for_both_reviewers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "CONTRACTS" / "billing-api.md", CONTRACT)
            _write(repo / "CONTRACTS" / "old-notes.md", "# Hand-written contract\n")
            commit_all(repo, "contracts")
            snap = export_repo(repo)
            contracts = [it for it in snap["items"] if it["kind"] == "contract"]
            self.assertEqual([c["id"] for c in contracts], ["contracts/billing-api"])
            c = contracts[0]
            self.assertTrue(c["documents"][0]["awaiting_approval"])
            self.assertEqual(c["documents"][0]["still_needed"], ["Maya Chen", "Jordan Reyes"])
            self.assertEqual(c["next_action"], "Sign off (0 of 2 so far): waiting on Maya Chen, Jordan Reyes.")
            self.assertIn("CONTRACTS/billing-api.md", [a["document"] for a in snap["approvals_waiting"]])

    def test_one_reviewer_for_two_sign_offs_is_called_out(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "CONTRACTS" / "billing-api.md", CONTRACT.replace("[Jordan Reyes]", "[Maya Chen]"))
            c = _items(repo)["contracts/billing-api"]
            self.assertIn("name another reviewer", c["next_action"])
            self.assertEqual(c["documents"][0]["still_needed"], ["Maya Chen", "1 more sign-off(s)"])

    def test_unfinished_contract_is_not_ready_for_sign_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "CONTRACTS" / "billing-api.md", CONTRACT + "\n## 2. Operations\n[TODO]\n")
            c = _items(repo)["contracts/billing-api"]
            self.assertFalse(c["documents"][0]["awaiting_approval"])
            self.assertIn("Finish the contract", c["next_action"])


class TestEvalsAfterBuild(unittest.TestCase):
    def test_built_feature_waits_for_its_evals(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _feature(repo, "001-unrun", "- [x] **T001** — Code\n", evals="")
            _feature(repo, "002-draft", "- [x] **T001** — Code\n", evals="draft")
            _feature(repo, "003-failed", "- [x] **T001** — Code\n", evals="failed")
            _feature(repo, "004-passed", "- [x] **T001** — Code\n", evals="passed")
            _feature(repo, "005-half", "- [x] **T001** — Code\n- [ ] **T002** — Page\n", evals="")
            items = _items(repo)
            for slug in ("001-unrun", "002-draft"):
                self.assertEqual(items[slug]["stage"], "verify")
                self.assertEqual(items[slug]["state_plain"], "Built, evals pending")
                self.assertEqual(
                    items[slug]["next_action"], f"Run the evals in specs/{slug}/evals.md, then set its status to passed."
                )
            self.assertEqual(items["003-failed"]["state_plain"], "Built, evals failing")
            self.assertIn("Fix what the evals caught", items["003-failed"]["next_action"])
            self.assertEqual(items["004-passed"]["state_plain"], "Built, being handed over")
            # Evals are run once the build is finished, not while steps are open.
            self.assertEqual(items["005-half"]["stage"], "build")

    def test_handed_over_feature_is_done_whatever_the_evals_say(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _feature(repo, "001-x", "- [x] **T001** — Code\n", handover="# Handover\n\nShipped.\n", evals="")
            self.assertEqual(_items(repo)["001-x"]["stage"], "done")


class TestDoneNeedsNothingLeftToSign(unittest.TestCase):
    def test_handed_over_work_with_a_document_in_review_is_not_done(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _write(repo / "DECISIONS" / "RFC-0001-x.md", "---\nid: RFC-0001\ntitle: X\nstatus: in-review\n---\n\nX.\n")
            _feature(repo, "001-x", "- [x] **T001** — Code\n", "rfc: RFC-0001\n", handover="# Handover\n\nShipped.\n")
            it = _items(repo)["001-x"]
            self.assertEqual(it["stage"], "signoff")
            self.assertEqual(it["state_plain"], "Handed over, waiting for sign-off")
            self.assertTrue(it["next_action"].startswith("Approve RFC-0001"))

    def test_unfinished_handover_is_not_still_being_built(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            _feature(repo, "001-x", "- [x] **T001** — Code\n", handover="---\nstatus: draft\n---\n\n# Handover\n")
            it = _items(repo)["001-x"]
            self.assertEqual(it["stage"], "handover")
            self.assertEqual(it["state_plain"], "Built, being handed over")
            self.assertEqual(it["next_action"], "Finish the handover: specs/001-x/handover.md.")


class TestPages(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self.app = create_app(td / "data", start_worker=False)
        self.client = TestClient(self.app)
        self.client.get("/demo", follow_redirects=True)
        host_root = td / "host"
        repo = create_minimal_gw_repo(host_root / "brain", name="brain")
        (repo / ".groundwork" / "config.json").write_text(json.dumps({"kind": "repo", "name": "brain"}), encoding="utf-8")
        _feature(repo, "001-built", "- [x] **T001** — Code\n")
        _write(repo / "CONTRACTS" / "billing-api.md", CONTRACT)
        commit_all(repo, "init")
        store = self.app.ctx.store
        hid = store.upsert_host("local", "Local", str(host_root), str(host_root))
        self.pid = store.upsert_project(hid, "brain", "brain")
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)

    def tearDown(self) -> None:
        self.app.ctx.close()
        self._td.cleanup()

    def test_project_page_shows_next_actions_and_contracts(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}")
        self.assertEqual(status, 200)
        html = body.decode()
        self.assertIn("Write the handover: specs/001-built/handover.md.", html)
        self.assertIn("CONTRACTS/billing-api.md", html)

    def test_item_page_shows_the_next_action(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}/item/contracts%2Fbilling-api")
        self.assertEqual(status, 200)
        html = body.decode()
        self.assertIn("Next action", html)
        self.assertIn("waiting on Maya Chen, Jordan Reyes", html)

    def test_contract_can_be_read_and_signed_off(self) -> None:
        status, _, body = self.client.get(
            f"/projects/{self.pid}/doc?path=CONTRACTS%2Fbilling-api.md&repo=brain&ref=main&pr=0"
        )
        self.assertEqual(status, 200)
        self.assertIn(">Approve</button>", body.decode())


if __name__ == "__main__":
    unittest.main()


class TestInProgressSection(unittest.TestCase):
    """RFCs between interview and spec, and features being planned, built or checked."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self.app = create_app(td / "data", start_worker=False)
        self.client = TestClient(self.app)
        self.client.get("/demo", follow_redirects=True)
        host_root = td / "host"
        repo = create_minimal_gw_repo(host_root / "brain", name="brain")
        (repo / ".groundwork" / "config.json").write_text(json.dumps({"kind": "repo", "name": "brain"}), encoding="utf-8")
        dec = repo / "DECISIONS"
        # Approved, no spec yet: the next step is the spec.
        _write(dec / "RFC-0001-export.md", "---\nid: RFC-0001\ntitle: Export to CSV\nstatus: approved\n---\n\nX.\n")
        # Approved and carried on by a spec: tracked by the spec, not twice.
        _write(dec / "RFC-0002-alerts.md", "---\nid: RFC-0002\ntitle: Alerts RFC\nstatus: approved\n---\n\nX.\n")
        # Sent for sign-off: under Ready for approval, not In progress.
        _write(dec / "RFC-0003-sso.md", "---\nid: RFC-0003\ntitle: Single sign-on\nstatus: in-review\n---\n\nX.\n")
        _feature(repo, "001-alerts", "- [x] **T001** — Code\n", "rfc: RFC-0002\n", evals="")
        commit_all(repo, "init")
        # Approve RFC-0001 and RFC-0002 through the engine's own record.
        from engine.groundwork_common import save_approvals
        from tests.helpers import doc_hash

        save_approvals(
            repo,
            {
                rel: {"hash": doc_hash(repo / rel), "signers": [{"who": "Maya Chen", "when": "2026-11-20T12:00:00Z"}]}
                for rel in ("DECISIONS/RFC-0001-export.md", "DECISIONS/RFC-0002-alerts.md")
            },
        )
        commit_all(repo, "approve")
        store = self.app.ctx.store
        hid = store.upsert_host("local", "Local", str(host_root), str(host_root))
        self.pid = store.upsert_project(hid, "brain", "brain")
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)

    def tearDown(self) -> None:
        self.app.ctx.close()
        self._td.cleanup()

    def _section(self, html: str, anchor: str) -> str:
        start = html.index(f'id="{anchor}"')
        end = html.index("</details>", start)
        return html[start:end]

    def test_in_progress_lists_approved_rfc_and_built_feature(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}")
        self.assertEqual(status, 200)
        html = body.decode()
        progress = self._section(html, "building")
        self.assertIn("In progress", progress)
        self.assertIn("Export to CSV", progress)
        self.assertIn("Write the spec for it.", progress)
        self.assertIn("Built, evals pending", progress)
        self.assertNotIn("Alerts RFC", progress)
        self.assertNotIn("Single sign-on", progress)
        self.assertIn("Single sign-on", self._section(html, "approvals"))
        self.assertNotIn("Being built", html)

    def test_rfc_row_opens_its_item_page(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}/item/RFC-0001?ref=main")
        self.assertEqual(status, 200)
        html = body.decode()
        self.assertIn("Export to CSV", html)
        self.assertIn("Write the spec for it.", html)
