# GroundWork Export Snapshot Schema (`1.0`)

`groundwork.py export --json` outputs a single JSON document that serves as the frozen contract between the GroundWork engine (`0.1.30`) and GroundWork Lens (`1.0`).

## Top-level fields

| Field | Type | Description |
| --- | --- | --- |
| `schema_version` | string | Semantic version of this schema (`"1.0"`). |
| `engine_version` | string | GroundWork engine version (`"0.1.30"`). |
| `export_revision` | integer | Bumped when the export's output changes within one engine version; Lens re-exports snapshots with an older revision. |
| `kind` | `"repo" \| "workspace"` | Whether the snapshot represents a single repo or a workspace parent + sub-repos. |
| `name` | string | Project or workspace display name. |
| `commit` | string | Short commit SHA of the exported ref. |
| `generated_at` | string (ISO 8601) | UTC timestamp when the export ran. |
| `repos` | string[] | Sub-repo names (for workspaces) or `[name]` (for single repo). |
| `people` | Person[] | `{name, role, contact, aliases[]}` merged from `PROJECT.md` and `.groundwork` records. |
| `items` | Item[] | Unified list of RFCs, features, bugs, and requests. |
| `approvals_waiting` | ApprovalWaiting[] | Documents awaiting approval `{document, state, needs[]}`. |
| `events` | Event[] | Merged timeline `{at, type, item, who, source, via?, detail?}`. |
| `health` | object | `{check_errors, check_warnings, stale_documents}`. |
| `groundwork` | GroundWorkBlock | Doctor stage block `{stage, stage_number, found, missing, next_steps, unreadable}`. |
| `sub_repo_groundwork` | object | Map of `repo_name -> GroundWorkBlock` for workspaces. |
| `sub_repo_errors` | object | Map of `repo_name -> error message` when a sub-repo failed to export. |

## Item rules

- `kind`: `"rfc" | "feature" | "bug" | "request" | "contract"`
- `request_kind` (when `kind == "request"`): `"feature" | "bug"`
- `stage`:
  - Features: `rfc`, `spec`, `plan`, `tasks`, `evals`, `build`, `handover`, `done`; `archived` for an imported legacy spec classified as archived (a reference, never in progress; `legacy` is true)
  - Bugs: `open`, `diagnosed`, `fixed`, `closed`. A `fixed` bug has `needs_verification: true`; its `waiting_on` names a person only when the bug record does (`verify_by:` or a `**Waiting on:**` line), never the reporter by guess.
  - Requests: `new`, `questions`, `interviewing`, `converted`, `declined`
  - Contracts: `contract` (where it stands is in its one document's `approval`)
- `approval` (on `documents[]`): `missing`, `draft`, `in-review`, `approved`, `stale`
- `documents[]`: `{type, path, title, approval, approvers[], signers[], signed[{who, when, via?}], still_needed[], can_approve, preflight_reason, blocking_rfc?, body_hash, changes_since_approval[]}`
- `waiting_on[]`: `{person, task, what, inferred}`
- `rfc`: on a feature, the RFC its spec cites. On an RFC item in a workspace export, a workspace RFC reads `workspace/RFC-000N`, so a repo's own RFC with the same number never looks like it. An approved workspace RFC is left out when a repo carries it on: a repo RFC names it in `parent:` or `request_source:`, a spec cites it, or a spec's Changes section names it.
- `delivers_rfcs[]` (features): RFCs a spec carries out besides its `rfc`: each named in its Changes section (`workspace/RFC-000N`, or in prose `workspace RFC-000N`, is always the workspace RFC, never the repo's own RFC of that number) or listed in its front-matter `delivers_rfcs:`, as `RFC-000N` or `workspace/RFC-000N`. They count as carried on by this feature.
- `next_action` (optional): one plain sentence saying what moves the item on, such as
  "Write the handover: specs/001-x/handover.md." Empty when nothing is left to do. Older
  snapshots have no such field.
- Contracts (`kind == "contract"`, from `CONTRACTS/*.md` with GroundWork front matter):
  `provider`, `consumers[]`, `version`, `reviewers[]` (people named as `provider_reviewer` /
  `consumer_reviewers`). The contract's document has `type: "contract"`; its `still_needed`
  names reviewers who have not signed, plus "N more sign-off(s)" when the count needs more
  people than are named.
- `commits[]`: up to 20 linked commits `{hash, at, author, subject}`
- `events[].source`: `"ledger" | "approval" | "change-log" | "note" | "git"`
- `events[].at` is ISO 8601 UTC (`"2026-10-10T08:35:35Z"`). Ledger lines are read in both formats: Lens's `{at, type, item, who}` and the plugin's `{ts, event, ref, by, who: [...]}`, where `by` becomes `who` and the people the plugin lists in `who` are described in `detail` (for example `"Owner: Sam Ortiz"`).
