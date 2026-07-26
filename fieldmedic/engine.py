"""The delivery engine: profile-driven agentic delivery cycle for any repo.

  requirement (typed, or a JIRA ticket)
      |
  TRIAGE  -> SMALL: developer -> verification (1 fix round)
          -> LARGE: analyst -> developer -> verification -> QA (bounded loop)
      |
  DELIVERY
      interactive mode: preview deploy -> human inspects -> human promotes
      ci mode (GitHub Action): push a branch + open a PR - humans review there

Profile complexity -> pipeline weight:
  simple    triage runs; QA always skipped (verification gates alone)
  standard  triage decides per change
  complex   triage skipped (always full path), one extra fix round
"""

import os
import re
import subprocess
from pathlib import Path

from .backends import get_backend
from .profile import RepoProfile, load_profile
from .tools import build_tools

MAX_FIX_ROUNDS = int(os.environ.get("FIELDMEDIC_MAX_FIX_ROUNDS", "2"))

TRIAGE_RULES = """Classify the incoming requirement so the pipeline can route it.

SMALL = low-risk and localized: copy/content edits, cosmetic tweaks within
existing conventions, small isolated fixes.
LARGE = anything else: new features, multi-file changes, anything touching
security/payment/API-contract/deploy-critical code, or a requirement
ambiguous enough to need clarification.

Peek at files only if the classification genuinely depends on it (a couple
of reads at most). When unsure, choose LARGE.
End your final message with exactly one line: SIZE: SMALL or SIZE: LARGE,
preceded by one sentence of reasoning."""

ANALYST_RULES_INTERACTIVE = """Explore the codebase with your tools to
understand what exists today. If the requirement is ambiguous or missing
details, use ask_user to clarify - one specific question at a time, and only
questions that materially change the implementation. Do not ask about things
you can answer by reading the code.

When you have everything, output the final implementation spec as plain text:
what to change, in which files, acceptance criteria, and anything explicitly
out of scope. The spec is handed to a developer who will not talk to the user."""

ANALYST_RULES_CI = """Explore the codebase with your tools to understand what
exists today. You are running unattended - there is no user to ask. Where the
requirement is ambiguous, make the most conservative reasonable assumption
and record it explicitly in an 'Assumptions' section of the spec so human
reviewers can catch a wrong one.

Output the final implementation spec as plain text: what to change, in which
files, acceptance criteria, assumptions made, and anything explicitly out of
scope. The spec is handed to a developer."""

DEVELOPER_RULES = """Implement the spec in the repository using your file
tools. Read files before editing them. Follow the conventions described in
the repo context above and the ones you observe in neighboring code. Make
the smallest change that satisfies the spec - no refactors, no extras.
Do not deploy and do not commit. When done, summarize what you changed and why."""

VERIFICATION_RULES = """Verify the change at the layer where this app
actually breaks. Start with run_command: 'git status' and 'git diff' to see
exactly what changed, then follow the repo's verification strategy below.
If the implementation is wrong, do NOT fix it - report the problem precisely.
End your final message with exactly one line: RESULT: PASS or RESULT: FAIL,
followed by a short report of what you checked and found.

Repo verification strategy:
"""

QA_RULES = """Use run_command with git diff (or read the files) to inspect
the changes, and compare them against the spec's acceptance criteria. Check
for: unmet criteria, obvious bugs, broken existing behavior, violated repo
constraints, and anything the spec forbade. You may run the project's checks.
End your final message with exactly one line: VERDICT: PASS or VERDICT: FAIL,
followed by a numbered list of issues if failing."""


def _system(role: str, prof: RepoProfile, rules: str) -> str:
    return f"You are {role} for this application:\n\n{prof.context_md}\n\n{rules}"


def _stage(backend, name: str, system: str, task: str, tools: list) -> str:
    print(f"\n=== {name} ===")
    text = backend.run(system, task, tools)
    print(f"\n{text}\n")
    return text


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]
    return slug or "change"


