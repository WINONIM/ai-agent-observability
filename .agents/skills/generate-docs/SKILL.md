---
name: generate-docs
description: Generates 2–3 concise ADRs, a 4-question visual README.md, and appends a 1:1 ADR-to-Milestone roadmap into SPEC.md.
---

# Documentation, ADR & Milestone Generator

Read `SPEC.md` and inspect the repository structure before writing documentation. Keep all prose tight, concrete, and scannable.

## Step 1: Generate 2–3 One-Page ADRs (`docs/adr/`)
Create `docs/adr/0001-<slug>.md` through `docs/adr/0003-<slug>.md` based on the core architectural choices in `SPEC.md`. Keep each ADR to **1 page (~35–50 lines max)**:

* Keep each ADR to **1 page (~35–50 lines max)** using this exact template:

```markdown
# ADR-0001: <Short Decision Title>

- **Status:** Accepted
- **Date:** YYYY-MM-DD

## Context
What specific technical constraint or observability requirement forced this choice?

## Decision
What did we build or adopt, and how does it work at a high level?

## Alternatives Considered & Trade-offs
- **Option A — <Chosen Approach> (Chosen):** Key strengths and the specific trade-offs we accepted.
- **Option B — <Rejected Alternative> (Rejected):** Concrete reason it failed our latency, zero-intrusion, or reliability requirements.
```

## Step 2: Append 1:1 Milestones into `SPEC.md`
Append (or update) an `## Implementation Roadmap` section at the bottom of `SPEC.md` where **each ADR maps directly to one feature-branch milestone**, plus one final polish milestone for screenshots/install verification:

```markdown
## Implementation Roadmap (1 ADR = 1 Feature Branch & PR)

- [ ] **Milestone 1 (`feat/<adr-0001-slug>`):** Implement [ADR-0001](docs/adr/0001-<slug>.md) — <concrete deliverable & unit test scope>.
- [ ] **Milestone 2 (`feat/<adr-0002-slug>`):** Implement [ADR-0002](docs/adr/0002-<slug>.md) — <concrete deliverable & unit test scope>.
- [ ] **Milestone 3 (`feat/<adr-0003-slug>`):** Implement [ADR-0003](docs/adr/0003-<slug>.md) — <concrete deliverable & unit test scope>.
- [ ] **Milestone 4 (`docs/demo-and-quickstart`):** Verify end-to-end quick start ( e.g.,`docker compose up -d` + `./scripts/install.sh`) and capture `docs/assets/<app-name>.png`.
```

## Step 3: Generate the Crisp, Visual `README.md`
Preserve the `# <Project Name>` header and the 4-badge bar at the very top of `README.md`. Below the badges, structure the entire `README.md` to answer **only** the following four questions in order:

```markdown
## 1. What does this do?

<One crisp sentence explaining the value proposition—e.g., Captures nested tool calls, sub-agent turns, and LLM spans from local Antigravity and Gemini CLI sessions into a trace waterfall with zero code changes.>

![short description of the app](docs/assets/<app-name>.png)

## 2. How does it work?

```mermaid
flowchart LR
    
```

<Optional 2–3 bullet points clarifying how hook events and `transcript_full.jsonl` merge into parent-child OpenInference spans.>

## 3. How do I run it?

```bash

```

## 4. Why was it built this way?

* **[ADR-0001: <Title>](docs/adr/0001-<slug>.md)** — <One-sentence summary of the decision and trade-off.>
* **[ADR-0002: <Title>](docs/adr/0002-<slug>.md)** — <One-sentence summary of the decision and trade-off.>
* **[ADR-0003: <Title>](docs/adr/0003-<slug>.md)** — <One-sentence summary of the decision and trade-off.>
```

## Step 4: Asset Placeholder
Create `docs/assets/.gitkeep` so `docs/assets/<app-name>.png` has a committed directory ready for your screenshot.