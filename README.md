# GroundWork Lens

**A web dashboard for projects built with the GroundWork plugin.** Lens shows leads, product managers and reviewers what is waiting on whom, what needs sign-off, what is in progress and what has shipped. Nobody has to open the repository, run an agent or read Markdown in a terminal.

Lens is self-hosted, open source (MIT), and works with GitHub, GitLab and local git repositories. It works on desktop and mobile.

<img width="1905" height="915" alt="image" src="https://github.com/user-attachments/assets/18907d30-8634-42e8-98e4-e782dd0863a9" />


<img width="1886" height="910" alt="image" src="https://github.com/user-attachments/assets/b869bbfd-4830-4008-b56c-f7c9dbec6a34" />


> [!IMPORTANT]
> **Lens depends entirely on GroundWork.** It has no data of its own. Everything it shows comes from the files the [GroundWork plugin](https://github.com/Hemanthkaruturi/GroundWork) (`groundwork-specflow`) writes into your repository: RFCs, specs, plans, tasks, evals, handovers, bug records, requests and the `.groundwork/` folder.
>
> A repository without GroundWork shows as "not set up", and Lens gives you a message to send whoever can set it up. Install GroundWork first and do the work with it; Lens is the window onto that work.

---

## Why Lens exists

GroundWork makes coding agents (Claude Code, Codex, Devin) follow a written process: **interview → RFC → approval → spec → plan → tasks → evals → build → handover**. Every step leaves a document in the repo, and every approval is recorded there.

That's great for engineers working in the repo, and hard for everyone else. A product manager who wants to know "is the export feature waiting on me?" would have to clone the repo, find the right spec folder, read the front matter, check `.groundwork/approvals.json` and count ticked boxes in `tasks.md`.

Lens does that reading for them:

- **One page per project** that answers: what's waiting on a person, what's ready for approval, what's in progress, which bugs are open, and what has shipped.
- **Plain language, not file names.** "Built, evals pending" instead of "tasks.md 10/10, evals.md status unset."
- **A next step on every item**, e.g. "Write the spec for it", "Approve the spec (waiting on Maya)", "Run the evals in specs/012-export/evals.md".
- **Sign-off without a terminal.** The people named as approvers can read and approve a document in the browser.
- **No AI in the loop.** Lens runs GroundWork's own engine over your files. It never sends your code or documents to a language model.

## How it fits with GroundWork

```
  Your repository (GitHub / GitLab / local git)
  ├── DECISIONS/RFC-0001-*.md     ┐
  ├── specs/001-*/spec.md ...     │  written by the GroundWork plugin
  ├── bugs/, requests/            │  while people work with their agent
  └── .groundwork/                ┘
            │
            │  Lens checks out the documents (not your code) and runs the
            │  GroundWork engine's export on them
            ▼
  GroundWork Lens  ──►  project pages, approvals, timelines
            │
            └──  approvals, edits and requests are committed back to the repo
                 (directly, or as a pull request if the branch is protected)
```

- **The repository is the source of truth.** Lens keeps snapshots in its own SQLite database to make pages fast. Every approval, edit or request you make in Lens is a git commit in your repo, with a `Requested-by:`, `Approved-by:` or `Answered-by:` trailer naming the person.
- **Lens bundles the GroundWork engine** (`engine/`), so it reads documents exactly as the plugin does. The engine version and export schema are pinned in `engine/__init__.py`; see [Export Schema v1.0](docs/schema-v1.md).
- **Keep the plugin current.** Lens understands the conventions of the GroundWork version it bundles. For example, a finished feature shows "Built, evals pending" until `evals.md` says `status: passed`.

## What you see

### Portfolio

Every project you follow, with counts for each section. Click a count to jump to that section.

### Project page

| Section | What's in it |
| --- | --- |
| **Waiting on a person** | Work blocked on a named person: a task marked `Waiting on: Jordan`, a manual step such as a go-live check, unanswered questions on a request, a fixed bug the reporter needs to verify, or a document a reviewer sent back. Oldest first. |
| **Ready for approval** | RFCs, specs and contracts that need sign-off: sent for review, partly signed, finished drafts not yet signed, or edited after approval. Plans, tasks, evals and handovers never need approval. |
| **In progress** | Everything between the interview and the handover, with its stage, progress bar and next step. |
| **Open bugs** | Bug records that aren't closed, by severity. |
| **Shipped** | Every feature that is done, newest first. Done means handed over with nothing left to sign. |
| **Your requests** | Feature and bug requests you made, and where each one stands. |

A feature can appear in more than one section. For example, it can be **In progress** and also under **Ready for approval** because its spec needs a sign-off. The **Waiting on me** filter shows only items that involve you.

### How a feature moves through Lens

| Where the work is | Lens says | Section |
| --- | --- | --- |
| Interview running, RFC drafted | Being discussed | In progress |
| RFC sent for sign-off | Ready for approval by Maya | Ready for approval |
| RFC approved, no spec yet | Approved, not started · *Next: Write the spec for it* | In progress |
| Spec, plan, tasks, evals being written | Being planned (spec / plan / tasks / evals) | In progress (+ Ready for approval for the spec) |
| Building | Being built: 3 of 8 steps done | In progress |
| All steps done, evals not run or failing | Built, evals pending / Built, evals failing | In progress |
| Evals passed, handover not finished | Built, being handed over | In progress |
| Handed over, a document still awaiting sign-off | Handed over, waiting for sign-off | In progress |
| Handed over, nothing left to sign | Done | Shipped |

### Item pages

Each item opens to a page with its summary, "done means", its documents and their approval state, its steps, who owns it, and a timeline. The timeline combines commits, approvals, work-log notes and GroundWork's ledger, with dates shown in your time zone.

## What you can do in Lens

- **Read any GroundWork document**, rendered, with what changed since it was approved.
- **Approve** an RFC, spec or contract if you're a named approver. Lens records the sign-off with GroundWork's engine, exactly as `/groundwork-specflow:approve` would.
- **Send a document back** with a note. The author sees it under *Waiting on a person*.
- **Edit a document** in the browser, with a preview. An edit to an approved document makes its approval stale, as GroundWork requires.
- **Ask for a feature or report a bug**, with screenshots. Images are re-encoded and stripped of metadata such as GPS. The request lands in the repo for the team's agent to pick up with GroundWork's interview or fix-bug skill.
- **Answer questions** the team asked about your request.
- **Follow a branch** instead of the default branch, or the same repo on several branches. Open pull requests are shown too, so work that hasn't merged yet appears with an "in PR #12" badge.

## Requirements

- **Projects that use GroundWork.** Install the plugin in Claude Code with `/plugin marketplace add Hemanthkaruturi/GroundWork`, then `/plugin install groundwork-specflow@groundwork-specflow`. Codex and Devin are supported too; see the [GroundWork README](https://github.com/Hemanthkaruturi/GroundWork#install-and-use).
- **A place to run Lens:** Docker, or Python 3.11+ with `git` on the path.
- **Access to your repositories:** a GitHub App or GitLab application, which the setup wizard helps you create. For local repositories, a folder on the same machine.

## Quick start

```bash
docker run -d --name groundwork-lens -p 8080:8080 -v lens-data:/data ghcr.io/groundwork/groundwork-lens:1
docker logs groundwork-lens        # shows the one-time setup code
```

Open `http://localhost:8080`, enter the setup code, and follow the wizard. Want to look around first? Click **Try the demo** to open a bundled sample workspace.

### Connect GitHub

1. In the wizard, confirm Lens's public address and click **Create GitHub App automatically**.
2. On GitHub, review the permissions (`Contents: Read & write`, `Pull requests: Read & write`, `Metadata: Read-only`, `Email addresses: Read-only`) and click **Create GitHub App**.
3. Install the app on the repositories Lens should show, then click **Test connection**.

### Connect GitLab

1. In GitLab, open **Group → Settings → Applications** (or **User Settings → Applications**) and add an application with the name, redirect URI (`https://<your-lens-address>/auth/gitlab/callback`), **Confidential** checked, and the scopes `read_user` and `read_api`, all shown in the wizard.
2. Paste the Application ID and Secret into the wizard, add a project or group service token (`read_api`, `read_repository`, `api`), and click **Test connection**.

### Choose projects

After signing in, open **Choose projects**, search, and follow the repos you care about. You can choose a branch for each one. A GroundWork workspace (a parent folder of several repos, linked as git submodules) shows as one project, with each repo's work labelled.

### Sign-in modes

| Mode | Who sets it up | How people sign in |
| --- | --- | --- |
| **A. Full login app** (default) | Org or group owner | GitHub or GitLab sign-in |
| **B. Profile-only + service token** | Repo maintainer | Profile-only sign-in; a service token reads the repos |
| **C. No login** | Repo maintainer | None. For a trusted internal network only; approvals and edits are turned off |

Details: [Sign-in Modes](docs/sign-in-modes.md).

## Run from source

```bash
git clone <this repository> && cd groundwork_lens
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[prod]"
LENS_DATA_DIR=./data groundwork-lens      # prints the setup code, listens on :8080
```

## Configuration

Settings are made in the setup wizard and stored in the data directory. These environment variables override them:

| Variable | Default | Meaning |
| --- | --- | --- |
| `LENS_DATA_DIR` | `./data` (`/data` in Docker) | Database, checkouts and secrets |
| `LENS_HOST` / `LENS_PORT` | `0.0.0.0` / `8080` | Where Lens listens |
| `LENS_PUBLIC_URL` | `http://localhost:8080` | The address people and webhooks use |
| `LENS_POLL_INTERVAL` | `300` | Seconds between checks for new commits when webhooks can't reach Lens |
| `LENS_PR_CAP` | `20` | Open pull requests read per project |
| `LENS_IDLE_DAYS` | `14` | Days without activity before an item is flagged as idle |
| `LENS_SESSION_SECRET` / `LENS_SETUP_CODE` | generated | Fixed values for automated deployments |

Full list: [Configuration Reference](docs/configuration.md).

## Documentation

- [Install & Docker](docs/install.md)
- [GitHub Setup](docs/github-setup.md) · [GitLab Setup](docs/gitlab-setup.md)
- [Sign-in Modes (A, B, C)](docs/sign-in-modes.md)
- [Reverse Proxy (Caddy, nginx, Traefik)](docs/reverse-proxy.md), with examples in [`deploy/`](deploy/) (Docker Compose and Kubernetes too)
- [Backup & Upgrade](docs/backup-and-upgrade.md)
- [Customizing Lens and Taking Upstream Updates](docs/customizing-and-upgrading.md): change your own copy (SSO, Jira, Confluence, branding) and still get every upstream fix
- [Troubleshooting](docs/troubleshooting.md)
- [Configuration Reference](docs/configuration.md)
- [Export Schema v1.0](docs/schema-v1.md): the contract between the GroundWork engine and Lens

## Development

```bash
python3 -m unittest discover -s tests -t .
```

The code is organised as follows:
- `lens/`: the web app (routes in `app.py`, page models in `snapshot_merge.py`, background sync in `sync.py`, write-back in `writer.py`, host adapters in `hosts/`).
- `engine/`: the bundled GroundWork engine.

When GroundWork changes how it exports a stage, update `engine/` to match and raise `EXPORT_REVISION`, so Lens re-reads repos it has already synced.

## License

[MIT](LICENSE)
