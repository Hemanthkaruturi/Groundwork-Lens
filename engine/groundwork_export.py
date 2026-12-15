"""GroundWork JSON snapshot exporter (schema_version 1.0)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from engine import ENGINE_VERSION, EXPORT_REVISION, SCHEMA_VERSION
from engine.groundwork_approve import awaits_approval, evaluate_document
from engine.groundwork_check import is_legacy_spec, MANUAL_TASK_RE, parse_tasks_lines, run_check
from engine.groundwork_common import (
    PLACEHOLDER,
    FrontMatterError,
    extract_section,
    load_approvals,
    load_config,
    load_ledger,
    normalize_ledger_time,
    parse_project_people,
    resolve_person,
    split_front_matter,
    utc_now_iso,
)
from engine import groundwork_next as NEXT
from engine.groundwork_doctor import run_doctor
from engine.groundwork_git import get_head_commit, last_commit_date_for_paths, link_commits, scan_git_history
from engine.groundwork_requests import parse_request_questions
from engine.groundwork_secrets import redact_lines


# Front-matter fields that make a file in CONTRACTS/ a GroundWork contract; a
# contract written by hand before GroundWork has none and is left alone.
CONTRACT_FIELDS = ("id", "title", "provider", "consumers", "version", "status", "signoffs_required")


def split_front_matter_safe(path: Path) -> tuple[dict[str, Any], str]:
    """(front matter, body) of a file, or ({}, text) when its front matter cannot be read."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        return split_front_matter(text)
    except FrontMatterError:
        return {}, text


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value or "").strip().strip("[]")
    return [v.strip() for v in text.split(",") if v.strip()]

EXPORT_PATHS = [
    "DECISIONS/",
    "specs/",
    "bugs/",
    "requests/",
    ".groundwork/",
    "PROJECT.md",
    "ARCHITECTURE.md",
    "AGENTS.md",
    "CONSTITUTION.md",
    "CONTRACTS/",
    ".gitmodules",
]


def _parse_log_notes(log_text: str) -> list[dict[str, str]]:
    notes: list[dict[str, str]] = []
    for raw in (log_text or "").replace("\r\n", "\n").splitlines():
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"^(?:[-*]\s+|#{2,3}\s+)?(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?)\s*[—–:-]?\s*(.+)$", s)
        if m:
            at = m.group(1).strip()
            if len(at) == 10:
                at = f"{at}T00:00:00Z"
            elif " " in at and "T" not in at:
                at = at.replace(" ", "T")
                if not at.endswith("Z") and "+" not in at[10:]:
                    at += "Z"
            txt = redact_lines(m.group(2).strip())
            if txt:
                notes.append({"at": at, "text": txt})
    return notes


