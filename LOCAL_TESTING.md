# Testing fieldmedic locally (before GitHub Actions)

Everything the GitHub Action does, the CLI does locally. Test the full cycle
on your machine first — you can watch every stage, keep changes off GitHub,
and only wire up the Action once you trust the behavior.

## 0. Prerequisites

```powershell
# from the fieldmedic/ folder
pip install anthropic                      # or activate a venv that has it
$env:ANTHROPIC_API_KEY = "sk-ant-..."      # platform.claude.com -> API keys
```

The target repo must be a **git clone** (verification uses `git diff`;
CI-mode delivery pushes a branch).

## 1. Onboard the target repo (one-time)

```powershell
python -m fieldmedic init  C:\path\to\repo     # scaffolds .fieldmedic/ + workflow file
python -m fieldmedic adapt C:\path\to\repo     # architect agent writes profile.json
```

Then open `<repo>\.fieldmedic\profile.json` and review it: the summary,
verification strategy, complexity, and especially `commands` (fill in any
`null` deploy commands or leave them null to disable deploys). Optionally add
team knowledge to `<repo>\.fieldmedic\context.md`.

**Checkpoint:** the profile reads like an accurate briefing of your repo.
If not, edit it by hand or re-run with `adapt --force`.

## 2. Safe interactive run (nothing leaves your machine)

```powershell
python -m fieldmedic fix C:\path\to\repo "a small, real requirement"
```

(`fix` is the lean, test-gated default. Substitute `run` to test the full
5-stage delivery cycle — same gates and flags apply.)

What to watch for:

- **TRIAGE** picks SMALL or LARGE sensibly for your requirement.
- **ANALYST** (LARGE only) asks *you* questions in the terminal — answer them.
- **DEVELOPER** `[tool]` lines show which files it reads/edits.
- **VERIFICATION / QA** end with `RESULT:` / `VERDICT:` lines.
- At the deploy gate, **answer `n`** — nothing is pushed anywhere.

Then inspect and reset:

```powershell
cd C:\path\to\repo
git diff          # exactly what the agent changed
git checkout .    # discard everything; ready for the next test run
```

Repeat this loop until the diffs consistently look like changes you'd accept
from a teammate. This run → diff → discard cycle is the core local test.

## 3. Rehearse CI mode (what the Action actually runs)

```powershell
python -m fieldmedic fix C:\path\to\repo "same requirement" --ci
```

`--ci` behaves exactly like the GitHub Action: no questions (the analyst
records its assumptions in the spec — read them!), no deploy prompts, and at
the end it **does a real push** of a `fieldmedic/<slug>` branch to `origin`
and attempts `gh pr create`. It never touches your production branch.

Verify afterwards:

- A `fieldmedic/...` branch exists on GitHub with a sensible commit.
- The PR (if `gh` is installed and authenticated) describes the requirement.
- Clean up test branches: `git push origin --delete fieldmedic/<slug>`.

If you want a fully offline rehearsal of CI mode, point `origin` at a local
bare repo first:

```powershell
git clone --bare C:\path\to\repo C:\tmp\fake-remote.git
cd C:\path\to\repo
git remote set-url origin C:\tmp\fake-remote.git
# ...run with --ci, inspect, then set the URL back
```

## 4. Test the JIRA path (optional)

```powershell
$env:JIRA_BASE_URL  = "https://yourteam.atlassian.net"
$env:JIRA_EMAIL     = "you@company.com"
$env:JIRA_API_TOKEN = "..."

python -m fieldmedic fix  C:\path\to\repo --jira PROJ-123      # one ticket
python -m fieldmedic poll C:\path\to\repo                      # what the Friday cron does
```

`poll` uses JQL `labels = "fieldmedic" AND status = "To Do"` by default
(override with `--jql` or `JIRA_JQL`). Create one test ticket with that
label, run `poll`, and confirm it's picked up. Combine with `--ci` to
rehearse the exact scheduled-Action behavior.

## 5. Gotchas

- **Uncommitted manual edits blur the diff.** Verification/QA read
  `git diff`; commit your own edits before triggering so the agent's diff is
  clean. (Planting a bug to demo a fix? Commit the bug first.)
- **Fix loops are bounded.** If a run ends with "still failing after N
  rounds", nothing shipped — read the verification/QA reports, refine the
  requirement or profile, and re-run.
- **CI mode pushes for real.** Use the bare-repo trick above if that's not
  acceptable during testing.
- **Model/rounds knobs:** `FIELDMEDIC_MODEL`, `FIELDMEDIC_MAX_FIX_ROUNDS`,
  `FIELDMEDIC_PREVIEW_CMD`, `FIELDMEDIC_PROMOTE_CMD` env vars override
  defaults and profile commands.

## 6. Graduating to GitHub Actions

Once steps 2–4 behave, the Action needs only:

1. Commit `.fieldmedic/` and `.github/workflows/fieldmedic.yml` to the repo
   (edit the tool-checkout placeholder in the workflow).
2. Add repo secrets: `ANTHROPIC_API_KEY`, and for JIRA:
   `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`.
3. Trigger once manually from the Actions tab with a small requirement, and
   review the PR it opens — that's the same thing you rehearsed in step 3.
