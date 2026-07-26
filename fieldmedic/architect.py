"""The Architect agent: one-time onboarding of a repository.

Explores the target repo (read-only), determines its technical architecture
— language, framework, build/test/deploy mechanics, conventions — and writes
<repo>/.fieldmedic/profile.json. Technology-agnostic by construction: it
reads what is actually in the repo (package.json, pom.xml, pyproject.toml,
angular.json, *.rockspec, Makefile, CI configs...) instead of assuming a stack.
"""

import json
import re
from pathlib import Path

from .backends import get_backend
from .profile import RepoProfile, context_path, save_profile
from .tools import build_tools

ARCHITECT_SYSTEM = """You are a software architect onboarding an automated
delivery agent onto an unfamiliar repository. Explore it with your tools:
manifest files (package.json, pyproject.toml, pom.xml, build.gradle,
angular.json, *.rockspec, go.mod, Cargo.toml, Makefile...), CI configs,
README, source layout, existing tests, deploy configs (wrangler.toml,
Dockerfile, serverless.yml, k8s manifests...). Read enough real source files
to understand conventions, not just manifests.

Then produce a profile. Your FINAL message must contain exactly one ```json
fenced block with this shape (all values strings unless noted):

{
  "name": "short-repo-name",
  "summary": "One paragraph: what this application is and does.",
  "context_md": "Standing context for every delivery agent, in markdown: domain and purpose; architecture and tech stack; source layout (key files/dirs); coding conventions actually observed in the code; hard constraints (things changes must never break: secret handling, style systems, public APIs, no-build-step...). Write it for an engineer who has never seen the repo.",
  "verification_strategy": "Concrete instructions for a verification agent: exact commands that run the existing tests/linters/build (with working directory), what to do when no tests exist for the changed area, and which structural checks matter for this stack. Target the layers where THIS app actually breaks.",
  "complexity": "simple | standard | complex",
  "commands": {
    "install": "dependency install command, or null",
    "test": "test command, or null",
    "preview_deploy": "command for a preview/staging deploy, or null if unknown",
    "promote_deploy": "command to deploy/promote to production, or null if unknown"
  },
  "notes": "Anything a human should review or fill in - especially unknown deploy mechanics."
}

Complexity guide: simple = small repo, low blast radius, verification alone
can gate changes. standard = typical app; triage decides per change.
complex = large or multi-module codebase, high blast radius; every change
deserves the full analyst + QA treatment.

Never invent deploy commands - if deployment mechanics are not evident from
the repo, use null and say so in notes. Base everything on evidence you read."""


def _extract_json(text: str) -> dict:
    fences = re.findall(r"```json\s*(.*?)```", text, re.DOTALL)
    if not fences:
        raise ValueError("Architect produced no ```json block")
    return json.loads(fences[-1])


def adapt(repo: Path) -> Path:
    backend = get_backend()
    tools = build_tools(repo)
    read_tools = [tools["list_files"], tools["read_file"], tools["run_command"]]

    task = "Onboard the repository at the tool root and produce its profile."
    ctx = context_path(repo)
    if ctx.exists():
        task += (
            "\n\nThe client team provided extra context - factor it into the "
            f"profile:\n\n{ctx.read_text(encoding='utf-8')}"
        )

    print("\n=== ARCHITECT (one-time repo onboarding) ===")
    report = backend.run(ARCHITECT_SYSTEM, task, read_tools)
    print(f"\n{report}\n")

    data = _extract_json(report)
    prof = RepoProfile.from_dict(data)
    path = save_profile(repo, data)

    print(f"Profile written: {path}")
    print(f"  name:       {prof.name}")
    print(f"  complexity: {prof.complexity}")
    for key, value in (prof.commands or {}).items():
        print(f"  {key}: {value}")
    if prof.notes:
        print(f"  NOTES FOR HUMAN REVIEW: {prof.notes}")
    return path
