# Customizing Lens and Taking Upstream Updates

This guide is for teams that run their own copy of GroundWork Lens and change it to fit their organisation: their own sign-in, requests that go to Jira, RFCs that come from Confluence, features switched off, their branding. It explains how to make those changes so that new releases and bug fixes from this repository ("upstream") still merge into your copy cleanly.

It is written so a coding agent (Claude Code, Codex, Devin, Cursor) can follow it step by step. People can follow it too. [`AGENTS.md`](../AGENTS.md) at the repository root points agents here.

**Contents**

1. [How it works](#1-how-it-works)
2. [One-time setup of your copy](#2-one-time-setup-of-your-copy)
3. [Where to put a customization](#3-where-to-put-a-customization)
4. [Recipes for common customizations](#4-recipes-for-common-customizations)
5. [The customizations ledger](#5-the-customizations-ledger)
6. [Taking an upstream update](#6-taking-an-upstream-update)
7. [Resolving conflicts](#7-resolving-conflicts)
8. [Rolling back](#8-rolling-back)
9. [What upstream promises](#9-what-upstream-promises)

---

## 1. How it works

Think of your copy as two layers:

```
  your copy  =  upstream Lens (unchanged)  +  your layer (lens_custom/, config, a few marked edits)
```

Upstream updates replace the bottom layer. Your layer sits on top and is never touched by them. Conflicts only happen where your layer reaches into upstream's files, so the whole approach comes down to three rules:

1. **Add, don't edit.** Put your code in `lens_custom/` (or your own Python package). Lens loads it at startup, and it can add pages, replace pages, override templates and static files, wrap Lens's services and add host types, all without changing a file upstream owns.
2. **When you must edit an upstream file, keep the edit small and mark it.** Wrap it in `CUSTOM(<id>)` markers and record it in `CUSTOMIZATIONS.md`. A marked edit is easy to find and re-apply when upstream changes the same lines.
3. **Merge upstream; never rebase or squash it.** A merge keeps a shared history with upstream, so each update only has to reconcile what changed since the last one.

---

## 2. One-time setup of your copy

Do this once, when you first bring Lens into your organisation. It works whether your copy is a GitHub fork, an internal GitHub Enterprise repo or a GitLab project.

```bash
# 1. Get the code with its full history (don't download a zip: you lose the shared history).
git clone https://github.com/Hemanthkaruturi/Groundwork-Lens.git groundwork-lens
cd groundwork-lens

# 2. Make upstream a second remote and point origin at your organisation's repo.
git remote rename origin upstream
git remote add origin <your-org-repo-url>
git remote set-url --push upstream DISABLED   # stops accidental pushes to upstream
git push -u origin main

# 3. Let git remember how you resolved a conflict, so the same conflict resolves itself next time.
git config rerere.enabled true
git config rerere.autoUpdate true
```

If your organisation already copied the code without history (for example, uploaded a zip), reconnect it once:

```bash
git remote add upstream https://github.com/Hemanthkaruturi/Groundwork-Lens.git
git fetch upstream --tags
# Find the upstream commit your copy started from (match the version in lens/__init__.py,
# or the date you copied it), then merge it while keeping all of your files as they are:
git merge --allow-unrelated-histories -s ours <that-upstream-commit> -m "Record upstream base"
```

Then do the first update ([section 6](#6-taking-an-upstream-update)) carefully: git now knows the shared base, and later updates will be ordinary merges.

Finally, create `CUSTOMIZATIONS.md` at the repository root ([section 5](#5-the-customizations-ledger)) and commit it.

**Branches.** Keep `main` as what you deploy. Make changes on branches and merge them into `main`. Do each upstream update on its own branch (`upstream-sync/<version>`) and merge it through a pull or merge request so it gets reviewed and tested like any other change. Never rewrite `main`'s history.

---

## 3. Where to put a customization

Go down this list and use the first option that works. Each step down costs more at every future update.

| # | Option | Upgrade cost | Use it for |
| --- | --- | --- | --- |
| 1 | **Configuration**: environment variables, the setup wizard, your deployment files | None | Anything Lens already lets you set. See [Configuration](configuration.md). |
| 2 | **Outside Lens**: a job, webhook or bot that writes to the repositories Lens reads | None | Getting data in or out (for example, copying Confluence pages into the repo). Lens only reads GroundWork files from git, so anything that puts the right files in git works without changing Lens. |
| 3 | **An extension**: code in `lens_custom/` (or a package named in `LENS_EXTENSIONS`) | Low: re-run your tests after each update | New pages, replaced pages, switched-off features, extra behaviour around Lens's actions, template and style changes, new host types. |
| 4 | **A marked edit** to an upstream file | Medium: re-check it at every update | Changes an extension can't reach. Keep each one a few lines that call into `lens_custom/`. |
| 5 | **Rewriting upstream logic** | High | Avoid. If you need this, open an issue or pull request upstream asking for a hook instead (see [section 9](#9-what-upstream-promises)). |

### What an extension can do

Create `lens_custom/__init__.py` with a `setup(app, ctx)` function. Lens calls it once at startup, after its own pages are registered.

```python
# lens_custom/__init__.py
from lens.wsgi import Request, Response


def setup(app, ctx) -> None:
    # A new page.
    @app.route("/org/status", methods=("GET",))
    def org_status(req: Request) -> Response:
        return app.render("org_status.html", projects=ctx.store.list_projects())

    # Replacing one of Lens's pages: routes from an extension are checked before Lens's own.
    @app.route("/projects/<pid>/request/<kind>", methods=("GET", "POST"))
    def requests_go_to_jira(req: Request) -> Response:
        return app.redirect("https://jira.example.com/servicedesk/customer/portal/7")
```

| You want to | Do this |
| --- | --- |
| Add a page | `@app.route(...)` in `setup()`. |
| Replace or switch off a Lens page | Register a route with the same path and method. Yours wins. Return a redirect, a 404, or your own page. |
| Change how a page looks | Put a template with the same name in `lens_custom/templates/`. It is used instead of Lens's. |
| Add a stylesheet, logo or script | Put it in `lens_custom/static/`. A file with the same name as one of Lens's (for example `style.css`) replaces it. |
| Add behaviour to an action (approve, edit, request, answer) | Wrap the method on `ctx.writer`, call the original, then do your part. See the Jira recipe below. |
| Support another git host, or change how GitHub or GitLab is reached | Subclass `lens.hosts.base.HostAdapter` and call `lens.hosts.register_host_adapter(kind, factory)`. |
| Store your own data | Use your own SQLite file in `ctx.data_dir` (for example `ctx.data_dir / "custom.db"`). See the database rule below. |

`ctx` holds Lens's services: `ctx.store` (database), `ctx.config` (settings), `ctx.sync_worker` (fetching repos), `ctx.writer` (commits back to repos) and `ctx.data_dir`.

**Prefer wrapping to copying.** If you copy a whole Lens function into your extension to change two lines, you will miss every bug fix upstream makes to that function. Wrap the original and change its input or output instead.

**Overridden templates are copies.** When you override a template, you take ownership of everything in it. At every update, check what upstream changed in the original and bring the changes you want into your copy ([section 7](#7-resolving-conflicts)). Override as few templates as you can; a small extra stylesheet is cheaper than a copied template.

**Running locally.** `python -m lens` from the repository root picks up `lens_custom/` automatically. If you installed Lens with `pip install -e .` and then created `lens_custom/__init__.py`, run `pip install -e .` again so the new package is found. The Docker image copies `lens_custom/` in.

**A separate package instead.** If you would rather not fork at all, put your extension in its own Python package, install it next to Lens, and set `LENS_EXTENSIONS=your_package` (comma-separated for several). Lens refuses to start if a module named there is missing, so a broken install is noticed straight away.

### Rules that keep updates conflict-free

- **Never edit `engine/`.** It is GroundWork's own parser, copied from the GroundWork plugin, and Lens must read files exactly as the plugin does. If it reads something wrong, fix it in [GroundWork](https://github.com/Hemanthkaruturi/GroundWork) and let the fix come down through a Lens update.
- **Never add to Lens's database migrations.** Don't add entries to `_MIGRATIONS` or raise `SCHEMA_VERSION` in `lens/store.py`. Migrations are numbered, so if you add migration 4 and upstream later ships its own migration 4, Lens believes upstream's has already run and skips it, and your database silently misses upstream's tables. Keep your own data in your own SQLite file, with your own version table.
- **Never rename or move upstream files.** Git follows renames poorly across a merge, and every later upstream change to that file will conflict.
- **Don't reformat upstream files.** Running a formatter or import sorter over upstream code turns every line into a conflict. Format only `lens_custom/`.
- **Keep your tests in `lens_custom/tests/`** (with an empty `__init__.py`) and run them along with Lens's tests.
- **Prefix your environment variables with `LENS_CUSTOM_`** so they never clash with a variable upstream adds later.

### Marked edits

When an edit to an upstream file can't be avoided, keep it to a line or two that calls into `lens_custom/`, and mark it:

```python
# CUSTOM(SSO-LOGIN) begin: send people to the company sign-in page. See CUSTOMIZATIONS.md.
from lens_custom.sso import login_redirect
return login_redirect(req)
# CUSTOM(SSO-LOGIN) end
```

```html
{# CUSTOM(BRANDING) begin #}<a href="/org/help">Help</a>{# CUSTOM(BRANDING) end #}
```

Use `#` in Python, YAML and Dockerfiles, `{# #}` in Jinja templates, `/* */` in CSS and JavaScript, and `<!-- -->` in Markdown. The ID must match an entry in `CUSTOMIZATIONS.md`. List every marked edit with:

```bash
git grep -n "CUSTOM(" -- ':!lens_custom' ':!CUSTOMIZATIONS.md' ':!docs/customizing-and-upgrading.md'
```

---

## 4. Recipes for common customizations

### Requests go to Jira as well as the repo

Keep Lens writing the request to the repo (GroundWork's agents pick it up from there), and also open a Jira issue. Wrap the writer:

```python
# lens_custom/__init__.py
import functools
import os

import requests


def setup(app, ctx) -> None:
    original = ctx.writer.submit_request

    @functools.wraps(original)
    def submit_request_and_open_jira(*args, **kwargs):
        result = original(*args, **kwargs)          # Lens commits the request as usual
        requests.post(
            os.environ["LENS_CUSTOM_JIRA_URL"] + "/rest/api/2/issue",
            json={"fields": {...}},                   # build from kwargs / result
            headers={"Authorization": "Bearer " + os.environ["LENS_CUSTOM_JIRA_TOKEN"]},
            timeout=10,
        )
        return result

    ctx.writer.submit_request = submit_request_and_open_jira
```

If requests should go *only* to Jira, replace the route `/projects/<pid>/request/<kind>` with a redirect to your Jira portal instead (example in [section 3](#what-an-extension-can-do)).

Note that the wrapper depends on `LensWriter.submit_request`'s arguments. Write a test for it in `lens_custom/tests/` so an upstream change to that method shows up as a failing test, not a silent break.

### RFCs that live in Confluence

Lens shows what GroundWork has in the repository, and approvals are git commits. Don't teach Lens to read Confluence; that means rewriting the engine and the approval flow. Instead, run a small job outside Lens (a scheduled CI pipeline, for example) that copies each Confluence page into `DECISIONS/RFC-NNNN-*.md` with the front matter GroundWork expects, and commits it. Lens then shows, edits and approves it like any other RFC, and nothing in Lens changes. If edits made in Lens need to go back to Confluence, the same job can push the file's text back when it changes.

### Company single sign-on (Okta, Entra ID, Keycloak)

Add your own sign-in routes in the extension (`/auth/sso/start`, `/auth/sso/callback`). After you verify the person, create a Lens session the same way Lens's GitHub and GitLab callbacks do in `lens/app.py` (`ctx.store.create_session(...)` and the session cookie), and replace `/login` with a page that links to your route. Lens still needs a GitHub or GitLab token to read repositories, so pair SSO with sign-in mode B (a service token); see [Sign-in Modes](sign-in-modes.md).

Copying the session-creation lines is unavoidable here. Mark them in `CUSTOMIZATIONS.md` as depending on `create_session` so they are re-checked at every update.

### Your own GitHub Enterprise or GitLab instance

This normally needs no code: the setup wizard takes your instance's address. Use an extension with `register_host_adapter` only if your instance needs something the built-in adapters don't do (a proxy, client certificates, a different token exchange). Subclass the built-in adapter and override only the methods that differ:

```python
from lens.hosts import register_host_adapter
from lens.hosts.gitlab import GitLabAdapter


class CorpGitLab(GitLabAdapter):
    def get_clone_url_with_auth(self, repo_full_name, user_token="", write=False):
        return super().get_clone_url_with_auth(repo_full_name, user_token, write).replace(
            "gitlab.corp", "gitlab-mirror.corp"
        )


def setup(app, ctx):
    register_host_adapter("gitlab", lambda host: CorpGitLab(
        base_url=host["base_url"], api_url=host["api_url"], sign_in_mode=host["sign_in_mode"],
        credentials=host.get("credentials") or {}, service_token=host.get("service_token") or "",
        service_token_expires_at=host.get("service_token_expires_at") or "",
    ))
```

### Switching a feature off

Replace its route with one that returns a 404 or redirects, and hide its button with a template override or a stylesheet rule in `lens_custom/static/`. For example, to turn off in-browser editing, replace `POST /projects/<pid>/doc/edit`.

### Branding

Add `lens_custom/static/org.css` and include it by overriding `base.html`, or replace `style.css` and `icon.svg` outright. Lens's Content Security Policy blocks inline styles and scripts and anything from another domain, so serve every file from `lens_custom/static/`.

---

## 5. The customizations ledger

`CUSTOMIZATIONS.md` at the root of your copy lists every way it differs from upstream. Upstream will never ship a file with this name. It is what lets an agent (or a new team member) take an update without guessing which differences are intentional.

Keep one entry per customization:

```markdown
# Customizations

Upstream: https://github.com/Hemanthkaruturi/Groundwork-Lens
Last synced to: v1.4.0 (commit 1a2b3c4) on 2027-02-10

## JIRA-REQUESTS: feature requests also open a Jira issue
- Why: product asks arrive in Jira; the Lens request is kept for GroundWork's agents.
- Kind: extension
- Files: lens_custom/jira.py, lens_custom/tests/test_jira.py
- Relies on: LensWriter.submit_request(...) arguments and return value
- How to check it works: submit a request in Lens; a Jira issue appears in project PROD.
- Owner: platform team

## SSO-LOGIN: sign in with Okta
- Kind: extension + marked edit
- Files: lens_custom/sso.py, lens/templates/login.html (CUSTOM(SSO-LOGIN))
- Relies on: LensStore.create_session, the session cookie name in lens/app.py
- How to check it works: sign out, sign in through Okta, land on the portfolio.
```

"Relies on" is the important line: it names the upstream code your change depends on, so an update that touches that code is noticed before it breaks.

---

## 6. Taking an upstream update

Follow these steps in order. A coding agent should stop and ask a person at each point marked **Ask**.

### Step 0: Check the starting point

```bash
git status                     # must be clean
git switch main && git pull origin main
python -m unittest discover -s tests -t .
python -m unittest discover -s lens_custom/tests -t .     # if you have custom tests
```

If tests fail before the update, fix that first, or note which ones fail so you don't blame the update for them.

### Step 1: See what's new

```bash
git fetch upstream --tags
git tag --list 'v*' --sort=-v:refname | head        # upstream release tags
```

Pick the target: the newest release tag, or `upstream/main` if upstream has no tags yet, or a specific fix you need. Prefer tags; they are tested releases.

```bash
TARGET=v1.5.0                                 # or upstream/main
BASE=$(git merge-base HEAD "$TARGET")
git log --oneline "$BASE..$TARGET"            # what's coming
git diff --stat "$BASE" "$TARGET"             # which files change
```

Read upstream's release notes (and `CHANGELOG.md` if the release has one) for the versions in between. Look for:

- **Database migrations**: `SCHEMA_VERSION` in `lens/store.py` going up. These run automatically on start and only go forward; see [section 8](#8-rolling-back).
- **Engine updates**: `ENGINE_VERSION` or `EXPORT_REVISION` in `engine/__init__.py`. After deploying, Lens re-reads every repository, which can take a while on large installs.
- **Breaking changes** to anything your ledger's "Relies on" lines name.

Now compare the incoming changes with your customizations:

```bash
# Upstream files that changed AND that your copy also changed:
comm -12 <(git diff --name-only "$BASE" "$TARGET" | sort) \
         <(git diff --name-only "$BASE" HEAD | sort)
```

Those files may conflict. Also check every "Relies on" entry in `CUSTOMIZATIONS.md` against `git diff "$BASE" "$TARGET"`: a customization can break without any conflict if the upstream code it calls changed.

**Ask** before going ahead if the update has a database migration and you can't take a backup, or if a "Relies on" item was removed or changed in a way you can't adapt to.

### Step 2: Merge on a branch

```bash
git switch -c "upstream-sync/${TARGET#upstream/}"
git merge --no-ff "$TARGET" -m "Merge upstream Lens $TARGET"
```

Use `merge`. Do not `rebase` your history onto upstream, `squash` upstream's commits, or copy files over by hand: each of these loses the shared history, and the next update then re-conflicts on everything.

If there are conflicts, resolve them as in [section 7](#7-resolving-conflicts), then `git add` the files and `git commit`.

### Step 3: Check your layer survived

```bash
# Every marked edit is still there; compare with the ledger:
git grep -n "CUSTOM(" -- ':!lens_custom' ':!CUSTOMIZATIONS.md' ':!docs/customizing-and-upgrading.md'

# You did not touch the engine or Lens's migrations (both should print nothing):
git diff "$TARGET" -- engine/
git diff "$TARGET" -- lens/store.py

# Upstream changes to templates you override (port what you want into your copies):
for t in lens_custom/templates/*.html; do
  git diff "$BASE" "$TARGET" -- "lens/templates/$(basename "$t")"
done
```

If upstream added an abstract method to `HostAdapter` and you have your own adapter, implement it; otherwise Lens fails with a `TypeError` the first time it uses your adapter.

### Step 4: Test

```bash
pip install -e ".[prod]"        # picks up new dependencies
python -m unittest discover -s tests -t .
python -m unittest discover -s lens_custom/tests -t .
```

Then start Lens against a **copy** of your production data directory and check the app by hand:

```bash
cp -r /path/to/prod/data /tmp/lens-upgrade-check
LENS_DATA_DIR=/tmp/lens-upgrade-check python -m lens
```

Open the portfolio and a project page, open `/admin/health` (it lists the extensions that loaded), and go through each "How to check it works" line in `CUSTOMIZATIONS.md`.

### Step 5: Record and review

Update the top of `CUSTOMIZATIONS.md` (`Last synced to:`) and any entries the update affected. If upstream now does something one of your customizations did, delete the customization and its entry.

Open a pull or merge request into `main` with this description:

```markdown
## Upstream update: <old version> → <new version>

**What upstream changed:** <a few lines from the release notes>
**Database migration:** yes/no (schema v<old> → v<new>)
**Engine changed:** yes/no (repos will be re-read after deploy)

**Conflicts and how they were resolved:**
- lens/templates/login.html: kept CUSTOM(SSO-LOGIN), took upstream's new layout around it.

**Customizations affected:**
- JIRA-REQUESTS: submit_request gained an argument; wrapper updated, test added.
- BRANDING: removed; upstream now supports a logo setting.

**Checks:** upstream tests ✅, custom tests ✅, manual check against a copy of prod data ✅
```

### Step 6: Deploy

Back up the data directory (see [Backup and Upgrade](backup-and-upgrade.md)), then deploy as usual. Lens also copies `lens.db` to `data/backups/` before any migration.

### Urgent single fix

If you need one upstream fix now and can't take the whole update:

```bash
git cherry-pick -x <upstream-commit>
```

`-x` records where the commit came from. The next full update merges cleanly over it.

---

## 7. Resolving conflicts

The goal is always the same: **keep upstream's change and keep your customization's intent.** Never drop either one silently.

| Conflict in | Resolve by |
| --- | --- |
| A file with a `CUSTOM(...)` block | Take upstream's version of the file, then put your marked block back where it now belongs. If upstream rewrote the code your block hooked into, rewrite the block to fit, or move it into `lens_custom/` if a hook now exists. |
| `engine/` | Take upstream's version. You should have no edits here; if you did, they belong upstream in GroundWork. |
| `lens/store.py` migrations | Take upstream's version. Move any migration of your own into your own database file. |
| `CUSTOMIZATIONS.md`, `lens_custom/` | These can't conflict with upstream; if they do, something upstream broke its promise ([section 9](#9-what-upstream-promises)). Report it. |
| Your deployment files (`Dockerfile`, `deploy/`) | Take upstream's version and re-apply your changes. Even better, keep your own deployment files under a new name (for example `deploy/org-compose.yml`) so they never conflict. |
| Tests in `tests/` | Take upstream's version. Your tests belong in `lens_custom/tests/`. |
| `requirements.txt`, `pyproject.toml` | Keep both sides' dependencies; take upstream's version numbers unless yours is newer for a reason recorded in the ledger. |
| Anything else | Read both sides and the upstream commit message (`git log "$BASE..$TARGET" -- <file>`). If you can't tell what the upstream change is for, or keeping both seems impossible: **Ask**. |

Things that are never acceptable while resolving a conflict:

- Dropping an upstream security fix or bug fix to make a conflict go away.
- Dropping a customization without recording it in the pull request and the ledger.
- Resolving with `git checkout --ours` or `--theirs` on a whole file without reading the diff.
- Turning off or deleting a failing test, upstream's or yours, to get the build green.

After resolving, `git diff "$TARGET"` shows everything your copy now does differently from upstream. Every hunk in it should belong to an entry in `CUSTOMIZATIONS.md`. Anything else is a leftover to remove or a customization to record.

---

## 8. Rolling back

Code rolls back with git: revert the merge commit on `main` (`git revert -m 1 <merge-commit>`) and redeploy.

Data needs care: Lens migrates its database forward on start and never back. If the update included a migration, stop Lens, restore `lens.db` from `data/backups/` (or from your own backup) and then start the old version. Snapshots are rebuilt from git, so a restored database loses nothing that lives in your repositories; it loses only Lens-side state written since the backup, such as sign-ins, followed projects and settings changes.

---

## 9. What upstream promises

So that your copy can update safely, upstream Lens commits to the following:

- **Reserved names.** Upstream will never add or change anything under `lens_custom/` (beyond the README it ships with) or `lens_custom/tests/`, never ship a `CUSTOMIZATIONS.md`, never add a database table starting with `custom_`, never read an environment variable starting with `LENS_CUSTOM_`, and never use `CUSTOM(` markers in its own code.
- **The extension hooks stay.** `setup(app, ctx)`, `LENS_EXTENSIONS`, route precedence for extensions, the `templates/` and `static/` overrides and `register_host_adapter` keep working within a major version. A change to them is listed as breaking in the release notes.
- **Release notes say what to watch.** Each release lists database migrations, engine updates and breaking changes to `ctx` services, `HostAdapter` and template names.
- **Requests for hooks are welcome.** If you had to make a marked edit, open an issue or pull request describing the hook that would have avoided it. Every hook added upstream is one less edit for everyone to carry.
