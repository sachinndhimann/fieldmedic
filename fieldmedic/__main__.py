"""fieldmedic CLI.

  python -m fieldmedic init  <repo>                 scaffold .fieldmedic/ (context stub)
  python -m fieldmedic adapt <repo>                 one-time: architect generates the profile
  python -m fieldmedic fix   <repo> "requirement"   DEFAULT: lean single-conversation fix,
                                                    gated by the repo's real test command
  python -m fieldmedic fix   <repo> --jira PROJ-12  fix a JIRA ticket
  python -m fieldmedic run   <repo> "requirement"   full 5-stage delivery cycle (large features)
  python -m fieldmedic poll  <repo>                 fetch queued JIRA tickets, fix each

Flags:
  --ci    unattended mode (GitHub Actions): no questions, no prompts;
          delivery = branch push + pull request instead of deploy gates.
"""

import argparse
import shutil
import sys
from pathlib import Path


def _repo(path_str: str) -> Path:
    repo = Path(path_str).resolve()
    if not repo.is_dir():
        sys.exit(f"Not a directory: {repo}")
    return repo


def main() -> None:
    parser = argparse.ArgumentParser(prog="fieldmedic", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="scaffold .fieldmedic/ in a target repo")
    p_init.add_argument("repo")

    p_adapt = sub.add_parser("adapt", help="one-time onboarding: generate the repo profile")
    p_adapt.add_argument("repo")
    p_adapt.add_argument("--force", action="store_true", help="regenerate an existing profile")

    p_fix = sub.add_parser(
        "fix", help="lean single-conversation fix, gated by real tests (default path)"
    )
    p_fix.add_argument("repo")
    p_fix.add_argument("requirement", nargs="?", default="")
    p_fix.add_argument("--jira", help="JIRA ticket key to use as the requirement")
    p_fix.add_argument("--ci", action="store_true", help="unattended mode (branch + PR)")

    p_run = sub.add_parser("run", help="full 5-stage delivery cycle (large features)")
    p_run.add_argument("repo")
    p_run.add_argument("requirement", nargs="?", default="")
    p_run.add_argument("--jira", help="JIRA ticket key to use as the requirement")
    p_run.add_argument("--ci", action="store_true", help="unattended mode (branch + PR)")

    p_poll = sub.add_parser("poll", help="fetch queued JIRA tickets and fix each")
    p_poll.add_argument("repo")
    p_poll.add_argument("--jql", help="override the JQL query")
    p_poll.add_argument("--ci", action="store_true", help="unattended mode (branch + PR)")
    p_poll.add_argument("--max", type=int, default=3, help="max tickets per poll (default 3)")

    args = parser.parse_args()
    repo = _repo(args.repo)

    if args.command == "init":
        from .profile import init_repo

        init_repo(repo)
        template = Path(__file__).resolve().parents[1] / "templates" / "fieldmedic.yml"
        workflows = repo / ".github" / "workflows"
        target = workflows / "fieldmedic.yml"
        if template.exists() and not target.exists():
            workflows.mkdir(parents=True, exist_ok=True)
            shutil.copy(template, target)
            print(f"Installed GitHub Action workflow: {target}")
        print(f'Next (one-time): python -m fieldmedic adapt "{repo}"')
        return

    if args.command == "adapt":
        from .architect import adapt
        from .profile import profile_path

        existing = profile_path(repo)
        if existing.exists() and not args.force:
            sys.exit(f"{existing} already exists. Use --force to regenerate.")
        adapt(repo)
        return

    if args.command in ("fix", "run"):
        if args.command == "fix":
            from .fix import run_fix as runner
        else:
            from .engine import run_delivery as runner

        ref = ""
        if args.jira:
            from .jira_client import fetch_issue

            requirement = fetch_issue(args.jira)
            ref = args.jira
        elif args.requirement:
            requirement = args.requirement
        else:
            sys.exit("Provide a requirement string or --jira TICKET-KEY.")
        ok = runner(repo, requirement, ci=args.ci, ref=ref)
        sys.exit(0 if ok else 1)

    if args.command == "poll":
        from .fix import run_fix
        from .jira_client import poll

        tickets = poll(jql=args.jql, max_results=args.max)
        if not tickets:
            print("No queued tickets matched the JQL. Nothing to do.")
            return
        print(f"{len(tickets)} ticket(s) queued.")
        failures = 0
        for key, requirement in tickets:
            print(f"\n{'#' * 60}\n# Ticket {key}\n{'#' * 60}")
            if not run_fix(repo, requirement, ci=args.ci, ref=key):
                failures += 1
        sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
