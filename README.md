# TaskForge — Coding Task Factory

**Innodata AI Hackathon prototype | Track: Coding Task Factory**

TaskForge is a local-first pipeline concept for turning a clean, pinned open-source repository into reviewable feature-development benchmark packages. The first prototype focuses on the parts we can verify deterministically: allowed-repository checks, commit pinning, worktree cleanliness, package generation, provenance, and a test gate. Task wording and reference implementations remain human-reviewed; this prototype does not claim that a language model has generated or validated tasks.

## Hackathon constraints

- Select one of the organizer-listed repositories: `pallets/click`, `colinhacks/zod`, or `open-source-parsers/jsoncpp`.
- Start from a real commit SHA in a clean checkout where the existing test suite passes.
- Create feature-development tasks. Bug fixes and tasks based on modified starting repositories are out of scope.
- Track 1 requires five substantively different tasks from one repository; renaming or paraphrasing a task is not enough.
- Package each task for Harbor and record the source repository and commit.

## Prototype workflow

1. Prepare a task specification JSON with a feature request, acceptance checks, source URL, and baseline SHA.
2. Run `python -m taskforge package spec.json --repo PATH --out output`.
3. TaskForge checks the source URL against the allowlist, confirms the SHA exists, and refuses a dirty checkout.
4. It writes a Harbor-style task directory with an instruction, environment, verifier, solution patch, and provenance manifest.
5. A reviewer runs the supplied baseline and task tests in Harbor before publishing.

This prototype currently packages **one reviewer-authored task per invocation**. It does not yet satisfy the five-task generation requirement. It also does not clone repositories, run model-generated code, upload packages, or claim Harbor v0.25.x compatibility without validation against that installed version. The emitted package follows the documented layout, but its configuration and verifier still need a Harbor 0.25.x run before submission.

## Quick start

Create `spec.json`:

```json
{
  "name": "click-feature-example",
  "title": "Add a configurable command alias",
  "repository": "https://github.com/pallets/click",
  "commit": "REPLACE_WITH_VERIFIED_40_CHARACTER_COMMIT_SHA",
  "instruction": "Implement the feature described here. Preserve existing behavior and add focused tests.",
  "acceptance_checks": ["The new behavior is covered by a test."],
  "baseline_test_command": "python -m pytest -q tests",
  "test_command": "python -m pytest -q",
  "acceptance_tests_dir": "acceptance-tests",
  "solution_patch": "solution.patch"
}
```

The example is deliberately a placeholder, not a claim that this feature is absent from Click. Choose a genuine feature request and repository-appropriate commands after inspecting the selected commit. `solution.patch` must contain the reviewed reference implementation. `acceptance-tests/` must contain hidden test files (but not `test.sh`). The baseline command runs while the environment image is built; the acceptance command runs only inside Harbor's verifier container.

```powershell
python -m taskforge package spec.json --repo C:\path\to\clean\click --out output
```

The patch file must be a reviewed unified diff that applies to the specified commit. TaskForge will not invent or silently substitute one.

## Package layout

```text
output/click-feature-example/
  task.toml
  instruction.md
  taskforge-provenance.json
  environment/Dockerfile
  solution/solve.sh
  solution/solution.patch
  tests/test.sh
```

## Current limits and next steps

This is a packaging MVP, not a complete autonomous task-generation system. To reach the proposed end state, add an LLM-backed candidate generator, image task track, task leakage checks, Harbor 0.25.x integration tests, and an end-to-end evaluation report. Keep the model as a proposal writer; reviewers and executable tests remain the quality gate.

## References

- Hackathon participant guide and technical specifications: <https://docs.google.com/document/d/1dk_C057AJFQsL5UzmNZ1YoQB7AWSml7go0NUrX-UrCM/edit>
- Harbor task documentation: <https://github.com/harbor-framework/docs/blob/main/guides/creating-tasks.mdx>
- Harbor task configuration: <https://github.com/harbor-framework/harbor/blob/main/docs-mintlify/tasks/configuration.mdx>

