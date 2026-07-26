"""Lean fix mode: agentic triage-fixing with the fewest tokens possible.

The default path for tickets and bug fixes. Design principles:

  1. ZERO-TOKEN GATES. The engine (plain Python) runs the repo's test command
     before any model call and feeds the failure output straight into the
     fixer's prompt - the agent starts at the failure, it doesn't pay tokens
     to rediscover it. The same command re-runs after the fix as the pass/
     fail gate: deterministic exit codes decide, not model self-assessment.
  2. ONE CONVERSATION. Explore -> fix -> self-check happens in a single
     agent conversation (context loaded once, prompt cache warm), instead of
     the five separate stage conversations of the full delivery cycle.
  3. Retries are bounded and only happen when the deterministic gate fails.

Use the full delivery cycle (engine.run_delivery) for large features that
need requirements analysis and QA review; use fix for everything else.
"""

import os
import subprocess
from pathlib import Path

from .backends import get_backend
from .engine import MAX_FIX_ROUNDS, _deliver_ci, _deliver_interactive
from .profile import load_profile
from .tools import build_tools

TEST_TIMEOUT_SECONDS = 900

FIXER_RULES = """Your job is to resolve the requirement below with the
smallest correct change.

Work efficiently - every token costs the team money:
- Do NOT survey the repository. Go straight to the files implicated by the
  requirement and the test output; read only what you need.
- Make the minimal change that resolves the issue. No refactors, no
  drive-by cleanups, no extra error handling.
- If a test command is provided in your task, run it yourself with
  run_command after changing code, and iterate until it passes - fixing
  within this conversation is far cheaper than a retry from scratch.
- Do not commit and do not deploy.

Finish with a short summary: root cause, what you changed, and how you
verified it."""

FIXER_RULES_CI_SUFFIX = """
You are running unattended - there is no user to ask. Where the requirement
is ambiguous, make the most conservative reasonable assumption and state it
in your summary."""


def _run_tests(repo: Path, cmd: str) -> tuple[bool, str]:
    """Deterministic gate: run the repo's test command, return (passed, tail)."""
    print(f"  [gate] $ {cmd}")
    try:
        result = subprocess.run(
            cmd, shell=True, cwd=repo, capture_output=True, text=True,
            timeout=TEST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, "test command timed out"
    output = (result.stdout + result.stderr).strip()
    if len(output) > 8000:
        output = "... (truncated)\n" + output[-8000:]  # the tail has the failures
    return result.returncode == 0, f"exit code: {result.returncode}\n{output}"


def run_fix(repo: Path, requirement: str, ci: bool = False, ref: str = "") -> bool:
    """Run the lean fix loop. Returns True if the change passed the gates."""
    prof = load_profile(repo)
    backend = get_backend()
    tools = build_tools(repo)

    agent_tools = [
        tools["list_files"], tools["read_file"], tools["run_command"],
        tools["write_file"], tools["edit_file"],
    ]
    if not ci:
        agent_tools.append(tools["ask_user"])

    test_cmd = os.environ.get("FIELDMEDIC_TEST_CMD") or (prof.commands or {}).get("test")

    print(f"Repository:  {repo}")
    print(f"Profile:     {prof.name} | mode: fix ({'CI' if ci else 'interactive'})")
    print(f"Requirement: {requirement}")

    # Zero-token pre-gate: capture the current test state before any model call.
    baseline = ""
    if test_cmd:
        passed, output = _run_tests(repo, test_cmd)
        state = "PASSING" if passed else "FAILING"
        baseline = (
            f"\n\nTest command: {test_cmd}\n"
            f"Current test state BEFORE your change: {state}\n{output}\n"
            "After your change, this command must exit 0."
        )
        print(f"  [gate] baseline tests: {state}")
    else:
        print("  [gate] no test command in profile - deterministic gate disabled.")

    system = (
        f"You are a software engineer fixing an issue in this application:\n\n"
        f"{prof.context_md}\n\n{FIXER_RULES}"
        + (FIXER_RULES_CI_SUFFIX if ci else "")
    )
    task = f"Requirement:\n\n{requirement}{baseline}"

    # Fix, gated deterministically; bounded retries only on gate failure.
    for attempt in range(1 + MAX_FIX_ROUNDS):
        print(f"\n=== FIXER (attempt {attempt + 1}) ===")
        summary = backend.run(system, task, agent_tools)
        print(f"\n{summary}\n")

        if not test_cmd:
            print("No test gate - accepting the fixer's change. Review the diff carefully.")
            break
        passed, output = _run_tests(repo, test_cmd)
        if passed:
            print("  [gate] tests PASS - change accepted.")
            break
        print("  [gate] tests FAIL - retrying with the failure output.")
        task = (
            f"Requirement:\n\n{requirement}\n\n"
            f"A previous attempt was made but the test gate still fails.\n"
            f"Inspect the current state with git diff, then fix it.\n"
            f"Test command: {test_cmd}\nFailing output:\n{output}"
        )
    else:
        print(f"Fix abandoned: test gate still failing after {1 + MAX_FIX_ROUNDS} attempts.")
        print("Nothing shipped. The working tree holds the last attempt for inspection.")
        return False

    if ci:
        _deliver_ci(repo, requirement, ref)
    else:
        _deliver_interactive(repo, prof)
    return True
