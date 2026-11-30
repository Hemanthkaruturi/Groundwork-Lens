"""Who a feature is waiting on: which open tasks need a person, and how the
people table in PROJECT.md maps emails and handles to one name."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from engine.groundwork_common import parse_project_people, resolve_person
from engine.groundwork_export import export_repo
from tests.helpers import commit_all, create_minimal_gw_repo

VERIFICATION = (
    "## Verification\n"
    "- [ ] **T900** — `groundwork.py verify` passes (format, lint, types, tests)\n"
    "- [ ] **T901** — every FR in the spec maps to at least one completed task\n"
    "- [ ] **T902** — the spec's manual-test section was run by hand and matches\n"
    "- [ ] **T903** — foundation docs updated or explicitly unchanged; `groundwork.py fresh` is clean\n"
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _spec(folder: Path, owner: str = "Maya Chen") -> None:
    _write(folder / "spec.md", f"---\ntitle: X\nrfc: (none)\nowner: {owner}\nstatus: approved\n---\n\n## Summary\nX.\n")


class TestWhichTasksWaitOnAPerson(unittest.TestCase):
    def test_only_by_hand_steps_wait_on_the_owner(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            f = repo / "specs" / "001-building"
            _spec(f)
            _write(f / "tasks.md", "- [x] **T001** — Code\n- [ ] **T002** — Go-live decision (owner)\n\n" + VERIFICATION)
            commit_all(repo, "building")
            item = {it["id"]: it for it in export_repo(repo)["items"]}["001-building"]
            self.assertEqual([w["task"] for w in item["waiting_on"]], ["T002", "T902"])

    def test_a_plan_not_yet_started_waits_on_nobody(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            f = repo / "specs" / "001-planned"
            _spec(f)
            _write(f / "tasks.md", "- [ ] **T001** — [TODO]\n\n" + VERIFICATION)
            commit_all(repo, "planned")
            item = {it["id"]: it for it in export_repo(repo)["items"]}["001-planned"]
            self.assertEqual(item["waiting_on"], [])

    def test_a_named_waiting_on_counts_even_before_building(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = create_minimal_gw_repo(Path(td) / "r")
            f = repo / "specs" / "001-planned"
            _spec(f)
            _write(f / "tasks.md", "- [ ] **T001** — Pick a vendor\n  - **Waiting on:** Maya Chen (vendor quote)\n")
            commit_all(repo, "planned")
            item = {it["id"]: it for it in export_repo(repo)["items"]}["001-planned"]
            self.assertEqual([w["person"] for w in item["waiting_on"]], ["Maya Chen"])


class TestPeopleTable(unittest.TestCase):
    def test_groundwork_template_columns_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(
                repo / "PROJECT.md",
                "# P\n\n## Who works on what\n"
                "| Person | Role | Owns / ask them about | Contact (email / chat handle) |\n"
                "| --- | --- | --- | --- |\n"
                "| Maya Chen | Owner | Everything | maya@example.com · GitHub `mayachen` |\n"
                "| [TODO] | [TODO] | [TODO] | [TODO] |\n\n## Next\n",
            )
            people = parse_project_people(repo)
            self.assertEqual([p["name"] for p in people], ["Maya Chen"])
            self.assertEqual(people[0]["role"], "Owner")
            self.assertEqual(people[0]["contact"], "maya@example.com")
            self.assertIn("mayachen", people[0]["aliases"])
            self.assertNotIn("GitHub", people[0]["aliases"])
            self.assertEqual(resolve_person("maya@example.com", people), "Maya Chen")
            self.assertEqual(resolve_person("mayachen", people), "Maya Chen")

    def test_workspace_repos_use_the_workspace_people(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = create_minimal_gw_repo(Path(td) / "ws", name="ws")
            _write(
                ws / "PROJECT.md",
                "## Who works on what\n| Person | Role | Contact (email / chat handle) |\n| --- | --- | --- |\n"
                "| Maya Chen | Owner | maya@example.com |\n",
            )
            commit_all(ws, "ws")
            app = create_minimal_gw_repo(Path(td) / "app", name="app")
            (app / "PROJECT.md").unlink(missing_ok=True)
            f = app / "specs" / "001-x"
            _spec(f, owner="maya@example.com")
            _write(f / "tasks.md", "- [x] **T001** — Code\n- [ ] **T902** — manual test run by hand\n")
            commit_all(app, "app")
            snap = export_repo(ws, sub_repos=[("app", str(app))])
            item = {it["id"]: it for it in snap["items"]}["app/001-x"]
            self.assertEqual(item["owner"], "Maya Chen")
            self.assertEqual(item["waiting_on"][0]["person"], "Maya Chen")

    def test_older_name_and_contact_columns_still_work(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(
                repo / "PROJECT.md",
                "## Who works on what\n\n| Name | Role | Contact |\n| --- | --- | --- |\n"
                "| Maya Chen | Owner | maya@example.com, mayachen |\n",
            )
            people = parse_project_people(repo)
            self.assertEqual(people[0]["aliases"], ["maya@example.com", "mayachen", "Maya Chen"])


if __name__ == "__main__":
    unittest.main()
