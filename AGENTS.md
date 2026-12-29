# Agent Operating Rules & Hard Guardrails

Read `SPEC.md` at the start of every session. `SPEC.md` is the single source of truth for architecture, constraints, and the active milestone roadmap.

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