def _parse_changes_md(changes_text: str, people: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for raw in (changes_text or "").replace("\r\n", "\n").splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("|---"):
            continue
        # Match bullet format: - 2026-11-07 by Maya (via claude-code): summary
        bm = re.match(
            r"^[-*]\s+(\d{4}-\d{2}-\d{2}(?:T[0-9:+-]+Z?)?)\s+(?:by\s+([^(:]+?))?(?:\s*\(via\s+([^)]+)\))?\s*[:—–-]\s*(.+)$",
            s,
            re.IGNORECASE,
        )
        if bm:
            at = bm.group(1).strip()
            if len(at) == 10:
                at += "T00:00:00Z"
            who = resolve_person((bm.group(2) or "Unknown").strip(), people)
            via = (bm.group(3) or "").strip()
            summary = redact_lines(bm.group(4).strip())
            row: dict[str, str] = {"at": at, "who": who, "summary": summary}
            if via:
                row["via"] = via
            rows.append(row)
            continue
        # Simple dated bullet: - 2026-11-07: summary (via claude-code)
        sm = re.match(r"^[-*]\s+(\d{4}-\d{2}-\d{2})\s*[:—–-]\s*(.+)$", s)
        if sm:
            txt = sm.group(2).strip()
            via = ""
            vm = re.search(r"\(via\s+([^)]+)\)\s*$", txt, re.IGNORECASE)
            if vm:
                via = vm.group(1).strip()
                txt = txt[: vm.start()].strip()
            row = {"at": f"{sm.group(1)}T00:00:00Z", "who": "Owner", "summary": redact_lines(txt)}
            if via:
                row["via"] = via
            rows.append(row)
    return rows


def _extract_interview_rows(body: str) -> list[str]:
    sec = extract_section(body, r"interview")
    if not sec:
        return []
    rows = []
    for line in sec.splitlines():
        s = line.strip()
        if s.startswith("|") and not re.match(r"^\|\s*-+", s) and not re.match(r"^\|\s*question\b", s, re.IGNORECASE):
            rows.append(s)
        elif re.match(r"^[-*]\s+", s):
            rows.append(s)
    return rows


def _parse_request_fields(kind: str, body: str) -> dict[str, str]:
    if kind == "feature":
        return {
            "need": redact_lines(extract_section(body, r"what is needed")),
            "done_looks_like": redact_lines(extract_section(body, r'what "done" would look like')),
            "why_now": redact_lines(extract_section(body, r"why now")),
            "product_area": redact_lines(extract_section(body, r"product area")),
        }
    return {
        "expected": redact_lines(extract_section(body, r"what i expected")),
        "actual": redact_lines(extract_section(body, r"what happened instead")),
        "where_when": redact_lines(extract_section(body, r"where and when")),
        "severity": redact_lines(extract_section(body, r"severity")),
        "links": redact_lines(extract_section(body, r"links")),
        "product_area": redact_lines(extract_section(body, r"product area")),
    }


def _enrich_people_aliases(
    repo: Path,
    people: list[dict[str, Any]],
    approvals: dict[str, Any],
    ledger: list[dict[str, Any]],
    commits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enrich people[].aliases with emails and git logins observed in records."""
    by_name = {p["name"].lower(): p for p in people}

    def _add_alias_to_match(candidate: str, extra: str = "") -> None:
        c = (candidate or "").strip()
        if not c:
            return
        low = c.lower()
        for p in people:
            aliases_low = [a.lower() for a in p["aliases"]]
            if p["name"].lower() == low or low in aliases_low:
                if extra and extra not in p["aliases"]:
                    p["aliases"].append(extra)
                return
        # Heuristic: match git author email local part or name without spaces
        compact = re.sub(r"\s+", "", low)
        for p in people:
            p_compact = re.sub(r"\s+", "", p["name"].lower())
            if compact == p_compact:
                if c not in p["aliases"]:
                    p["aliases"].append(c)
                if extra and extra not in p["aliases"]:
                    p["aliases"].append(extra)
                return

    for rec in approvals.values():
        if isinstance(rec, dict):
            for s in rec.get("signers", []):
                if isinstance(s, dict) and s.get("who"):
                    _add_alias_to_match(str(s["who"]))
    for ev in ledger:
        for name in [ev.get("who"), *(ev.get("subjects") or [])]:
            if name:
                _add_alias_to_match(str(name))
    for c in commits:
        author = c.get("author", "")
        email = c.get("email", "")
        if author:
            _add_alias_to_match(author, email)
        if email:
            _add_alias_to_match(email, author)

    return list(by_name.values())


def _ledger_item_id(ref: str, id_prefix: str) -> str:
    """The export item id a ledger ref points at.

    The plugin records an RFC by its file stem ("RFC-0001-run-button"); the export
    names the RFC item "RFC-0001". In a workspace, a sub-repo's ids carry its prefix.
    """
    m = re.match(r"^(RFC-\d+)-", ref)
    if m:
        ref = m.group(1)
    if id_prefix and ref and not ref.startswith(id_prefix):
        ref = f"{id_prefix}{ref}"
    return ref


_LEDGER_SUBJECT_LABELS = {
    "owner": "Owner: {names}",
    "requested": "Asked for by {names}",
    "support": "Support: {names}",
    "handover": "Handed over to {names}",
    "reported": "Reported by {names}",
}


def _ledger_detail(ev: dict[str, Any], people: list[dict[str, Any]]) -> str:
    """One plain sentence for what a ledger event recorded, beyond who did it."""
    parts: list[str] = []
    names = ", ".join(resolve_person(n, people) for n in ev.get("subjects") or [])
    if names:
        parts.append(_LEDGER_SUBJECT_LABELS.get(ev["type"], "{names}").format(names=names))
    if ev.get("env") or ev.get("version"):
        where = f"to {ev['env']}" if ev.get("env") else ""
        ver = f"version {ev['version']}" if ev.get("version") else ""
        parts.append(" ".join(p for p in ("Deployed", where, ver) if p))
    if ev.get("text"):
        parts.append(redact_lines(str(ev["text"])))
    return ". ".join(parts)


def _plain_state_for_docs_stale(docs: list[dict[str, Any]]) -> bool:
    return any(d.get("approval") == "stale" for d in docs)


def _format_names(names: list[str]) -> str:
    clean = [n for n in names if n]
    if not clean:
        return "reviewers"
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + f", and {clean[-1]}"


def _export_single_repo(
    repo: Path,
    repo_name: str,
    source_ref: str = "main",
    workspace_repo: Path | None = None,
    id_prefix: str = "",
    workspace_root: bool = False,
) -> dict[str, Any]:
    """Export one repository's GroundWork state. ``workspace_root``: this is the workspace itself."""
    cfg = load_config(repo)
    if not repo_name:
        repo_name = str(cfg.get("name") or repo.name)

    short_sha, _ = get_head_commit(repo)
    file_dates, commits = scan_git_history(repo)
    people = parse_project_people(repo)
    if workspace_repo is not None:
        # A workspace's repos usually list nobody themselves; the workspace's
        # PROJECT.md names the people for all of them.
        known = {p["name"].lower() for p in people}
        people += [p for p in parse_project_people(workspace_repo) if p["name"].lower() not in known]
    approvals = load_approvals(repo)
    ledger = load_ledger(repo)
    people = _enrich_people_aliases(repo, people, approvals, ledger, commits)

    doctor_block = run_doctor(repo)
    check_res = run_check(repo)

    items: list[dict[str, Any]] = []
    approvals_waiting: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    for ev in ledger:
        ev_copy = {
            "at": ev["at"],
            "type": ev["type"],
            "item": _ledger_item_id(ev["item"], id_prefix),
            "who": resolve_person(ev["who"], people),
            "source": "ledger",
        }
        detail = _ledger_detail(ev, people)
        if detail:
            ev_copy["detail"] = detail
        if ev.get("via"):
            ev_copy["via"] = str(ev["via"])
        events.append(ev_copy)

    # Index RFCs
    rfc_by_id: dict[str, dict[str, Any]] = {}
    # Workspace RFCs this repo carries on (GroundWork issues #10, #11): a child RFC's `parent:` or
    # `request_source:`, a spec citing `workspace/RFC-…`, or a spec whose Changes section names one.
    ws_refs: set[str] = set()
    dec_dir = repo / "DECISIONS"
    if dec_dir.is_dir():
        for rfc_path in sorted(dec_dir.glob("RFC-*.md")):
            rel = rfc_path.relative_to(repo).as_posix()
            try:
                meta, body = split_front_matter(rfc_path.read_text(encoding="utf-8"))
            except FrontMatterError:
                continue
            rfc_id = str(meta.get("id") or "").strip()
            if not rfc_id:
                m = re.match(r"^(RFC-\d+)", rfc_path.name)
                rfc_id = m.group(1) if m else rfc_path.stem
            doc_eval = evaluate_document(
                repo, rel, approvals_data=approvals, people=people, workspace_repo=workspace_repo
            )
            doc_summary = {k: v for k, v in doc_eval.items() if k != "meta"}
            summary_txt = redact_lines(extract_section(body, r"^(?:1\.?\s*)?summary\b"))
            need_txt = redact_lines(
                extract_section(body, r"^(?:3\.?\s*)?done means\b")
                or extract_section(body, r"^(?:2\.?\s*)?the need\b")
            )
            rfc_by_id[rfc_id] = {
                "id": rfc_id,
                "path": rel,
                "meta": meta,
                "body": body,
                "doc": doc_summary,
                "summary": summary_txt,
                "done_means": need_txt,
                "interview_rows": _extract_interview_rows(body),
                "last_activity": last_commit_date_for_paths(file_dates, [rel]),
                "commits": link_commits(commits, [rel], [rfc_id]),
                "claimed_by_spec": False,
            }
            if workspace_repo is not None:
                for link in _as_list(meta.get("parent")) + _as_list(meta.get("request_source")):
                    key = _ws_key(link)
                    if key:
                        ws_refs.add(key)

    # Export Features (specs/NNN-slug/)
    specs_dir = repo / "specs"
    if specs_dir.is_dir():
        for spec_folder in sorted(specs_dir.iterdir()):
            if not spec_folder.is_dir():
                continue
            spec_md = spec_folder / "spec.md"
            if not spec_md.is_file():
                continue
            spec_rel = spec_md.relative_to(repo).as_posix()
            try:
                spec_meta, spec_body = split_front_matter(spec_md.read_text(encoding="utf-8"))
            except FrontMatterError:
                continue

            slug = spec_folder.name
            item_id = f"{id_prefix}{slug}" if id_prefix else slug
            title = str(spec_meta.get("title") or re.sub(r"^\d+-", "", slug).replace("-", " ").title())
            rfc_ref = str(spec_meta.get("rfc") or "").strip()
            if rfc_ref.lower() in ("(none)", "none"):
                rfc_ref = ""
            legacy = is_legacy_spec(spec_meta)

            rfc_info = rfc_by_id.get(rfc_ref)
            if rfc_info is not None:
                rfc_info["claimed_by_spec"] = True
            elif workspace_repo is not None and rfc_ref:
                # `workspace/RFC-…`, or a bare id this repo does not hold (GroundWork resolves it to the workspace)
                key = _ws_key(rfc_ref if "/" in rfc_ref else f"workspace/{rfc_ref}")
                if key:
                    ws_refs.add(key)
            delivers: list[str] = []
            # Changes lines and front-matter `delivers_rfcs:`. "workspace RFC-0024" (prose) is the
            # workspace's RFC even when this repo holds an RFC-0024 of its own (GroundWork #27).
            for ref_m in _delivered_rfcs(spec_meta, spec_body):
                if ref_m in rfc_by_id:
                    rfc_by_id[ref_m]["claimed_by_spec"] = True
                elif workspace_repo is not None:
                    ref_m = _ws_key(ref_m if "/" in ref_m else f"workspace/{ref_m}")
                    ws_refs.add(ref_m)
                else:
                    continue
                if ref_m != rfc_ref and ref_m not in delivers:
                    delivers.append(ref_m)
            archived = (
                str(spec_meta.get("origin") or "").strip().lower() == "imported"
                and str(spec_meta.get("adoption_state") or "").strip().lower() == "archived"
            )

            docs: list[dict[str, Any]] = []
            if rfc_info is not None:
                docs.append(rfc_info["doc"])
            for doc_name in ("spec.md", "plan.md", "tasks.md", "evals.md", "handover.md"):
                dp = spec_folder / doc_name
                if dp.is_file():
                    drel = dp.relative_to(repo).as_posix()
                    try:
                        deval = evaluate_document(
                            repo, drel, approvals_data=approvals, people=people, workspace_repo=workspace_repo
                        )
                        docs.append({k: v for k, v in deval.items() if k != "meta"})
                    except FrontMatterError:
                        continue

            # Tasks and waiting_on
            tasks_list: list[dict[str, Any]] = []
            done_count = 0
            total_count = 0
            current_task = ""
            waiting_on: list[dict[str, Any]] = []
            owner = resolve_person(str(spec_meta.get("owner") or ""), people)
            requested_by = resolve_person(
                str(spec_meta.get("requested_by") or (rfc_info["meta"].get("requested_by") if rfc_info else "") or owner),
                people,
            )

            tasks_path = spec_folder / "tasks.md"
            if tasks_path.is_file():
                try:
                    _, tasks_body = split_front_matter(tasks_path.read_text(encoding="utf-8"))
                except FrontMatterError:
                    tasks_body = ""
                tasks_list = parse_tasks_lines(tasks_body)
                total_count = len(tasks_list)
                done_count = sum(1 for t in tasks_list if t["state"] == "done")
                # Until building starts, open tasks are a plan, not a person's
                # to-do: only a named "Waiting on:" counts then.
                building_started = any(t["state"] in ("done", "in_progress") for t in tasks_list)
                for t in tasks_list:
                    if t["state"] in ("in_progress", "todo") and not current_task:
                        current_task = f"{t['id']} {t['title']}".strip()
                    if t["state"] != "done":
                        if t["waiting_on"]:
                            waiting_on.append(
                                {
                                    "person": resolve_person(t["waiting_on"], people),
                                    "task": t["id"],
                                    "what": t["waiting_note"] or t["title"],
                                    "inferred": False,
                                }
                            )
                        elif building_started and MANUAL_TASK_RE.search(f"{t['id']} {t['title']}"):
                            waiting_on.append(
                                {
                                    "person": owner or "Owner",
                                    "task": t["id"],
                                    "what": t["title"],
                                    "inferred": True,
                                }
                            )

            # Log notes
            notes: list[dict[str, str]] = []
            log_path = spec_folder / "log.md"
            if log_path.is_file():
                notes = _parse_log_notes(log_path.read_text(encoding="utf-8", errors="replace"))
            last_note = notes[-1] if notes else None
            for n in notes:
                events.append(
                    {
                        "at": n["at"],
                        "type": "note",
                        "item": item_id,
                        "who": owner or "",
                        "source": "note",
                        "detail": n["text"],
                    }
                )

            # Change logs
            changes: list[dict[str, str]] = []
            ch_path = spec_folder / "changes.md"
            if ch_path.is_file():
                changes = _parse_changes_md(ch_path.read_text(encoding="utf-8", errors="replace"), people)
            for ch in changes:
                ev_ch: dict[str, Any] = {
                    "at": ch["at"],
                    "type": "change",
                    "item": item_id,
                    "who": ch["who"],
                    "source": "change-log",
                    "detail": ch["summary"],
                }
                if ch.get("via"):
                    ev_ch["via"] = ch["via"]
                events.append(ev_ch)

            # Relations / blocked_by
            blocked_by: list[str] = []
            for rel_key in ("depends_on", "blocked_by"):
                val = spec_meta.get(rel_key)
                if isinstance(val, list):
                    blocked_by.extend(str(x) for x in val if str(x).strip())
                elif isinstance(val, str) and val.strip():
                    blocked_by.append(val.strip())

            # Stage and plain state
            has_handover = (spec_folder / "handover.md").is_file()
            handover_done = False
            if has_handover:
                try:
                    hm, hb = split_front_matter((spec_folder / "handover.md").read_text(encoding="utf-8"))
                    # A handover.md means the work was handed over, with or without
                    # front matter, unless it says it is still being written or is
                    # still the blank template.
                    handover_done = str(hm.get("status") or "").lower() not in (
                        "draft",
                        "in-progress",
                        "in_progress",
                    ) and not PLACEHOLDER.search(hb)
                except FrontMatterError:
                    handover_done = True

            # Evals are run once the build is finished; evals.md records the result
            # in its front matter (status: passed, or failed while something is wrong).
            evals_status = ""
            if (spec_folder / "evals.md").is_file():
                evals_status = str(split_front_matter_safe(spec_folder / "evals.md")[0].get("status") or "").strip().lower()
                evals_status = "passed" if evals_status in ("passed", "pass") else (
                    "failed" if evals_status in ("failed", "failing", "fail") else "pending"
                )

            # Done means handed over with nothing left to sign: a document still in
            # review, partly signed or changed after approval keeps the work open.
            # (Drafts left on built work are not sign-off requests; see awaits_approval.)
            unsigned = [d for d in docs if d.get("approval") in ("in-review", "stale")]
            finished = str(spec_meta.get("status") or "").lower() == "done" or handover_done
            if finished and unsigned:
                stage = "signoff"
                state = "handover done, sign-off pending"
                state_plain = "Handed over, waiting for sign-off"
            elif finished:
                stage = "done"
                state = "handover done"
                state_plain = "Done"
            elif total_count > 0 and done_count == total_count and evals_status in ("pending", "failed"):
                stage = "verify"
                state = f"tasks all done, evals {evals_status}"
                state_plain = "Built, evals failing" if evals_status == "failed" else "Built, evals pending"
            elif total_count > 0 and done_count == total_count:
                # The handover is missing, or started but not finished.
                stage = "handover"
                state = "tasks all done, handover " + ("unfinished" if has_handover else "missing")
                state_plain = "Built, being handed over"
            elif total_count > 0 and (done_count > 0 or any(t["state"] == "in_progress" for t in tasks_list)):
                stage = "build"
                state = f"building — tasks {done_count}/{total_count}"
                state_plain = f"Being built: {done_count} of {total_count} steps done"
            elif (spec_folder / "evals.md").is_file():
                stage = "evals"
                state = "evals — in progress"
                state_plain = "Being planned (evals)"
            elif tasks_path.is_file():
                stage = "tasks"
                state = "tasks — in progress"
                state_plain = "Being planned (tasks)"
            elif (spec_folder / "plan.md").is_file():
                stage = "plan"
                state = "plan — in progress"
                state_plain = "Being planned (plan)"
            else:
                stage = "spec"
                state = "spec — draft"
                state_plain = "Being planned (spec)"

            if _plain_state_for_docs_stale(docs):
                state_plain = "Changed after approval, needs re-approval"
            elif blocked_by:
                state_plain = f"Waiting for {', '.join(blocked_by)} first"

            if legacy and str(spec_meta.get("status") or "").lower() in ("draft", "in-progress", ""):
                # N4: older project being documented
                if not any(d.get("approval") == "approved" for d in docs):
                    state_plain = "Being documented"
            if archived:
                # a reference, never work: not in progress, waiting on nobody (GroundWork issue #22)
                stage, state = "archived", "archived legacy reference: never cited, never built"
                state_plain, waiting_on = "Archived reference, not being built", []

            # Approval waiting entries. The item's stage decides whether a draft
            # still waits, so recompute the flag now that the stage is known.
            docs = [dict(d, awaiting_approval=awaits_approval(d, stage)) for d in docs]
            for d in docs:
                if d.get("awaiting_approval"):
                    needs = d["still_needed"] if isinstance(d["still_needed"], list) else [f"{d['still_needed']} sign-off(s)"]
                    if not needs and owner:
                        needs = [owner]
                    approvals_waiting.append(
                        {
                            "document": f"{repo_name}/{d['path']}" if id_prefix else d["path"],
                            "state": d["approval"],
                            "needs": needs,
                        }
                    )
                for sig in d.get("signed", []):
                    if sig.get("when"):
                        ev_ap: dict[str, Any] = {
                            "at": sig["when"],
                            "type": "approved",
                            "item": d["path"],
                            "who": resolve_person(sig["who"], people),
                            "source": "approval",
                        }
                        if sig.get("via"):
                            ev_ap["via"] = sig["via"]
                        events.append(ev_ap)

            # Summary & Done means
            summary_txt = redact_lines(extract_section(spec_body, r"^(?:1\.?\s*)?summary\b"))
            if not summary_txt and rfc_info:
                summary_txt = rfc_info["summary"]
            done_means_txt = redact_lines(extract_section(spec_body, r"done means"))
            if not done_means_txt and rfc_info:
                done_means_txt = rfc_info["done_means"]

            spec_num_m = re.match(r"^(\d+)-", slug)
            tokens = [slug]
            if spec_num_m:
                tokens.append(f"spec {spec_num_m.group(1)}")
            if rfc_ref:
                tokens.append(rfc_ref)
            folder_prefix = spec_folder.relative_to(repo).as_posix()
            linked_commits = link_commits(commits, [folder_prefix], tokens)
            for c in linked_commits:
                events.append(
                    {
                        "at": c["at"],
                        "type": "commit",
                        "item": item_id,
                        "who": resolve_person(c["author"], people),
                        "source": "git",
                        "detail": c["subject"],
                        "hash": c["hash"],
                    }
                )

            last_act = last_commit_date_for_paths(file_dates, [], [folder_prefix])
            if not last_act and last_note:
                last_act = last_note["at"]

            # Shipped date (handover or deployed ledger event)
            shipped_at = ""
            if stage == "done":
                shipped_at = last_commit_date_for_paths(file_dates, [f"{folder_prefix}/handover.md"]) or last_act
            for ev in ledger:
                if ev.get("type") == "deployed" and ev.get("item") in (item_id, slug, rfc_ref):
                    shipped_at = str(ev.get("at") or shipped_at)

            unfilled = [
                n
                for n in ("spec.md", "plan.md", "tasks.md", "evals.md")
                if (spec_folder / n).is_file()
                and PLACEHOLDER.search(split_front_matter_safe(spec_folder / n)[1])
            ]
            next_action = NEXT.feature(
                folder=folder_prefix,
                lineage=NEXT.lineage(spec_meta),
                stage=stage,
                docs=docs,
                tasks=tasks_list,
                waiting_on=waiting_on,
                unfilled=unfilled,
                missing=[n for n in ("plan.md", "tasks.md", "evals.md") if not (spec_folder / n).is_file()],
                handover="done" if handover_done else ("unfinished" if has_handover else "none"),
                evals=evals_status,
            )

            item_obj: dict[str, Any] = {
                "id": item_id,
                "kind": "feature",
                "repo": repo_name,
                "title": title,
                "rfc": rfc_ref,
                "delivers_rfcs": delivers,
                "from_request": str(spec_meta.get("from_request") or (rfc_info["meta"].get("from_request") if rfc_info else "") or ""),
                "stage": stage,
                "state": state,
                "state_plain": state_plain,
                "legacy": legacy,
                "owner": owner,
                "requested_by": requested_by,
                "last_activity": last_act,
                "shipped_at": shipped_at,
                "progress": {"done": done_count, "total": total_count, "current": current_task},
                "tasks": tasks_list,
                "waiting_on": waiting_on,
                "next_action": next_action,
                "last_note": last_note,
                "summary": summary_txt,
                "done_means": done_means_txt,
                "blocked_by": blocked_by,
                "relations": {
                    k: spec_meta[k]
                    for k in ("depends_on", "builds_against", "extends", "amends", "supersedes")
                    if spec_meta.get(k)
                },
                "documents": docs,
                "commits": linked_commits,
                "changes": changes,
                "source_ref": source_ref,
            }
            items.append(item_obj)

    # Export unclaimed RFCs (RFCs without a spec in this repo yet)
    for rfc_id, rfc_info in rfc_by_id.items():
        if rfc_info["claimed_by_spec"]:
            continue
        meta = rfc_info["meta"]
        doc = rfc_info["doc"]
        app_state = doc["approval"]
        owner = resolve_person(str(meta.get("owner") or meta.get("requested_by") or ""), people)
        requested_by = resolve_person(str(meta.get("requested_by") or owner), people)
        if app_state == "stale":
            state_plain = "Changed after approval, needs re-approval"
        elif app_state == "approved":
            state_plain = "Approved, not started"
        elif app_state == "in-review":
            needs = doc["still_needed"] if isinstance(doc["still_needed"], list) else []
            state_plain = f"Ready for approval by {_format_names(needs)}"
        else:
            state_plain = "Being discussed" if rfc_info["interview_rows"] or str(meta.get("status") or "").lower() == "draft" else "Being discussed"

        if doc.get("awaiting_approval"):
            needs = doc["still_needed"] if isinstance(doc["still_needed"], list) else [f"{doc['still_needed']} sign-off(s)"]
            if not needs and owner:
                needs = [owner]
            approvals_waiting.append(
                {
                    "document": f"{repo_name}/{doc['path']}" if id_prefix else doc["path"],
                    "state": app_state,
                    "needs": needs,
                }
            )
        for sig in doc.get("signed", []):
            if sig.get("when"):
                ev_ap = {
                    "at": sig["when"],
                    "type": "approved",
                    "item": doc["path"],
                    "who": resolve_person(sig["who"], people),
                    "source": "approval",
                }
                if sig.get("via"):
                    ev_ap["via"] = sig["via"]
                events.append(ev_ap)

        item_id = f"{id_prefix}{rfc_id}" if id_prefix else rfc_id
        items.append(
            {
                "id": item_id,
                "kind": "rfc",
                "repo": repo_name,
                "title": str(meta.get("title") or rfc_id),
                # qualified in a workspace, so a repo spec's bare RFC-0001 never reads as citing it (GroundWork #10)
                "rfc": f"workspace/{rfc_id}" if workspace_root else rfc_id,
                "from_request": str(meta.get("from_request") or ""),
                "stage": "rfc",
                "state": f"rfc — {app_state}",
                "state_plain": state_plain,
                "legacy": False,
                "owner": owner,
                "requested_by": requested_by,
                "last_activity": rfc_info["last_activity"],
                "summary": rfc_info["summary"],
                "done_means": rfc_info["done_means"],
                "blocked_by": [],
                "waiting_on": [],
                "next_action": NEXT.rfc(doc=doc, has_spec=False),
                "documents": [doc],
                "commits": rfc_info["commits"],
                "changes": [],
                "source_ref": source_ref,
            }
        )

    # Export Bugs (bugs/NNN-slug.md)
    bugs_dir = repo / "bugs"
    if bugs_dir.is_dir():
        for bp in sorted(bugs_dir.glob("*.md")):
            if bp.name.lower() == "readme.md":
                continue
            rel = bp.relative_to(repo).as_posix()
            try:
                meta, body = split_front_matter(bp.read_text(encoding="utf-8"))
            except FrontMatterError:
                continue
            bug_stage = str(meta.get("status") or "open").strip().lower()
            if bug_stage not in ("open", "diagnosed", "fixed", "closed"):
                bug_stage = "open"
            plain_map = {
                "open": "Reported, not looked at yet",
                "diagnosed": "Cause found, being fixed",
                "fixed": "Fixed, needs live verification",
                "closed": "Closed",
            }
            bug_num_m = re.match(r"^(\d+)-", bp.stem)
            bug_tok = f"bug {bug_num_m.group(1)}" if bug_num_m else bp.stem
            reported_by = resolve_person(str(meta.get("reported_by") or ""), people)
            owner = resolve_person(str(meta.get("owner") or meta.get("fixed_by") or ""), people)
            fixed_by = resolve_person(str(meta.get("fixed_by") or ""), people)
            expected = redact_lines(extract_section(body, r"expected"))
            actual = redact_lines(extract_section(body, r"actual|what happened"))
            where_when = redact_lines(extract_section(body, r"where"))
            item_id = f"{id_prefix}bugs/{bp.stem}" if id_prefix else f"bugs/{bp.stem}"
            # A fixed bug waits on a live check, which agents often run themselves: name a person only when
            # the record does (`verify_by:` or a "**Waiting on:**" line), never by guessing (GroundWork #26).
            wm = re.search(r"^\s*-?\s*\*\*Waiting on:\*\*\s*([^(\n]+)", body, re.MULTILINE | re.IGNORECASE)
            verifier = str(meta.get("verify_by") or (wm.group(1) if wm else "")).strip()
            verifier = "" if re.search(r"\[(TODO|NEEDS CLARIFICATION)", verifier) else resolve_person(verifier, people)
            waiting_bug: list[dict[str, Any]] = []
            if bug_stage == "fixed" and verifier:
                waiting_bug.append(
                    {
                        "person": verifier,
                        "task": f"BUG-{bug_num_m.group(1)}" if bug_num_m else bp.stem,
                        "what": "Verify the fix live, then set status: closed",
                        "inferred": False,
                    }
                )
            linked_commits = link_commits(commits, [rel], [bug_tok])
            items.append(
                {
                    "id": item_id,
                    "kind": "bug",
                    "repo": repo_name,
                    "title": str(meta.get("title") or re.sub(r"^\d+-", "", bp.stem).replace("-", " ").title()),
                    "rfc": str(meta.get("rfc") or ""),
                    "feature": str(meta.get("feature") or ""),
                    "from_request": str(meta.get("from_request") or ""),
                    "stage": bug_stage,
                    "state": f"{bug_stage}" + (f" ({meta['cause']})" if meta.get("cause") else ""),
                    "state_plain": plain_map[bug_stage],
                    "severity": str(meta.get("severity") or "medium").lower(),
                    "legacy": False,
                    "owner": owner,
                    "reported_by": reported_by,
                    "fixed_by": fixed_by,
                    "expected": expected,
                    "actual": actual,
                    "where": where_when,
                    "last_activity": last_commit_date_for_paths(file_dates, [rel]),
                    "waiting_on": waiting_bug,
                    "needs_verification": bug_stage == "fixed",
                    "next_action": NEXT.bug(stage=bug_stage, verifier=verifier, owner=owner),
                    "documents": [],
                    "commits": linked_commits,
                    "changes": [],
                    "source_ref": source_ref,
                }
            )

    # Export contracts (CONTRACTS/*.md): the workspace's, or a standalone repo's own
    contracts_dir = repo / "CONTRACTS"
    if contracts_dir.is_dir():
        for cp in sorted(contracts_dir.glob("*.md")):
            rel = cp.relative_to(repo).as_posix()
            meta, body = split_front_matter_safe(cp)
            if not any(f in meta for f in CONTRACT_FIELDS):
                continue
            doc = {
                k: v
                for k, v in evaluate_document(
                    repo, rel, approvals_data=approvals, people=people, workspace_repo=workspace_repo
                ).items()
                if k != "meta"
            }
            named: list[str] = []
            for who in [str(meta.get("provider_reviewer") or "").strip(), *_as_list(meta.get("consumer_reviewers"))]:
                if who and resolve_person(who, people) not in named:
                    named.append(resolve_person(who, people))
            missing_roles = [
                role
                for role, present in (
                    ("provider_reviewer", bool(str(meta.get("provider_reviewer") or "").strip())),
                    ("consumer_reviewers", bool(_as_list(meta.get("consumer_reviewers")))),
                )
                if not present
            ]
            signers = list(dict.fromkeys(resolve_person(w, people) for w in doc["signers"]))
            needed = max(int(doc.get("signoffs_required") or 2), 2)
            unsigned = [n for n in named if n not in signers]
            remaining = 0 if doc["approval"] == "approved" else max(0, needed - len(signers))
            extra = remaining - len(unsigned)
            doc["still_needed"] = (
                [] if not remaining else unsigned[:remaining] + ([f"{extra} more sign-off(s)"] if extra > 0 else [])
            )
            doc["awaiting_approval"] = awaits_approval(doc, "contract")
            unfilled = bool(PLACEHOLDER.search(body))
            if doc["approval"] == "approved":
                state_plain = "Signed off"
            elif doc["approval"] == "stale":
                state_plain = "Changed after sign-off, needs re-approval"
            elif unfilled:
                state_plain = "Being written"
            else:
                state_plain = f"Waiting for sign-off ({len(signers)} of {needed})"
            if doc["awaiting_approval"]:
                approvals_waiting.append(
                    {
                        "document": f"{repo_name}/{rel}" if id_prefix else rel,
                        "state": doc["approval"],
                        "needs": doc["still_needed"],
                    }
                )
            for sig in doc.get("signed", []):
                if sig.get("when"):
                    events.append(
                        {
                            "at": sig["when"],
                            "type": "approved",
                            "item": rel,
                            "who": resolve_person(sig["who"], people),
                            "source": "approval",
                        }
                    )
            items.append(
                {
                    "id": f"{id_prefix}contracts/{cp.stem}",
                    "kind": "contract",
                    "repo": repo_name,
                    "title": str(meta.get("title") or cp.stem),
                    "rfc": "",
                    "from_request": "",
                    "stage": "contract",
                    "state": f"contract — {doc['approval']}",
                    "state_plain": state_plain,
                    "legacy": False,
                    "owner": named[0] if named else resolve_person(str(meta.get("author") or ""), people),
                    "requested_by": "",
                    "provider": str(meta.get("provider") or ""),
                    "consumers": _as_list(meta.get("consumers")),
                    "version": str(meta.get("version") or ""),
                    "reviewers": named,
                    "last_activity": last_commit_date_for_paths(file_dates, [rel]),
                    "summary": redact_lines(extract_section(body, r"^(?:1\.?\s*)?provider and consumers\b")),
                    "done_means": "",
                    "blocked_by": [],
                    "waiting_on": [],
                    "next_action": NEXT.contract(
                        doc=doc,
                        unfilled=unfilled,
                        reviewers=named,
                        missing_roles=missing_roles,
                        unsigned=unsigned,
                        needed=needed,
                        signed=len(signers),
                    ),
                    "documents": [doc],
                    "commits": link_commits(commits, [rel], [cp.stem]),
                    "changes": [],
                    "source_ref": source_ref,
                }
            )

    # Export Requests (requests/REQ-NNNN-slug.md)
    req_dir = repo / "requests"
    if req_dir.is_dir():
        for rp in sorted(req_dir.glob("REQ-*.md")):
            rel = rp.relative_to(repo).as_posix()
            try:
                meta, body = split_front_matter(rp.read_text(encoding="utf-8"))
            except FrontMatterError:
                continue
            req_id = str(meta.get("id") or "").strip()
            if not req_id:
                m = re.match(r"^(REQ-\d+)", rp.name)
                req_id = m.group(1) if m else rp.stem
            req_kind = str(meta.get("kind") or "feature").lower()
            req_stage = str(meta.get("status") or "new").lower()
            if req_stage not in ("new", "questions", "interviewing", "converted", "declined"):
                req_stage = "new"
            req_by = resolve_person(str(meta.get("requested_by") or "Requester"), people)
            questions = parse_request_questions(body)
            unanswered = [q for q in questions if not q.get("answer")]
            if unanswered and req_stage in ("new", "questions", "interviewing"):
                req_stage = "questions"

            converted_to = str(meta.get("converted_to") or "").strip()
            declined_reason = str(meta.get("declined_reason") or "").strip()
            waiting_req: list[dict[str, Any]] = []
            if req_stage == "questions":
                n_q = len(unanswered) or len(questions)
                state_plain = f"Waiting on {req_by} to answer {n_q} question{'s' if n_q != 1 else ''}"
                waiting_req.append(
                    {
                        "person": req_by,
                        "task": req_id,
                        "what": f"Answer {n_q} question{'s' if n_q != 1 else ''} about your request",
                        "inferred": False,
                    }
                )
            elif req_stage == "interviewing":
                state_plain = "Being discussed"
            elif req_stage == "converted":
                state_plain = f"Became {converted_to}" if converted_to else "Converted"
            elif req_stage == "declined":
                state_plain = f"Declined: {declined_reason}" if declined_reason else "Declined"
            else:
                state_plain = f"Asked for by {req_by}, waiting for the interview"

            attach_dir = repo / "requests" / rp.stem
            attachments = []
            if attach_dir.is_dir():
                attachments = [p.relative_to(repo).as_posix() for p in sorted(attach_dir.iterdir()) if p.is_file()]

            item_id = f"{id_prefix}{req_id}" if id_prefix else req_id
            items.append(
                {
                    "id": item_id,
                    "req_id": req_id,
                    "kind": "request",
                    "request_kind": req_kind,
                    "repo": repo_name,
                    "title": str(meta.get("title") or req_id),
                    "stage": req_stage,
                    "state": f"request — {req_stage}",
                    "state_plain": state_plain,
                    "legacy": False,
                    "requested_by": req_by,
                    "requested_at": str(meta.get("requested_at") or ""),
                    "owner": "",
                    "last_activity": last_commit_date_for_paths(file_dates, [rel]) or str(meta.get("requested_at") or ""),
                    "fields": _parse_request_fields(req_kind, body),
                    "questions": questions,
                    "converted_to": converted_to,
                    "declined_reason": declined_reason,
                    "attachments": attachments,
                    "waiting_on": waiting_req,
                    "documents": [
                        {
                            "type": "request",
                            "path": rel,
                            "title": str(meta.get("title") or req_id),
                            "approval": "draft",
                            "awaiting_approval": False,
                            "approvers": [],
                            "signers": [],
                            "signed": [],
                            "still_needed": [],
                            "can_approve": False,
                            "preflight_reason": "Requests are not approved directly",
                            "body_hash": "",
                            "changes_since_approval": [],
                        }
                    ],
                    "commits": link_commits(commits, [rel], [req_id]),
                    "changes": [],
                    "source_ref": source_ref,
                }
            )

    # One time format (ISO UTC) for every event, so the timeline sorts correctly
    # and every browser can show it.
    for e in events:
        e["at"] = normalize_ledger_time(e.get("at"))
    events.sort(key=lambda e: e.get("at") or "", reverse=True)

    return {
        "schema_version": SCHEMA_VERSION,
        "engine_version": ENGINE_VERSION,
        "export_revision": EXPORT_REVISION,
        "kind": "repo",
        "name": repo_name,
        "commit": short_sha,
        "generated_at": utc_now_iso(),
        "repos": [repo_name],
        "people": people,
        "items": items,
        "approvals_waiting": approvals_waiting,
        "events": events,
        "health": {
            "check_errors": check_res["check_errors"],
            "check_warnings": check_res["check_warnings"],
            "stale_documents": check_res["stale_documents"],
        },
        "groundwork": doctor_block,
        "_ws_rfc_refs": sorted(ws_refs),
        "sub_repo_groundwork": {},
        "sub_repo_errors": {},
    }


def _discover_gitmodules(workspace: Path) -> list[tuple[str, Path]]:
    gm = workspace / ".gitmodules"
    if not gm.is_file():
        return []
    sub_repos: list[tuple[str, Path]] = []
    current_name = ""
    current_path = ""
    for raw in gm.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        m = re.match(r'^\[submodule\s+"([^"]+)"\]$', s)
        if m:
            if current_path:
                sub_repos.append((Path(current_path).name, workspace / current_path))
            current_name = m.group(1)
            current_path = ""
            continue
        if "=" in s:
            k, v = [x.strip() for x in s.split("=", 1)]
            if k == "path":
                current_path = v
    if current_path:
        sub_repos.append((Path(current_path).name or current_name, workspace / current_path))
    return sub_repos


def _merge_people(all_people_lists: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for plist in all_people_lists:
        for p in plist:
            key = p["name"].lower()
            if key not in merged:
                merged[key] = {
                    "name": p["name"],
                    "role": p.get("role", ""),
                    "contact": p.get("contact", ""),
                    "aliases": list(p.get("aliases", [])),
                }
            else:
                if not merged[key]["role"] and p.get("role"):
                    merged[key]["role"] = p["role"]
                if not merged[key]["contact"] and p.get("contact"):
                    merged[key]["contact"] = p["contact"]
                for a in p.get("aliases", []):
                    if a not in merged[key]["aliases"]:
                        merged[key]["aliases"].append(a)
    return list(merged.values())


def _ws_key(ref: str) -> str:
    """`workspace/RFC-0003` from a reference to a workspace RFC, or '' when it names none."""
    m = re.match(r"\s*workspace(?:/|\s+)(RFC-\d+)", str(ref or ""), re.IGNORECASE)
    return f"workspace/{m.group(1).upper()}" if m else ""


# "workspace/RFC-0024", or in prose "workspace RFC-0024": either names the workspace's RFC
_RFC_MENTION = re.compile(r"\b(workspace(?:/|\s+))?(RFC-\d+)\b", re.IGNORECASE)


def _delivered_rfcs(meta: dict[str, Any], body: str) -> list[str]:
    """RFCs a spec carries out besides the one it cites: each named in its Changes section and each
    listed in front-matter `delivers_rfcs:` (outside the approved body, so a mislinked Changes line
    is corrected there without a new approval). A workspace RFC reads `workspace/RFC-000N`."""
    listed = meta.get("delivers_rfcs") or []
    if isinstance(listed, str):
        listed = [x for x in re.split(r"[,\s]+", listed.strip("[] ")) if x]
    refs = [str(x) for x in listed]
    refs += [m.group(0) for m in _RFC_MENTION.finditer(_changes_section(body))]
    out: list[str] = []
    for ref in refs:
        m = _RFC_MENTION.search(ref)
        if not m:
            continue
        key = f"workspace/{m.group(2).upper()}" if m.group(1) else m.group(2).upper()
        if key not in out:
            out.append(key)
    return out


def _changes_section(body: str) -> str:
    """The text of a document's Changes (or Changelog) section, or ''."""
    m = re.search(r"^(#{1,6})[ \t]+(?:\d+\.?[ \t]*)?change(?:s|log)\b[^\n]*$", body, re.IGNORECASE | re.MULTILINE)
    if not m:
        return ""
    end = re.compile(rf"^#{{1,{len(m.group(1))}}}[ \t]", re.MULTILINE).search(body, m.end())
    return body[m.end() : end.start() if end else len(body)]


def _settle_rfc_next_actions(snapshot: dict[str, Any]) -> dict[str, Any]:
    """An approved RFC has nothing left to do once a spec anywhere in the export cites it."""
    snapshot.pop("_ws_rfc_refs", None)
    cited = {str(it.get("rfc") or "") for it in snapshot["items"] if it.get("kind") == "feature"} | {
        r for it in snapshot["items"] for r in it.get("delivers_rfcs") or []
    }
    for it in snapshot["items"]:
        if it.get("kind") == "rfc":
            it["next_action"] = NEXT.rfc(doc=it["documents"][0], has_spec=it["rfc"] in cited)
    return snapshot


def export_repo(
    repo_path: Path | str,
    source_ref: str = "main",
    sub_repos: list[tuple[str, Path | str]] | None = None,
) -> dict[str, Any]:
    """Export a single repository or workspace + sub-repos to schema v1.0 JSON."""
    repo = Path(repo_path).resolve()
    cfg = load_config(repo)
    is_workspace = cfg.get("kind") == "workspace" or (repo / ".gitmodules").is_file() or bool(sub_repos)
    ws_name = str(cfg.get("name") or repo.name)

    if not is_workspace:
        return _settle_rfc_next_actions(_export_single_repo(repo, ws_name, source_ref=source_ref))

    ws_export = _export_single_repo(repo, ws_name, source_ref=source_ref, workspace_root=True)
    ws_export["kind"] = "workspace"
    ws_export["repos"] = []

    resolved_subs: list[tuple[str, Path]] = []
    if sub_repos is not None:
        resolved_subs = [(n, Path(p).resolve()) for n, p in sub_repos]
    else:
        for sub_name, sub_p in _discover_gitmodules(repo):
            if sub_p.exists():
                resolved_subs.append((sub_name, sub_p))

    people_lists = [ws_export["people"]]
    ws_refs: set[str] = set()
    items = list(ws_export["items"])
    approvals_waiting = list(ws_export["approvals_waiting"])
    events = list(ws_export["events"])
    sub_gw: dict[str, Any] = {}
    sub_err: dict[str, str] = {}
    total_errors = ws_export["health"]["check_errors"]
    total_warnings = ws_export["health"]["check_warnings"]
    total_stale = ws_export["health"]["stale_documents"]

    for sub_name, sub_p in resolved_subs:
        ws_export["repos"].append(sub_name)
        try:
            if not sub_p.exists():
                raise FileNotFoundError(f"Repository directory missing: {sub_p}")
            sub_exp = _export_single_repo(
                sub_p,
                sub_name,
                source_ref=source_ref,
                workspace_repo=repo,
                id_prefix=f"{sub_name}/",
            )
            people_lists.append(sub_exp["people"])
            ws_refs.update(sub_exp.pop("_ws_rfc_refs", []))
            items.extend(sub_exp["items"])
            approvals_waiting.extend(sub_exp["approvals_waiting"])
            events.extend(sub_exp["events"])
            sub_gw[sub_name] = sub_exp["groundwork"]
            total_errors += sub_exp["health"]["check_errors"]
            total_warnings += sub_exp["health"]["check_warnings"]
            total_stale += sub_exp["health"]["stale_documents"]
        except Exception as exc:
            sub_err[sub_name] = str(exc)

    # N5: workspace stage reflects weakest repo when sub-repos exist
    if sub_gw:
        all_blocks = [ws_export["groundwork"], *sub_gw.values()]
        weakest = min(all_blocks, key=lambda b: b.get("stage_number", 0))
        ws_export["groundwork"]["effective_stage"] = weakest["stage"]
        ws_export["groundwork"]["effective_stage_number"] = weakest["stage_number"]

    # An approved workspace RFC a repo carries on (child RFC, citing spec, amended spec) is tracked there.
    items = [
        it
        for it in items
        if not (
            it.get("kind") == "rfc"
            and it.get("rfc") in ws_refs
            and (it.get("documents") or [{}])[0].get("approval") == "approved"
        )
    ]
    events.sort(key=lambda e: e.get("at") or "", reverse=True)
    ws_export["people"] = _merge_people(people_lists)
    ws_export["items"] = items
    ws_export["approvals_waiting"] = approvals_waiting
    ws_export["events"] = events
    ws_export["health"] = {
        "check_errors": total_errors,
        "check_warnings": total_warnings,
        "stale_documents": total_stale,
    }
    ws_export["sub_repo_groundwork"] = sub_gw
    ws_export["sub_repo_errors"] = sub_err
    return _settle_rfc_next_actions(ws_export)
