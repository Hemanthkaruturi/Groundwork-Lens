"""What the bundled export says is in progress (GroundWork issues #10, #11, #22, #26)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from engine.groundwork_common import save_approvals
from engine.groundwork_export import export_repo
from tests.helpers import commit_all, create_minimal_gw_repo, doc_hash


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rfc(root: Path, rid: str, slug: str, extra: str = "") -> str:
    rel = f"DECISIONS/{rid}-{slug}.md"
    _write(root / rel, f"---\nid: {rid}\ntitle: {slug.title()}\nstatus: approved\n{extra}---\n\nX.\n")
    return rel


def _approve(root: Path, rels: list[str]) -> None:
    save_approvals(
        root,
        {r: {"hash": doc_hash(root / r), "signers": [{"who": "Maya Chen", "when": "2026-11-20T12:00:00Z"}]} for r in rels},
    )


class WorkspaceRfcLinks(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        root = Path(self._td.name)
        self.ws = create_minimal_gw_repo(root / "ws", "ws")
        (self.ws / ".groundwork" / "config.json").write_text(json.dumps({"name": "ws", "kind": "workspace"}))
        self.api = create_minimal_gw_repo(root / "api", "api")

    def export(self) -> dict[str, dict]:
        for r in (self.ws, self.api):
            commit_all(r, "state")
        snap = export_repo(self.ws, sub_repos=[("api", self.api)])
        self.assertNotIn("_ws_rfc_refs", snap)
        return {it["id"]: it for it in snap["items"]}

    def spec(self, rfc: str, changes: str = "") -> None:
        _write(
            self.api / "specs/001-search/spec.md",
            f"---\nid: 001-search\ntitle: Search\nrfc: {rfc}\n---\n\n# Spec\n\nText.\n{changes}",
        )

    def test_a_repo_rfc_with_the_same_number_does_not_claim_the_workspace_rfc(self) -> None:
        _approve(self.ws, [_rfc(self.ws, "RFC-0001", "platform")])
        _approve(self.api, [_rfc(self.api, "RFC-0001", "search")])
        self.spec("RFC-0001")
        it = self.export()["RFC-0001"]
        self.assertEqual(it["rfc"], "workspace/RFC-0001")
        self.assertEqual(it["next_action"], "Write the spec for it.")

    def test_a_child_rfc_carries_the_workspace_rfc_on(self) -> None:
        _approve(self.ws, [_rfc(self.ws, "RFC-0001", "platform")])
        _approve(self.api, [_rfc(self.api, "RFC-0001", "search", "parent: workspace/RFC-0001\n")])
        self.spec("RFC-0001")
        self.assertNotIn("RFC-0001", self.export())

    def test_a_spec_amended_for_a_workspace_rfc_delivers_it(self) -> None:
        _approve(self.ws, [_rfc(self.ws, "RFC-0001", "platform"), _rfc(self.ws, "RFC-0002", "limits")])
        _approve(self.api, [_rfc(self.api, "RFC-0001", "search", "parent: workspace/RFC-0001\n")])
        self.spec("RFC-0001", "\n## Changes\n\n- 2026-12-14: limits per workspace/RFC-0002.\n")
        items = self.export()
        self.assertNotIn("RFC-0002", items)
        self.assertEqual(items["api/001-search"]["delivers_rfcs"], ["workspace/RFC-0002"])

    def test_workspace_rfc_written_with_a_space_is_not_the_repos_own(self) -> None:
        # GroundWork #27: the repo holds an unrelated RFC-0002 of its own
        _approve(self.ws, [_rfc(self.ws, "RFC-0001", "platform"), _rfc(self.ws, "RFC-0002", "limits")])
        _approve(
            self.api,
            [_rfc(self.api, "RFC-0001", "search", "parent: workspace/RFC-0001\n"), _rfc(self.api, "RFC-0002", "other")],
        )
        self.spec("RFC-0001", "\n## Changes\n\n- 2026-12-14: Amended for limits (workspace RFC-0002, approved).\n")
        items = self.export()
        self.assertNotIn("RFC-0002", items)
        self.assertEqual(items["api/001-search"]["delivers_rfcs"], ["workspace/RFC-0002"])

    def test_delivers_rfcs_front_matter_links_a_workspace_rfc(self) -> None:
        _approve(self.ws, [_rfc(self.ws, "RFC-0001", "platform"), _rfc(self.ws, "RFC-0002", "limits")])
        _approve(self.api, [_rfc(self.api, "RFC-0001", "search", "parent: workspace/RFC-0001\n")])
        _write(
            self.api / "specs/001-search/spec.md",
            "---\nid: 001-search\nrfc: RFC-0001\ndelivers_rfcs: [workspace/RFC-0002]\n---\n\n# Spec\n",
        )
        items = self.export()
        self.assertNotIn("RFC-0002", items)
        self.assertEqual(items["api/001-search"]["delivers_rfcs"], ["workspace/RFC-0002"])


class ItemStates(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.repo = create_minimal_gw_repo(Path(self._td.name) / "r")

    def items(self) -> dict[str, dict]:
        commit_all(self.repo, "state")
        return {it["id"]: it for it in export_repo(self.repo)["items"]}

    def test_an_archived_import_is_never_in_progress_even_with_an_rfc(self) -> None:
        _write(
            self.repo / "specs/003-old/spec.md",
            "---\nid: 003-old\nrfc: RFC-0003\norigin: imported\nadoption_state: archived\n---\n\n# Old\n",
        )
        _write(self.repo / "specs/003-old/tasks.md", "- [x] **T001** — a\n- [ ] **T002** — b\n")
        it = self.items()["003-old"]
        self.assertTrue(it["legacy"])
        self.assertEqual((it["stage"], it["waiting_on"], it["next_action"]), ("archived", [], ""))

    def test_a_fixed_bug_needs_live_verification_and_names_only_a_recorded_person(self) -> None:
        bug = self.repo / "bugs/001-crash.md"
        _write(bug, "---\nid: 001-crash\ntitle: Crash\nstatus: fixed\nreported_by: Jordan Reyes\n---\n\n# Bug\n")
        it = self.items()["bugs/001-crash"]
        self.assertTrue(it["needs_verification"])
        self.assertEqual(it["state_plain"], "Fixed, needs live verification")
        self.assertEqual(it["waiting_on"], [])
        _write(bug, bug.read_text().replace("status: fixed\n", "status: fixed\nverify_by: Maya Chen\n"))
        w = self.items()["bugs/001-crash"]["waiting_on"]
        self.assertEqual([(x["person"], x["inferred"]) for x in w], [("Maya Chen", False)])


if __name__ == "__main__":
    unittest.main()
