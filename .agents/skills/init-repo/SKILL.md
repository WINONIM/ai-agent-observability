---
name: init-repo
description: Initializes a GitHub repository with lightweight CI, Secret Scanning, PR template, AGENTS.md milestone-driven guardrails, and README badges.
---

# Repository Initialization

When asked to initialize or configure a GitHub repository, read `SPEC.md` (if present) and inspect `git remote -v` to determine `<owner>` and `<repo>`.

## Strict Exclusions (Do NOT Create)
* Do NOT create `.github/dependabot.yml` (avoids PR noise).
* Do NOT create `.github/ISSUE_TEMPLATE/` or GitHub Issues (work is tracked via feature branches and PRs).
* Do NOT add Codecov or `SECURITY.md`.

## Step 1: Generate Persistent Agent Guardrails (`AGENTS.md`)
Create `AGENTS.md` in the repository root (and create `GEMINI.md` and `CLAUDE.md` containing `@AGENTS.md` so any CLI agent loads it automatically):

```markdown
# Agent Operating Rules & Hard Guardrails

Read `SPEC.md` at the start of every session. `SPEC.md` is the single source of truth for architecture, constraints, and the active milestone roadmap.

## 0. Mandatory Branch-First Rule (Applies to ALL Tasks)
- **Never Edit Files on `main`:** Before creating, editing, or running any file-generating skill (whether code, tests, configs, or docs), check `git branch --show-current`. If you are on `main`, immediately run `git checkout -b <type>/<slug>` (`feat/`, `fix/`, `docs/`, or `chore/`) *before* touching any files, and open a PR with `gh pr create` when finished.

## 1. Milestone-Driven Execution Loop (1 ADR = 1 Milestone = 1 PR)
When asked to "implement the next milestone" or "continue building":
1. **Sync `main`:** Ensure you are starting from an up-to-date `main` branch (`git checkout main && git pull` if remote exists).
2. **Pick One Milestone:** Find the **first unchecked (`- [ ]`) milestone** in `SPEC.md` → **Implementation Roadmap**. Work on **only one milestone per branch/PR**.
3. **Create Feature Branch:** Immediately run `git checkout -b <branch-name>` using the exact branch name listed in that milestone (e.g., `feat/hook-collector`). Never commit feature code directly to `main`.
4. **TDD Implementation:** Write failing unit/integration tests in `tests/` *first*, verify they fail, write minimal implementation code in `src/` (or `scripts/`), and verify all tests and linters pass.
5. **Check Off & Open PR:** Mark the milestone `- [x]` in `SPEC.md`, commit the changes, push the branch (`git push -u origin <branch-name>`), and open a PR using `gh pr create --fill` (referencing the corresponding ADR in `docs/adr/`).
6. **Stop for Human Review:** Stop after creating the PR and wait for the user to review and merge on GitHub before starting the next milestone.

## 2. Directory & File Boundaries
- **No Code in Hidden Agent Folders:** Never place application source code, scripts, or tests inside `.gemini/`, `.claude/`, `.cursor/`, or `.github/`. Keep application code in `src/`, helper scripts in `scripts/`, and tests in `tests/`.

## 3. Security & Configuration Hygiene
- **Zero Hardcoded Secrets or Local Paths:** Never hardcode API keys, tokens, credentials, or local machine paths (`/Users/...`, `C:\...`). Read all runtime configuration from environment variables and document every new variable in `.env.example`.

## 4. Test-Driven Development (TDD)
- **Red-Green-Refactor:** Write failing unit/integration tests in `tests/` *before* implementing any new module or feature. Verify tests fail first, write the minimal code to pass, and ensure linters pass before finishing.
```

## Step 2: Lightweight CI Workflow (`.github/workflows/ci.yml`)
Create a single, fast (~15–25 line) workflow triggered on `push` to `main` and `pull_request` targeting `main`:
* **Python:** Setup Python + `uv` (or `pip` cache), run `ruff check .`, `ruff format --check .`, and `pytest`.
* **Node/TS:** Setup Node with lockfile cache, run linter, typecheck (`tsc --noEmit`), and test runner.
* Keep it fast and free of external third-party SaaS tokens.

## Step 3: Clean Pull Request Template (`.github/pull_request_template.md`)
Create a concise PR template so every feature branch tells a clear engineering story:
```markdown
## What & Why
<!-- Summarize the change and link to the corresponding ADR in docs/adr/ -->

## Verification
- [ ] Failing tests written first and full test suite passes
- [ ] Linter and formatter pass locally
- [ ] Milestone checked off in `SPEC.md`
- [ ] No secrets, API keys, or local paths hardcoded (`.env.example` updated if needed)
```

## Step 4: Repository Hygiene (`.gitignore` & `.env.example`)
* Ensure `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, and local scratch artifacts are listed in `.gitignore`.
* Create `.env.example` listing required environment variables with dummy placeholder values.

## Step 5: Wire Badges into `README.md`
Ensure the top of `README.md` begins with `# <Project Title>` immediately followed by this exact badge block:
```markdown
# <Project Name>

[![CI](https://github.com<owner>/<repo>/actions/workflows/ci.yml/badge.svg)](https://github.com<owner>/<repo>/actions/workflows/ci.yml)
[![Open PRs](https://shields.io<owner>/<repo>?style=flat&logo=github)](https://github.com<owner>/<repo>/pulls)
[![Merged PRs](https://shields.io<owner>/<repo>?style=flat&logo=github&color=success)](https://github.com<owner>/<repo>/pulls?q=is%3Apr+is%3Amerged)
[![License](https://shields.io<owner>/<repo>)](LICENSE)
```

## Step 6: Initial Commit & Branch Protection (`gh` CLI)
Remind the user to commit this initial scaffolding to `main` **first**, and then run these exact commands to enable Secret Scanning, Push Protection, and require the `ci` check on `main`:
```bash
# 1. Enable Secret Scanning & Push Protection
gh api -X PATCH repos/<owner>/<repo> \
  -f security_and_analysis[secret_scanning][status]=enabled \
  -f security_and_analysis[secret_scanning_push_protection][status]=enabled

# 2. Lock main so all future work goes through feature branches + green CI PRs
gh api -X PUT repos/<owner>/<repo>/branches/main/protection --input - << 'EOF'
{
  "required_status_checks": { "strict": true, "contexts": ["ci"] },
  "enforce_admins": false,
  "required_pull_request_reviews": null,
  "restrictions": null
}
EOF
```