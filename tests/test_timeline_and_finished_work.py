"""Timelines read the plugin's ledger format and show when things happened,
all shipped work is listed however old, and inner pages have a way back."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from engine.groundwork_common import normalize_ledger_event, normalize_ledger_time
from engine.groundwork_export import export_repo
from lens.snapshot_merge import merge_project_snapshots, timeline_rows
from tests.helpers import commit_all
from tests.test_approvals_and_navigation import LocalProjectCase, _write

# Lines exactly as the GroundWork plugin writes them.
PLUGIN_LEDGER = [
    {"ts": "2026-10-10T08:35:35+0000", "event": "created", "ref": "002-finished", "by": "Maya Chen"},
    {"ts": "2026-10-10T08:42:55+0000", "event": "owner", "ref": "002-finished", "by": "Maya Chen", "who": ["Sam Ortiz"]},
    {"ts": "2026-10-11T09:00:00+0530", "event": "handover", "ref": "002-finished", "by": "Maya Chen", "via": "devin", "who": ["Sam Ortiz"]},
]


class TestLedgerFormats(unittest.TestCase):
    def test_plugin_timestamps_become_iso_utc(self) -> None:
        self.assertEqual(normalize_ledger_time("2026-10-10T08:35:35+0000"), "2026-10-10T08:35:35Z")
        self.assertEqual(normalize_ledger_time("2026-10-11T09:00:00+0530"), "2026-10-11T03:30:00Z")
        self.assertEqual(normalize_ledger_time("2026-11-26T09:00:00Z"), "2026-11-26T09:00:00Z")
        self.assertEqual(normalize_ledger_time(""), "")

    def test_plugin_event_names_actor_and_subjects(self) -> None:
        ev = normalize_ledger_event(PLUGIN_LEDGER[1])
        self.assertEqual(ev["type"], "owner")
        self.assertEqual(ev["item"], "002-finished")
        self.assertEqual(ev["who"], "Maya Chen")
        self.assertEqual(ev["subjects"], ["Sam Ortiz"])
        self.assertEqual(ev["at"], "2026-10-10T08:42:55Z")

    def test_lens_event_keeps_its_meaning(self) -> None:
        ev = normalize_ledger_event({"at": "2026-11-26T09:00:00Z", "type": "approved", "item": "x", "who": "Maya Chen"})
        self.assertEqual((ev["who"], ev["type"], ev["subjects"]), ("Maya Chen", "approved", []))


class TestTimelineRows(unittest.TestCase):
    def test_rows_have_time_actor_and_action(self) -> None:
        rows = timeline_rows(
            [
                {"at": "2026-10-10T08:42:55Z", "type": "owner", "item": "a", "who": "Maya", "source": "ledger", "detail": "Owner: Sam"},
                {"at": "2026-10-12T08:00:00Z", "type": "commit", "item": "a", "who": "Sam", "source": "git", "via": "devin"},
                {"at": "2026-10-12T08:00:00Z", "type": "commit", "item": "other", "who": "Sam", "source": "git"},
            ],
            {"a"},
        )
        self.assertEqual([r["type"] for r in rows], ["commit", "owner"])  # newest first, only this item
        self.assertEqual(rows[1]["when"], "10 Oct 2026, 08:42 UTC")
        self.assertEqual(rows[1]["action"], "set who owns it")
        self.assertEqual(rows[0]["actor_display"], "Sam, using Devin")

    def test_old_snapshot_list_names_are_cleaned(self) -> None:
        rows = timeline_rows([{"at": "", "type": "event", "item": "a", "who": "['Stuti G']", "source": "ledger"}], {"a"})
        self.assertEqual(rows[0]["who"], "Stuti G")
        self.assertEqual(rows[0]["when"], "")


class TestFinishedWorkAndNavigation(LocalProjectCase):
    def setUp(self) -> None:
        super().setUp()
        _write(
            self.repo / ".groundwork" / "ledger.jsonl",
            "\n".join(json.dumps(line) for line in PLUGIN_LEDGER) + "\n",
        )
        # Finished work whose last change is months old.
        old = self.repo / "specs" / "004-old"
        _write(old / "spec.md", "---\ntitle: Old work\nrfc: RFC-0004\nowner: Maya Chen\nstatus: approved\n---\n\n## Summary\nOld.\n")
        _write(old / "tasks.md", "---\ntitle: Old tasks\n---\n\n- [x] T1 do it\n- [x] T2 check it\n")
        _write(old / "handover.md", "# Handover\n\nShipped.\n")
        commit_all(self.repo, "old work and ledger", date="2026-08-01T12:00:00Z")
        self.app.ctx.sync_worker.sync_project(self.pid, force=True)

    def test_export_reads_plugin_ledger(self) -> None:
        events = [e for e in export_repo(self.repo)["events"] if e["source"] == "ledger"]
        owner = next(e for e in events if e["type"] == "owner")
        self.assertEqual(owner["at"], "2026-10-10T08:42:55Z")
        self.assertEqual(owner["who"], "Maya Chen")
        self.assertEqual(owner["detail"], "Owner: Sam Ortiz")

    def test_item_timeline_shows_dates_and_who_did_what(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}/item/002-finished")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('datetime="2026-10-10T08:42:55Z"', html)
        self.assertIn("10 Oct 2026, 08:42 UTC", html)
        self.assertIn("<strong>Maya Chen</strong> set who owns it", html)
        self.assertIn("Owner: Sam Ortiz", html)
        self.assertNotIn("[&#39;", html)

    def test_all_shipped_work_is_in_one_section(self) -> None:
        status, _, body = self.client.get(f"/projects/{self.pid}")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn('id="shipped" class="section-head">Shipped <span', html)
        shipped = html[html.index('id="shipped"') : html.index("</details>", html.index('id="shipped"'))]
        # Months-old work is listed with the recent one, newest first.
        self.assertIn("Old work", shipped)
        self.assertLess(shipped.index("002-finished"), shipped.index("004-old"))
        self.assertNotIn("Finished earlier", html)
        self.assertNotIn("Shipped recently", html)

    def test_overview_counts_shipped_features(self) -> None:
        proj = self.store.get_project(self.pid)
        vm = merge_project_snapshots(proj, self.store.get_latest_snapshot(self.pid, "main"), [])
        self.assertEqual(vm["counts"]["shipped"], 2)
        status, _, body = self.client.get("/portfolio")
        self.assertEqual(status, 200)
        self.assertIn("<span>Shipped</span>", body.decode("utf-8"))

    def test_inner_pages_have_a_back_button(self) -> None:
        pages = {
            f"/projects/{self.pid}/item/002-finished": f"/projects/{self.pid}",
            f"/projects/{self.pid}/doc?path=specs%2F003-live%2Fplan.md&ref=main": f"/projects/{self.pid}",
            "/projects/select": "/portfolio",
        }
        for url, fallback in pages.items():
            status, _, body = self.client.get(url)
            self.assertEqual(status, 200, url)
            self.assertIn(f'class="back-link" href="{fallback}" data-back', body.decode("utf-8"), url)

    def test_item_page_breadcrumb_names_the_item(self) -> None:
        _, _, body = self.client.get(f"/projects/{self.pid}/item/004-old")
        self.assertIn('class="crumb-current" aria-current="page">Old work</span>', body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
