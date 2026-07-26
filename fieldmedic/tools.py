"""Agent tools, confined to the target repository."""

import subprocess
from pathlib import Path

from anthropic import beta_tool

COMMAND_TIMEOUT_SECONDS = 600
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "target", "dist", "build", ".fieldmedic"}


def build_tools(repo: Path) -> dict:
    def _resolve(path: str) -> Path:
        resolved = (repo / path).resolve()
        if not resolved.is_relative_to(repo):
            raise ValueError(f"Path escapes the repository: {path}")
        return resolved

    @beta_tool
    def list_files(directory: str = ".") -> str:
        """List files and subdirectories at a path inside the repository.

        Args:
            directory: Path relative to the repo root. Defaults to the root.
        """
        try:
            target = _resolve(directory)
            entries = [
                p.name + ("/" if p.is_dir() else "")
                for p in sorted(target.iterdir())
                if p.name not in SKIP_DIRS
            ]
            return "\n".join(entries) or "(empty directory)"
        except Exception as e:
            return f"Error: {e}"

    @beta_tool
    def read_file(path: str) -> str:
        """Read a text file inside the repository.

        Args:
            path: File path relative to the repo root.
        """
        try:
            content = _resolve(path).read_text(encoding="utf-8", errors="replace")
            if len(content) > 60000:
                content = content[:60000] + "\n... (file truncated)"
            return content
        except Exception as e:
            return f"Error: {e}"

    @beta_tool
    def write_file(path: str, content: str) -> str:
        """Create or overwrite a text file inside the repository.

        Args:
            path: File path relative to the repo root.
            content: Full new content of the file.
        """
        try:
            target = _resolve(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return f"Wrote {len(content)} characters to {path}"
        except Exception as e:
            return f"Error: {e}"

    @beta_tool
    def edit_file(path: str, old_text: str, new_text: str) -> str:
        """Replace an exact text snippet in a repository file.

        Args:
            path: File path relative to the repo root.
            old_text: Exact existing text to replace. Must appear exactly once.
            new_text: Replacement text.
        """
        try:
            target = _resolve(path)
            content = target.read_text(encoding="utf-8")
            count = content.count(old_text)
            if count == 0:
                return "Error: old_text not found in file"
            if count > 1:
                return f"Error: old_text appears {count} times; provide a unique snippet"
            target.write_text(content.replace(old_text, new_text), encoding="utf-8")
            return f"Edited {path}"
        except Exception as e:
            return f"Error: {e}"

    @beta_tool
    def run_command(command: str) -> str:
        """Run a shell command in the repository root and return its output.

        Use for: git status/diff, dependency installs, builds, running the
        project's test suite or linters. Times out after 10 minutes.

        Args:
            command: The shell command to execute.
        """
        print(f"    $ {command}")
        try:
            result = subprocess.run(
                command, shell=True, cwd=repo, capture_output=True,
                text=True, timeout=COMMAND_TIMEOUT_SECONDS,
            )
            output = (result.stdout + result.stderr).strip()
            if len(output) > 20000:
                output = output[:20000] + "\n... (output truncated)"
            return f"exit code: {result.returncode}\n{output}"
        except subprocess.TimeoutExpired:
            return "Error: command timed out after 10 minutes"
        except Exception as e:
            return f"Error: {e}"

    @beta_tool
    def ask_user(question: str) -> str:
        """Ask the user (product owner) a clarifying question and get their answer.

        Args:
            question: A single, specific question about the requirement.
        """
        print(f"\n  [question] {question}")
        return input("  your answer> ").strip()

    return {
        "list_files": list_files,
        "read_file": read_file,
        "write_file": write_file,
        "edit_file": edit_file,
        "run_command": run_command,
        "ask_user": ask_user,
    }