def run_delivery(repo: Path, requirement: str, ci: bool = False, ref: str = "") -> bool:
    """Run the delivery cycle. Returns True if changes passed all gates.

    ref: short identifier for branch/commit naming (e.g. a JIRA key).
    """
    prof = load_profile(repo)
    backend = get_backend()
    tools = build_tools(repo)

    read_tools = [tools["list_files"], tools["read_file"], tools["run_command"]]
    write_tools = read_tools + [tools["write_file"], tools["edit_file"]]

    print(f"Repository:  {repo}")
    print(f"Profile:     {prof.name} (complexity: {prof.complexity})")
    print(f"Mode:        {'CI (unattended)' if ci else 'interactive'}")
    print(f"Requirement: {requirement}")

    # Triage - unless complexity predetermines the route
    if prof.complexity == "complex":
        print(">>> Profile complexity 'complex': full cycle, no triage.")
        is_small = False
    else:
        triage_report = _stage(
            backend, "TRIAGE",
            _system("a change-triage engineer", prof, TRIAGE_RULES),
            f"Requirement:\n\n{requirement}", read_tools,
        )
        is_small = "SIZE: SMALL" in triage_report.upper()

    run_qa = (not is_small) and prof.complexity != "simple"

    if is_small:
        print(">>> Routed as SMALL change: skipping analyst and QA stages.")
        spec = (
            f"{requirement}\n\n(Triaged as a small, low-risk change - implement "
            "exactly this, nothing more.)"
        )
        fix_rounds = 1
    else:
        print(">>> Running the full cycle." + ("" if run_qa else " (QA skipped: simple repo)"))
        analyst_rules = ANALYST_RULES_CI if ci else ANALYST_RULES_INTERACTIVE
        analyst_tools = read_tools if ci else read_tools + [tools["ask_user"]]
        spec = _stage(
            backend, "ANALYST",
            _system("a requirements analyst", prof, analyst_rules),
            f"Requirement:\n\n{requirement}", analyst_tools,
        )
        fix_rounds = MAX_FIX_ROUNDS + (1 if prof.complexity == "complex" else 0)

    verification_system = _system(
        "a verification engineer", prof,
        VERIFICATION_RULES + (prof.verification_strategy or "Run whatever tests/linters the repo provides."),
    )

    feedback = ""
    for round_number in range(1 + fix_rounds):
        dev_task = f"Implement this spec:\n\n{spec}"
        if feedback:
            dev_task += f"\n\nA previous attempt was rejected. Fix these issues:\n{feedback}"
        dev_summary = _stage(
            backend, f"DEVELOPER (round {round_number + 1})",
            _system("a careful software developer", prof, DEVELOPER_RULES),
            dev_task, write_tools,
        )

        verify_report = _stage(
            backend, "VERIFICATION", verification_system,
            f"Spec:\n{spec}\n\nDeveloper's summary of changes:\n{dev_summary}",
            write_tools,
        )
        verified = "RESULT: PASS" in verify_report.upper()

        if not run_qa:
            if verified:
                break
            feedback = f"Verification report:\n{verify_report}"
            print(">>> Verification failed - sending back to the developer.")
            continue

        qa_report = _stage(
            backend, "QA REVIEW",
            _system("a QA reviewer", prof, QA_RULES),
            f"Spec:\n{spec}\n\nDeveloper's summary:\n{dev_summary}\n\n"
            f"Verification report:\n{verify_report}", read_tools,
        )
        if verified and "VERDICT: PASS" in qa_report.upper():
            break
        feedback = f"Verification report:\n{verify_report}\n\nQA report:\n{qa_report}"
        print(">>> Verification or QA failed - sending back to the developer.")
    else:
        print(f"Delivery stopped: still failing after {1 + fix_rounds} round(s). Nothing shipped.")
        return False

    if ci:
        _deliver_ci(repo, requirement, ref)
    else:
        _deliver_interactive(repo, prof)
    return True


def _sh(cmd: str, cwd: Path) -> int:
    print(f"  $ {cmd}")
    return subprocess.run(cmd, shell=True, cwd=cwd, text=True).returncode


def _deliver_ci(repo: Path, requirement: str, ref: str) -> None:
    """Unattended delivery: push a branch and open a PR. Humans review there.
    Never touches the production branch."""
    print("=== DELIVERY (CI mode: branch + pull request) ===")
    branch = f"fieldmedic/{_slug(ref or requirement)}"
    title = (ref + ": " if ref else "") + requirement.splitlines()[0][:70]
    if _sh(f'git checkout -B "{branch}"', repo) != 0:
        return
    if _sh(f'git add -A && git commit -m "fieldmedic: {title}"', repo) != 0:
        print("Nothing to commit - no changes were produced.")
        return
    if _sh(f'git push -f origin "{branch}"', repo) != 0:
        return
    # PR creation is best-effort; requires gh CLI + GH_TOKEN in the runner.
    _sh(
        f'gh pr create --head "{branch}" --title "{title}" '
        f'--body "Automated change by fieldmedic. Requirement: {requirement[:400]}" '
        "|| echo PR creation skipped - open one manually.",
        repo,
    )


def _deliver_interactive(repo: Path, prof: RepoProfile) -> None:
    """Attended delivery: preview deploy, human inspects, human promotes.
    Commands come from env overrides, then the repo profile."""
    preview_cmd = os.environ.get("FIELDMEDIC_PREVIEW_CMD") or (prof.commands or {}).get("preview_deploy")
    promote_cmd = os.environ.get("FIELDMEDIC_PROMOTE_CMD") or (prof.commands or {}).get("promote_deploy")

    print("=== DELIVERY ===")
    if not preview_cmd and not promote_cmd:
        print(
            "No deploy commands in this repo's profile - changes are staged in the\n"
            "working tree. Add commands.preview_deploy / promote_deploy to\n"
            ".fieldmedic/profile.json to enable deployment."
        )
        return

    if preview_cmd:
        print(f"Preview command: {preview_cmd}\n  (in {repo})")
        if input("All checks passed. Run the PREVIEW deploy? [y/N] ").strip().lower() != "y":
            print("Delivery skipped. Changes remain in the working tree.")
            return
        if _sh(preview_cmd, repo) != 0:
            print("Preview deploy failed - not promoting.")
            return
        print("\nPreview deployed - inspect it before promoting.")

    if promote_cmd:
        if input("Promote to PRODUCTION? [y/N] ").strip().lower() != "y":
            print(f"Left on preview. Promote later with: {promote_cmd}")
            return
        if _sh(promote_cmd, repo) == 0:
            print("\nPromoted to production.")
        else:
            print("\nPromotion failed - check output above.")
