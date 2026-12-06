"""Command-line interface for TaskForge."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_REPOSITORIES = {
    "https://github.com/pallets/click": "click",
    "https://github.com/colinhacks/zod": "zod",
    "https://github.com/open-source-parsers/jsoncpp": "jsoncpp",
}


class TaskForgeError(Exception):
    """A user-correctable validation or packaging error."""


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise TaskForgeError(result.stderr.strip() or "git command failed")
    return result.stdout.strip()


def validate_spec(spec: dict) -> tuple[str, str]:
    required = (
        "name", "title", "repository", "commit", "instruction", "acceptance_checks",
        "solution_patch", "baseline_test_command", "test_command", "acceptance_tests_dir",
    )
    missing = [key for key in required if not spec.get(key)]
    if missing:
        raise TaskForgeError(f"Missing required fields: {', '.join(missing)}")
    name = spec["name"]
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise TaskForgeError("name must use lowercase letters, numbers, and hyphens")
    repo_url = spec["repository"].rstrip("/")
    if repo_url not in ALLOWED_REPOSITORIES:
        allowed = ", ".join(ALLOWED_REPOSITORIES)
        raise TaskForgeError(f"repository is not on the organizer allowlist: {allowed}")
    commit = spec["commit"]
    if not re.fullmatch(r"[0-9a-fA-F]{40}", commit):
        raise TaskForgeError("commit must be a full 40-character Git SHA")
    parsed = urlparse(repo_url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        raise TaskForgeError("repository URL must use HTTPS on github.com")
    checks = spec["acceptance_checks"]
    if not isinstance(checks, list) or not checks or not all(isinstance(item, str) and item.strip() for item in checks):
        raise TaskForgeError("acceptance_checks must be a non-empty list of strings")
    if not isinstance(spec["test_command"], str) or not spec["test_command"].strip():
        raise TaskForgeError("test_command must be a repository-specific command")
    if not isinstance(spec["baseline_test_command"], str) or not spec["baseline_test_command"].strip():
        raise TaskForgeError("baseline_test_command must verify the unmodified repository")
    return ALLOWED_REPOSITORIES[repo_url], commit.lower()


def package(spec_path: Path, repo: Path, out: Path) -> Path:
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TaskForgeError(f"Cannot read task specification: {exc}") from exc
    repo_name, commit = validate_spec(spec)
    repo = repo.resolve()
    if not (repo / ".git").exists():
        raise TaskForgeError("repo must be a local Git checkout")
    actual_origin = run_git(repo, "remote", "get-url", "origin").removesuffix(".git").rstrip("/")
    if actual_origin != spec["repository"].rstrip("/"):
        raise TaskForgeError(f"origin mismatch: expected {spec['repository']}, found {actual_origin}")
    if run_git(repo, "status", "--porcelain"):
        raise TaskForgeError("checkout is dirty; use a clean checkout at the selected baseline")
    resolved = run_git(repo, "rev-parse", f"{commit}^{{commit}}")
    if resolved.lower() != commit:
        raise TaskForgeError("selected commit could not be resolved exactly")
    if run_git(repo, "rev-parse", "HEAD").lower() != commit:
        raise TaskForgeError("checkout HEAD must equal the selected baseline commit")

    patch_path = (spec_path.parent / spec["solution_patch"]).resolve()
    if not patch_path.is_file():
        raise TaskForgeError(f"solution patch not found: {patch_path}")
    patch = patch_path.read_bytes()
    if not patch.strip():
        raise TaskForgeError("solution patch is empty")
    patch_check = subprocess.run(
        ["git", "-C", str(repo), "apply", "--check", str(patch_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if patch_check.returncode:
        raise TaskForgeError("solution patch does not apply to the selected baseline: " + patch_check.stderr.strip())
    acceptance_tests = (spec_path.parent / spec["acceptance_tests_dir"]).resolve()
    if not acceptance_tests.is_dir() or not any(file.is_file() for file in acceptance_tests.rglob("*")):
        raise TaskForgeError("acceptance_tests_dir must contain at least one verifier file")
    patch_hash = hashlib.sha256(patch).hexdigest()
    task_dir = out.resolve() / spec["name"]
    if task_dir.exists():
        raise TaskForgeError(f"output already exists: {task_dir}")

    task_dir.mkdir(parents=True)
    (task_dir / "environment").mkdir()
    (task_dir / "solution").mkdir()
    (task_dir / "tests").mkdir()
    (task_dir / "task.toml").write_text(
        'schema_version = "1.4"\n\n'
        '[task]\n'
        f'name = "taskforge/{spec["name"]}"\n'
        f'description = {json.dumps(spec["title"])}\n\n'
        '[metadata]\n'
        'category = "programming"\n\n'
        '[agent]\n'
        'timeout_sec = 1800.0\n\n'
        '[environment]\n'
        'build_timeout_sec = 600.0\n'
        'workdir = "/workspace"\n'
        'network_mode = "public"\n\n'
        '[verifier]\n'
        'timeout_sec = 300.0\n', encoding="utf-8")
    checks = "\n".join(f"- {item}" for item in spec["acceptance_checks"])
    (task_dir / "instruction.md").write_text(
        f"# {spec['title']}\n\n{spec['instruction'].strip()}\n\n"
        f"## Acceptance checks\n\n{checks}\n", encoding="utf-8")
    (task_dir / "environment" / "Dockerfile").write_text(
        "FROM python:3.12-slim\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n"
        f"RUN git clone {spec['repository']} /workspace \\\n"
        f"    && git -C /workspace checkout --detach {commit}\n"
        "WORKDIR /workspace\n", encoding="utf-8")
    dockerfile = task_dir / "environment" / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8") + f"RUN {spec['baseline_test_command']}\n", encoding="utf-8")
    shutil.copyfile(patch_path, task_dir / "solution" / "solution.patch")
    (task_dir / "solution" / "solve.sh").write_text(
        "#!/bin/sh\nset -eu\n"
        "git -C /workspace apply /solution/solution.patch\n", encoding="utf-8")
    for source_file in acceptance_tests.rglob("*"):
        if source_file.is_file():
            relative = source_file.relative_to(acceptance_tests)
            if relative.as_posix() == "test.sh":
                raise TaskForgeError("acceptance_tests_dir must not contain test.sh; TaskForge writes the Harbor entry point")
            destination = task_dir / "tests" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_file, destination)
    (task_dir / "tests" / "test.sh").write_text(
        "#!/bin/sh\nset -u\n"
        "mkdir -p /logs/verifier\n"
        "cd /workspace\n"
        "# The reviewer-provided command executes inside Harbor's task container.\n"
        f"if {spec['test_command']}; then\n"
        "  printf '1\\n' > /logs/verifier/reward.txt\n"
        "else\n"
        "  printf '0\\n' > /logs/verifier/reward.txt\n"
        "  exit 1\n"
        "fi\n", encoding="utf-8")
    manifest = {
        "prototype": "TaskForge 0.1.0",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": spec["repository"],
        "repository_name": repo_name,
        "baseline_commit": commit,
        "solution_patch_sha256": patch_hash,
        "status": "scaffold_requires_human_review_and_real_verifier",
    }
    (task_dir / "taskforge-provenance.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return task_dir


def main() -> int:
    parser = argparse.ArgumentParser(prog="taskforge", description="Package a reviewed feature task for Harbor.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("package", help="validate a clean baseline and create a Harbor task scaffold")
    build.add_argument("spec", type=Path)
    build.add_argument("--repo", required=True, type=Path)
    build.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        path = package(args.spec, args.repo, args.out)
    except TaskForgeError as exc:
        print(f"taskforge: {exc}", file=sys.stderr)
        return 2
    print(f"Created review-required Harbor scaffold: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

