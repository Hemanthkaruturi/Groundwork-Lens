"""What to do next on one piece of work, in one plain sentence ("Next action").

Pure functions over data the export has already worked out. They import nothing
from the rest of the engine, so the GroundWork plugin and GroundWork Lens ship this
same file and tell people the same next step. Keep the two copies identical.

An empty string means nothing is left to do on the item.
"""

from __future__ import annotations

import re
from typing import Any

# Where a spec came from (its front matter):
PLANNED = ""  # a GroundWork feature: `rfc:` set, no `origin:`
PRE_GROUNDWORK = "pre-groundwork"  # written before GroundWork: neither `rfc:` nor `origin:`
IMPORTED = "imported"  # adopted by `adopt-specs`, waiting to be classified
ARCHIVED = "archived"  # imported and classified as archived
BASELINE = "baseline"  # describes behaviour that already exists

_MAX = 160


def lineage(meta: dict[str, Any]) -> str:
    """Classify a spec by its front matter (see the constants above)."""
    origin = str(meta.get("origin") or "").strip().lower()
    if origin == "baseline" or meta.get("baseline") is True:
        return BASELINE
    if origin == "imported":
        state = str(meta.get("adoption_state") or "").strip().lower()
        return ARCHIVED if state == "archived" else IMPORTED
    if "rfc" not in meta and not origin:
        return PRE_GROUNDWORK
    return PLANNED


def _short(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= _MAX else text[: _MAX - 1].rstrip() + "…"


def _names(needs: Any) -> str:
    if isinstance(needs, list):
        return ", ".join(str(n) for n in needs if str(n).strip())
    if isinstance(needs, int) and needs > 0:
        return f"{needs} sign-off{'s' if needs != 1 else ''}"
    return ""


def _doc_name(doc: dict[str, Any]) -> str:
    name = str(doc.get("path") or "").rsplit("/", 1)[-1]
    m = re.match(r"(RFC-\d+)", name)
    if m:
        return m.group(1)
    return name or str(doc.get("type") or "the document")


def _waiting(w: dict[str, Any]) -> str:
    task = f" ({w['task']})" if w.get("task") else ""
    return _short(f"{w.get('person') or 'Owner'}: {w.get('what') or ''}{task}")


def _sign_off(doc: dict[str, Any], what: str) -> str:
    needs = _names(doc.get("still_needed"))
    return f"Approve {what}" + (f" (waiting on {needs})." if needs else ".")


def feature(
    *,
    folder: str,
    lineage: str,
    stage: str,
    docs: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    waiting_on: list[dict[str, Any]],
    unfilled: list[str],
    missing: list[str],
    handover: str,
    evals: str = "",
) -> str:
    """Next action for a spec folder.

    ``folder``: e.g. "specs/002-cost-dashboard". ``unfilled``: spec/plan/tasks/evals
    files that still hold [TODO] or [NEEDS CLARIFICATION]. ``missing``: plan/tasks/evals
    files that do not exist. ``handover``: "none", "unfinished" or "done". ``evals``:
    the result recorded in evals.md: "passed", "failed", "pending", or "" without one.
    """
    if lineage == ARCHIVED:
        return ""
    if lineage == PRE_GROUNDWORK:
        return (
            "Written before GroundWork: decide whether it describes code that exists (baseline), "
            "work still to build (planned) or is obsolete (archived). Run `groundwork.py adopt-specs`, "
            "then classify it."
        )
    if lineage == IMPORTED:
        return "Classify it as baseline, planned or archived (`groundwork.py adopt-specs --classify`)."
    stale = [d for d in docs if d.get("approval") == "stale"]
    if stale:
        return f"Re-approve {_doc_name(stale[0])}: it changed after it was approved."
    if lineage == BASELINE:
        spec = next((d for d in docs if d.get("type") == "spec"), None)
        if spec is None or spec.get("approval") == "approved":
            return ""
        return "Check the baseline against the code, then approve it."

    open_tasks = [t for t in tasks if t.get("state") != "done"]
    started = any(t.get("state") in ("done", "in_progress") for t in tasks)

    if stage == "signoff":
        unsigned = next((d for d in docs if d.get("approval") == "in-review"), None)
        return _sign_off(unsigned, _doc_name(unsigned)) if unsigned else ""

    if stage == "done":
        if waiting_on:
            return _waiting(waiting_on[0])
        if open_tasks:
            ids = ", ".join(str(t.get("id") or t.get("title")) for t in open_tasks[:4])
            return f"Finish or close the open steps: {ids}."
        return ""

    if not started:
        if unfilled:
            return (
                f"Fill in {', '.join(unfilled)}, or delete {folder}/ if this work is not going ahead."
            )
        rfc = next((d for d in docs if d.get("type") == "rfc"), None)
        if rfc is not None and rfc.get("approval") != "approved":
            return _sign_off(rfc, _doc_name(rfc))
        spec = next((d for d in docs if d.get("type") == "spec"), None)
        if spec is not None and spec.get("approval") != "approved":
            if spec.get("can_approve", True):
                return _sign_off(spec, "the spec")
            return "Finish the spec, then ask for sign-off."
        if missing:
            return f"Write {missing[0]}."
        if open_tasks:
            first = open_tasks[0]
            return _short(f"Start building: {first.get('id') or ''} {first.get('title') or ''}".strip())
        return "Write the tasks."

    if not open_tasks:
        if evals == "failed":
            return f"Fix what the evals caught, run {folder}/evals.md again, then set its status to passed."
        if evals == "pending":
            return f"Run the evals in {folder}/evals.md, then set its status to passed."
        if handover == "unfinished":
            return f"Finish the handover: {folder}/handover.md."
        return f"Write the handover: {folder}/handover.md."
    if waiting_on:
        return _waiting(waiting_on[0])
    current = next((t for t in open_tasks if t.get("state") == "in_progress"), open_tasks[0])
    return _short(f"Next step: {current.get('id') or ''} {current.get('title') or ''}".strip())


def bug(*, stage: str, verifier: str = "", owner: str = "") -> str:
    if stage == "open":
        return "Find the cause and record it (fix-bug skill)."
    if stage == "diagnosed":
        return "Fix it, with a test that fails without the fix."
    if stage == "fixed":
        return (
            f"{verifier}: check the fix live, then close the bug."
            if verifier
            else "Check the fix live (in the running system), record what you saw in Verification, then close the bug."
        )
    return ""


def rfc(*, doc: dict[str, Any], has_spec: bool) -> str:
    """Next action for an RFC. ``has_spec``: a spec anywhere cites it (its work is tracked there)."""
    state = doc.get("approval")
    if state == "stale":
        return "Re-approve it: it changed after it was approved."
    if state == "approved":
        return "" if has_spec else "Write the spec for it."
    if doc.get("can_approve", True):
        return _sign_off(doc, "it")
    return "Finish the RFC, then ask for sign-off."


def contract(
    *,
    doc: dict[str, Any],
    unfilled: bool,
    reviewers: list[str],
    missing_roles: list[str],
    unsigned: list[str],
    needed: int,
    signed: int,
) -> str:
    """Next action for a contract in CONTRACTS/.

    ``reviewers``: the distinct people named as provider_reviewer / consumer_reviewers.
    ``unsigned``: those of them who have not signed. ``needed``: sign-offs required
    (each from a different person). ``signed``: distinct people who have signed.
    """
    state = doc.get("approval")
    if unfilled:
        return "Finish the contract (it still has [TODO] markers), then ask both sides to sign off."
    if state == "stale":
        return "Re-approve it: it changed after it was signed off."
    if state == "approved":
        return ""
    if missing_roles:
        return f"Name the {' and '.join(missing_roles)} in its front matter, then ask them to sign off."
    if needed > max(len(reviewers), signed + len(unsigned)):
        return (
            f"It needs {needed} sign-offs from different people, but only {', '.join(reviewers)} "
            f"{'is' if len(reviewers) == 1 else 'are'} named as reviewer: name another reviewer."
        )
    who = ", ".join(unsigned) or f"{needed - signed} more sign-off(s)"
    return f"Sign off ({signed} of {needed} so far): waiting on {who}."
