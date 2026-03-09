# Lighthouse Claude Code Package — Design Document

> **Branch:** vision2
> **Status:** Design Phase
> **Date:** 2026-03-09

---

## Table of Contents

1. [Vision & Philosophy](#1-vision--philosophy)
2. [The Unified Package](#2-the-unified-package)
3. [Dual Context Architecture](#3-dual-context-architecture)
4. [Component Architecture](#4-component-architecture)
5. [The Self-Healing Loop](#5-the-self-healing-loop)
6. [SDLC Lifecycle Flows](#6-sdlc-lifecycle-flows)
7. [Tech Stack Awareness](#7-tech-stack-awareness)
8. [Package Structure](#8-package-structure)
9. [Design Decisions & Rationale](#9-design-decisions--rationale)

---

## 1. Vision & Philosophy

### The Problem with Traditional SDLC Tooling

Traditional CI/CD is **reactive**. Code is written → committed → pushed → pipeline runs → PR reviewer sees failures → developer context-switches back → fixes → another commit. By the time a vulnerability, coverage gap, duplication block, or EOL dependency is flagged:

- The developer has mentally moved on
- The PR reviewer is blocked waiting
- The fix costs far more than it would have moments earlier

### The Lighthouse Answer: Shift Left to the Commit Moment

Lighthouse inverts this entirely. It brings the full intelligence of Claude Code CLI — agents, subagents, skills, hooks, MCP servers — directly into the moment a developer (or an autonomous agent) types `git commit`. **Problems are not just caught before the commit completes. They are proactively fixed and the commit retried automatically.**

This is not a linter. It is a self-healing SDLC system.

### Design Principles

| Principle | What It Means |
|---|---|
| **Shift Left** | Catch every quality issue at commit time, not in CI, not in review |
| **Detect → Block → Fix → Retry** | Hooks detect. Skills orchestrate. Subagents fix. Loop until clean or escalate. |
| **One Package, Two Contexts** | Same agents, hooks, skills, scripts, MCPs run on developer machines and in autonomous sandboxes |
| **Right Tool, Right Job** | Scripts run tools. Hooks block. Skills orchestrate. Subagents specialise. MCPs bridge external systems. |
| **Tech-Agnostic by Design** | One script layer abstracts Java / Python / Node / Go / Rust differences from everything above it |
| **No Silent Failures** | Every quality gate either passes cleanly or escalates explicitly — nothing is swallowed |

---

## 2. The Unified Package

The Lighthouse Claude Code Package is a self-contained directory installed into any repository. It contains everything needed to enforce SDLC quality and run autonomous development tasks:

```
.lighthouse/
├── agents/       ← Specialised subagent definitions
├── skills/       ← Reusable workflow playbooks
├── hooks/        ← Pre/post action enforcement scripts
├── scripts/      ← Tech-stack-aware command runners
├── mcp-servers/  ← External system integrations
├── settings.json
└── CLAUDE.md
```

The same package runs in two deployment contexts without modification:

- **Developer's local machine** — Claude assists an active developer. Hooks fire on every `git commit` and `git push`. Claude fixes what blocks, retries until clean.
- **Lighthouse Sandbox (ECS Fargate)** — Claude works fully autonomously. Triggered by a Jira or Bitbucket webhook event, it clones the repo, implements the task, passes all quality gates, and opens a PR — with no developer present.

The package is versioned as a single artifact. Update it once, and both contexts are updated.

---

## 3. Dual Context Architecture

```mermaid
graph TB
    subgraph LOCAL["🖥️  Developer's Local Machine"]
        direction TB
        DEV[Developer writes code]
        DEV_TRIGGER["Explicit: /pickup-jira · /breakdown-requirements\nImplicit: git commit · git push"]
        DEV --> CC_LOCAL[Claude Code CLI]
        DEV_TRIGGER --> CC_LOCAL
    end

    subgraph SANDBOX["☁️  Lighthouse Sandbox  —  ECS Fargate"]
        direction TB
        WEBHOOK[Jira / Bitbucket Webhook]
        WEBHOOK --> WATCHER[Watcher Service\nvalidate · normalise · queue]
        WATCHER --> SQS[SQS FIFO Queue\nMessageGroupId = owner/repo]
        SQS --> MANAGER[Sandbox Manager\ntech detect · config resolve · ECS launch]
        MANAGER --> CC_SANDBOX[Claude Code CLI\nAutonomous Mode]
    end

    subgraph PACKAGE["📦  Lighthouse Claude Code Package  —  identical in both contexts"]
        direction LR
        SCR[Scripts\ndetect-tech + runners]
        HOK[Hooks\nquality gates]
        SKL[Skills\nworkflow playbooks]
        AGT[Subagents\nspecialised workers]
        MCP[MCPs\nexternal bridges]
    end

    CC_LOCAL --> PACKAGE
    CC_SANDBOX --> PACKAGE

    style LOCAL fill:#e8f4fd,stroke:#2196F3,stroke-width:2px
    style SANDBOX fill:#f3e8fd,stroke:#9C27B0,stroke-width:2px
    style PACKAGE fill:#e8fde8,stroke:#4CAF50,stroke-width:2px
```

### What Changes Between Contexts

| Aspect | Local Dev Machine | Sandbox (ECS) |
|---|---|---|
| **Trigger** | Developer action or explicit skill invocation | Webhook event payload in `LIGHTHOUSE_EVENT_PAYLOAD` |
| **`TECH_STACK` env var** | Not set → `detect-tech.sh` scans files | Set by Manager → `detect-tech.sh` reads directly, no scan |
| **`CORRELATION_ID`** | Not set | Set → state/artifact MCP tools active |
| **`state-server` MCP** | Gracefully skipped (no `CORRELATION_ID`) | Active — writes lifecycle to DynamoDB |
| **`artifact-server` MCP** | Gracefully skipped (no `S3_BUCKET`) | Active — uploads logs/reports to S3 |
| **`verify-result-reported.sh`** | Skipped (checks `CORRELATION_ID`) | Active — Layer 2 safety net |
| **`/breakdown-requirements`** | Active — interactive with developer | Not applicable |
| **`/pickup-jira`** | Active — developer-driven ticket selection | Not applicable — ticket comes from event |
| **`/implement-from-jira`** | On demand | Primary autonomous workflow |
| **Quality baseline storage** | `.lighthouse/baseline.json` in repo (file tools) | S3 via `state-server` MCP |

---

## 4. Component Architecture

```mermaid
graph TD
    subgraph SCRIPTS["⚙️  Scripts Layer — The Foundation"]
        DT["detect-tech.sh\nSingle source of truth for tech stack"]
        RC[run-compile.sh]
        RQ[run-quality.sh]
        RD[run-duplication.sh]
        RV[run-coverage.sh]
        RVS[run-vuln-scan.sh]
        RE[check-eol.sh]
        DT --> RC & RQ & RD & RV & RVS & RE
    end

    subgraph HOOKS["🚧  Hooks Layer — The Gates"]
        H1[compile-check.sh\nPre-Commit]
        H2[code-quality.sh\nPre-Commit]
        H3[duplication-check.sh\nPre-Commit]
        H4[coverage-check.sh\nPre-Commit]
        H5[vulnerability-scan.sh\nPre-Push]
        H6[eol-check.sh\nPre-Push]
        RC --> H1
        RQ --> H2
        RD --> H3
        RV --> H4
        RVS --> H5
        RE --> H6
    end

    subgraph SKILLS["📖  Skills Layer — The Orchestrators"]
        SK_FB["/fix-build\nauto-invoked"]
        SK_FQ["/fix-quality\nauto-invoked"]
        SK_FC["/fix-coverage\nauto-invoked"]
        SK_FV["/fix-vulnerabilities\nauto-invoked"]
        SK_IMPL["/implement-from-jira"]
        SK_PICK["/pickup-jira\nlocal only"]
        SK_REQ["/breakdown-requirements\nlocal only"]
    end

    subgraph AGENTS["🤖  Subagents Layer — The Workers"]
        A1["code-analyzer\nHaiku · read-only"]
        A2["requirement-coder\nOpus"]
        A3["test-writer\nSonnet"]
        A4["code-fixer\nSonnet"]
        A5["quality-fixer\nSonnet"]
        A6["security-fixer\nSonnet"]
    end

    subgraph MCPS["🔌  MCP Layer — External Bridges Only"]
        M1[jira-server]
        M2[state-server]
        M3[pr-server]
        M4[artifact-server]
        M5[notify-server]
    end

    H1 -->|"exit 2 → Claude reads structured JSON"| SK_FB
    H2 -->|"exit 2 → Claude reads structured JSON"| SK_FQ
    H3 -->|"exit 2 → Claude reads structured JSON"| SK_FQ
    H4 -->|"exit 2 → Claude reads structured JSON"| SK_FC
    H5 -->|"exit 2 → Claude reads structured JSON"| SK_FV
    H6 -->|"exit 2 → Claude reads structured JSON"| SK_FV

    SK_FB --> A4
    SK_FQ --> A5
    SK_FC --> A3
    SK_FV --> A6

    SK_IMPL --> A1 & A2 & A3
    SK_IMPL --> M1 & M2 & M3 & M4 & M5
    SK_REQ --> M1
    SK_PICK --> M1
```

---

### 4.1 Scripts — The Foundation

Scripts are the **single source of truth** for "how do you compile Java vs Python vs Go?" They are called by hooks and referenced by skills. No hook or skill ever hard-codes a tool command directly.

**`detect-tech.sh`** is the master. It either reads `TECH_STACK` from the environment (sandbox — already known from Manager) or detects it by scanning marker files (local — `pom.xml`, `package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`). It then exports the full command set:

```
TECH_STACK      → "java-maven" | "java-gradle" | "python" | "node" | "go" | "rust"
BUILD_CMD       → compile command
LINT_CMD        → linter command
TEST_CMD        → test runner
COVERAGE_CMD    → test + coverage output
DUPLICATION_CMD → duplication detection tool
VULN_CMD        → dependency vulnerability scanner
```

Every other script is trivially simple — source `detect-tech.sh`, run the right variable, report findings:

```bash
source /opt/lighthouse/scripts/detect-tech.sh
[ "$TECH_STACK" = "unknown" ] && exit 0   # gracefully skip if undetectable
output=$($BUILD_CMD 2>&1) || { emit_failure_json "compile" "$output"; exit 2; }
```

**Adding a new tech stack = one new `case` block in `detect-tech.sh`.** All 6 hooks and all runner scripts automatically gain support for it with zero further changes.

| Script | What It Runs | Called By |
|---|---|---|
| `detect-tech.sh` | File detection or env var read | All other scripts |
| `run-compile.sh` | `$BUILD_CMD` | `compile-check.sh` |
| `run-quality.sh` | `$LINT_CMD` + complexity analyser | `code-quality.sh` |
| `run-duplication.sh` | `$DUPLICATION_CMD` | `duplication-check.sh` |
| `run-coverage.sh` | `$TEST_CMD` + `$COVERAGE_CMD` (changed files only) | `coverage-check.sh` |
| `run-vuln-scan.sh` | `$VULN_CMD` | `vulnerability-scan.sh` |
| `check-eol.sh` | Dep file parsing + `endoflife.date` API via curl | `eol-check.sh` |

---

### 4.2 Hooks — The Gates

Hooks have **one job: detect a problem and block the action**. They do not fix. They do not retry. They output a structured JSON report to stderr and exit 2. Claude Code receives this output and decides what to do next.

The structured output is critical — it tells Claude exactly what failed, where, and why, so it can dispatch the right subagent with full context immediately.

**Every hook outputs this shape:**
```json
{
  "gate": "compile",
  "status": "failed",
  "tech": "java-maven",
  "summary": "3 compilation errors in 2 files",
  "findings": [
    { "file": "src/main/java/OrderService.java", "line": 42, "message": "cannot find symbol: PaymentGateway" },
    { "file": "src/main/java/OrderService.java", "line": 67, "message": "incompatible types: String vs Integer" },
    { "file": "src/test/java/OrderServiceTest.java", "line": 18, "message": "cannot find symbol: OrderService.processPayment" }
  ]
}
```

#### Pre-Commit Hooks — Fast Gates (developer is waiting)

| Hook | Script Called | Blocks When |
|---|---|---|
| `compile-check.sh` | `run-compile.sh` | Any compilation or syntax error |
| `code-quality.sh` | `run-quality.sh` | Lint violations or cyclomatic complexity above threshold |
| `duplication-check.sh` | `run-duplication.sh` | Duplicate code blocks exceeding threshold (default 5%) |
| `coverage-check.sh` | `run-coverage.sh` (changed files only) | Coverage drops below baseline for modified code |

#### Pre-Push Hooks — Thorough Gates (push is less frequent)

| Hook | Script Called | Blocks When |
|---|---|---|
| `vulnerability-scan.sh` | `run-vuln-scan.sh` | Critical or High CVE found in any dependency |
| `eol-check.sh` | `check-eol.sh` | Any dependency has reached End-of-Life |

#### Always-Active Hooks

| Hook | Trigger | Does |
|---|---|---|
| `protect-files.sh` | `PreToolUse: Edit\|Write` | Blocks edits to `.env`, lock files, CI configs |
| `audit-log.sh` | `PostToolUse: *` (async) | Appends structured JSON entry to audit trail |
| `verify-result-reported.sh` | `Stop` | Sandbox only: blocks session exit if no final status was reported |

---

### 4.3 Skills — The Playbooks

Skills are markdown files that teach Claude a systematic, repeatable workflow. When a hook blocks, Claude reads the structured failure JSON and **automatically invokes the matching skill** — because each skill's description explicitly states the conditions under which it should be used.

Skills orchestrate, they do not implement. They read reports, delegate to subagents, verify results, and manage the retry loop.

#### Workflow Skills (user-facing)

| Skill | Context | What It Does |
|---|---|---|
| `/breakdown-requirements` | Local only | Interactively clarifies requirements with developer → creates structured Epic + ordered Stories in Jira with acceptance criteria |
| `/pickup-jira` | Local primary | Queries open unassigned tickets → analyses dependencies and priority → selects best next ticket → triggers `/implement-from-jira` |
| `/implement-from-jira` | Both | Full implementation: analyze → code → test → commit loop → push loop → PR → Jira update → Slack |

#### Auto-Invoked Fix Skills (triggered by hook failure output)

| Skill | Triggered By | Delegates To | Max Retries |
|---|---|---|---|
| `/fix-build` | `compile-check.sh` failure | `code-fixer` subagent | 3 |
| `/fix-quality` | `code-quality.sh` or `duplication-check.sh` failure | `quality-fixer` subagent | 3 |
| `/fix-coverage` | `coverage-check.sh` failure | `test-writer` subagent | 3 |
| `/fix-vulnerabilities` | `vulnerability-scan.sh` or `eol-check.sh` failure | `security-fixer` subagent | 3 |

**Every fix skill follows the same internal structure:**
1. Parse the structured hook failure JSON
2. Understand scope: how many issues, what type, which files
3. Dispatch the right subagent with the full failure report as context
4. Verify the fix by re-running the script directly (not the git command)
5. Retry the original git command
6. If gate still fails and attempts ≤ 3 → go to step 1
7. If attempts > 3 → **escalate**: local mode surfaces specific failures to developer; sandbox mode calls `report_failure` and sends Slack alert

---

### 4.4 Subagents — The Workers

Subagents are isolated Claude instances with a single, focused specialisation. The main Claude dispatches them with a precise task; they execute in their own context window and return a result. They cannot communicate with each other — only the main Claude coordinates.

| Subagent | Model | Tool Access | Specialisation |
|---|---|---|---|
| `code-analyzer` | Haiku | Read, Glob, Grep, Bash (read-only) | Codebase structure, patterns, conventions, build system. **Always runs first.** |
| `requirement-coder` | Opus | All | Implement features from Jira acceptance criteria, following existing patterns |
| `test-writer` | Sonnet | All | Write tests mirroring existing test style; hit specific coverage targets |
| `code-fixer` | Sonnet | All | Fix compilation errors and runtime bugs; root cause analysis |
| `quality-fixer` | Sonnet | All | Fix lint violations, reduce cyclomatic complexity, eliminate code duplication |
| `security-fixer` | Sonnet | All | Upgrade vulnerable dependencies, replace EOL libraries, check changelogs for breaking changes |

**Why subagents and not the main Claude directly?**

- **Context isolation** — A 300-file analysis doesn't pollute the main conversation context
- **Specialisation** — Precisely tuned system prompts for each job produce better results than a generalist prompt
- **Model optimisation** — Haiku for cheap fast analysis, Sonnet for focused fixes, Opus for deep feature implementation
- **Parallelism** — Main Claude can dispatch `code-analyzer` and `test-writer` simultaneously for independent tasks

---

### 4.5 MCPs — The Bridges

MCPs exist for exactly one purpose: **when Claude needs to interact with an external system that cannot be reached natively via the Bash tool in a maintainable way.**

The test before adding any MCP tool: *Can Claude do this by shelling out to a CLI or reading/writing a file?* If yes — skill or script. If no — MCP.

Quality checks are **not** in MCPs. Running `pylint`, `npm audit`, or `jacoco` is a local process invoked via Bash. No MCP, no network, no latency.

| MCP | External System | Tools |
|---|---|---|
| `jira-server` | Jira REST API v3 | `get_ticket`, `update_ticket`, `add_comment`, `get_linked_tickets`, **`create_epic`** ★, **`create_story`** ★, **`get_next_ticket`** ★ |
| `state-server` | DynamoDB + S3 | `report_progress`, `report_success`, `report_failure`, `save_learnings` |
| `pr-server` | GitHub / Bitbucket API | `create_pr`, `get_pr_diff`, `add_pr_comment`, `approve_pr` |
| `artifact-server` | S3 | `upload_log`, `upload_report` |
| `notify-server` | Slack (Block Kit) | `send_slack` |

★ New tools added in this design — extend `jira-server` only, no new MCP servers needed.

---

## 5. The Self-Healing Loop

This is the central architectural pattern of the Lighthouse package. A hook does not just report a problem — it triggers a chain of intelligence that fixes the problem and retries, making the commit eventually succeed without developer intervention.

### Pre-Commit Self-Healing

```mermaid
flowchart TD
    START(["Claude attempts: git commit"])

    START --> GATE1

    subgraph G1["Gate 1 — Compilation"]
        GATE1["compile-check.sh\nruns run-compile.sh"]
        GATE1 -->|"✅ exit 0"| G2
        GATE1 -->|"❌ exit 2\nstructured JSON"| FB["/fix-build skill"]
        FB --> CF["code-fixer subagent\nfixes compilation errors\nverifies fix compiles"]
        CF --> R1{"attempts ≤ 3?"}
        R1 -->|yes| GATE1
        R1 -->|no| ESC1(["🚨 Escalate"])
    end

    subgraph G2["Gate 2 — Code Quality"]
        GATE2["code-quality.sh\nruns run-quality.sh"]
        GATE2 -->|"✅ exit 0"| G3
        GATE2 -->|"❌ exit 2"| FQ["/fix-quality skill"]
        FQ --> QF["quality-fixer subagent\nfixes lint violations\nreduces complexity"]
        QF --> R2{"attempts ≤ 3?"}
        R2 -->|yes| GATE2
        R2 -->|no| ESC2(["🚨 Escalate"])
    end

    subgraph G3["Gate 3 — Duplication"]
        GATE3["duplication-check.sh\nruns run-duplication.sh"]
        GATE3 -->|"✅ exit 0"| G4
        GATE3 -->|"❌ exit 2"| FQ2["/fix-quality skill"]
        FQ2 --> QF2["quality-fixer subagent\nextracts shared functions\nremoves duplicate blocks"]
        QF2 --> R3{"attempts ≤ 3?"}
        R3 -->|yes| GATE3
        R3 -->|no| ESC3(["🚨 Escalate"])
    end

    subgraph G4["Gate 4 — Test Coverage"]
        GATE4["coverage-check.sh\nruns run-coverage.sh\nchanged files only"]
        GATE4 -->|"✅ exit 0"| COMMIT
        GATE4 -->|"❌ exit 2\ncoverage delta report"| FC["/fix-coverage skill"]
        FC --> TW["test-writer subagent\nidentifies uncovered paths\nwrites targeted tests"]
        TW --> R4{"attempts ≤ 3?"}
        R4 -->|yes| GATE4
        R4 -->|no| ESC4(["🚨 Escalate"])
    end

    COMMIT(["✅ Commit Created"])

    ESC1 & ESC2 & ESC3 & ESC4 --> ACTION["Local: surface specific failures to developer\nSandbox: report_failure + Slack alert"]
```

### Pre-Push Self-Healing

```mermaid
flowchart TD
    PUSH(["Commit created\nClaude attempts: git push"])

    PUSH --> GATE5

    subgraph G5["Gate 5 — Vulnerability Scan"]
        GATE5["vulnerability-scan.sh\nruns run-vuln-scan.sh"]
        GATE5 -->|"✅ exit 0"| G6
        GATE5 -->|"❌ exit 2\nCVE findings with severity"| FV["/fix-vulnerabilities skill"]
        FV --> SF["security-fixer subagent\nupgrades vulnerable deps\nchecks changelogs\nverifies compile + tests still pass"]
        SF --> R5{"attempts ≤ 3?"}
        R5 -->|yes| GATE5
        R5 -->|no| ESC5(["🚨 Escalate"])
    end

    subgraph G6["Gate 6 — EOL Check"]
        GATE6["eol-check.sh\nruns check-eol.sh\nhits endoflife.date API"]
        GATE6 -->|"✅ exit 0"| PUSHED
        GATE6 -->|"❌ exit 2\nEOL library list + dates"| FV2["/fix-vulnerabilities skill"]
        FV2 --> SF2["security-fixer subagent\nfinds maintained replacement\nupdates imports and usages\nverifies nothing breaks"]
        SF2 --> R6{"attempts ≤ 3?"}
        R6 -->|yes| GATE6
        R6 -->|no| ESC6(["🚨 Escalate"])
    end

    PUSHED(["✅ Push successful → PR created"])

    ESC5 & ESC6 --> ACTION["Local: surface to developer\nSandbox: report_failure + Slack"]
```

---

## 6. SDLC Lifecycle Flows

### 6.1 Requirements → Epics → Jiras (Local, Interactive)

```mermaid
flowchart TD
    DEV(["Developer"]) -->|"natural language requirements"| SKILL["/breakdown-requirements skill"]

    SKILL --> Q["Claude asks clarifying questions\nWhat is the scope?\nWhat are the constraints?\nWhat are the acceptance criteria?\nWhat is the priority?"]

    Q <-->|"back and forth"| DEV

    Q -->|"requirements fully understood"| STRUCTURE["Claude structures the work\nEpic title and description\nStory breakdown\nDependency ordering\nStory point estimation"]

    STRUCTURE --> EPIC["create_epic via jira-server MCP\ntitle · description · acceptance criteria"]

    EPIC --> STORIES["create_story x N via jira-server MCP\nper story: title · ACs · story points · labels · epic link"]

    STORIES --> ORDER["Claude orders stories\nby logical dependency and business priority"]

    ORDER --> DONE(["Jira Epic + Stories created\nPrioritised and ready for pickup"])
```

### 6.2 Jira Pickup & Implementation (Local)

```mermaid
flowchart TD
    TRIGGER(["Developer invokes /pickup-jira\nor Claude does it automatically"]) --> QUERY

    QUERY["get_next_ticket via jira-server MCP\nopen · unassigned · no blocking dependencies"]

    QUERY --> SELECT["Claude selects the optimal next ticket\nHighest priority with no open blockers\nNot too large for one session"]

    SELECT --> IMPL["/implement-from-jira skill"]

    IMPL --> CA["code-analyzer subagent — Haiku\nUnderstand codebase structure\nFind relevant existing patterns\nLocate build and test commands"]

    CA --> TICKET["get_ticket via jira-server MCP\nFull requirements · acceptance criteria · linked tickets"]

    TICKET --> CODE["requirement-coder subagent — Opus\nImplement feature following existing patterns\nCreate branch: lighthouse/jira/PROJ-NNN"]

    CODE --> TESTS["test-writer subagent — Sonnet\nWrite unit and integration tests\nFollow existing test structure"]

    TESTS --> COMMIT_LOOP["Pre-Commit Self-Healing Loop\ncompile → quality → duplication → coverage\neach gate: detect · fix · retry"]

    COMMIT_LOOP -->|"all gates pass"| PUSH_LOOP["Pre-Push Self-Healing Loop\nvulnerability scan · EOL check\neach gate: detect · fix · retry"]

    PUSH_LOOP -->|"all gates pass"| PR["create_pr via pr-server MCP\ntitle · description · diff summary"]

    PR --> JIRA_UP["update_ticket + add_comment\nvia jira-server MCP\nlink to PR · update status to In Review"]

    JIRA_UP --> SLACK["send_slack via notify-server MCP\nPR ready for review notification"]

    SLACK --> DONE(["Task complete\nPR open · Jira updated · Team notified"])
```

### 6.3 Autonomous Sandbox Flow (No Developer Present)

```mermaid
flowchart TD
    WH(["Jira ticket created\nor Bitbucket PR opened"]) --> WATCHER

    WATCHER["Watcher Service\nHMAC validate · deduplicate\nnormalise to LighthouseEvent · queue"]

    WATCHER --> SQS["SQS FIFO Queue\nMessageGroupId = owner/repo\nsequential per repo · parallel across repos"]

    SQS --> MANAGER["Sandbox Manager\ntech stack detect → image select\nmodel/budget/turns resolve → ECS RunTask"]

    MANAGER --> BOOT["Sandbox boots\nclone repo · pull S3 learnings\ncopy .lighthouse package · build prompt"]

    BOOT --> CLAUDE["Claude Code CLI — Autonomous\nclaude -p prompt --model X --max-turns Y --max-budget-usd Z"]

    CLAUDE --> PROGRESS["report_progress via state-server MCP\nstatus: in_progress"]

    PROGRESS --> IMPL["/implement-from-jira skill\nticket key from event payload"]

    IMPL --> CA["code-analyzer subagent\nunderstand this repo specifically"]

    CA --> CODE["requirement-coder subagent\nimplement · branch · stage"]

    CODE --> TESTS["test-writer subagent\nwrite tests · verify coverage"]

    TESTS --> COMMIT_LOOP["Pre-Commit Self-Healing Loop\nall 4 gates · max 3 retries each"]

    COMMIT_LOOP --> PUSH_LOOP["Pre-Push Self-Healing Loop\nboth gates · max 3 retries each"]

    PUSH_LOOP --> PR["create_pr via pr-server MCP"]

    PR --> JIRA_UP["update_ticket via jira-server MCP"]

    JIRA_UP --> NOTIFY["send_slack via notify-server MCP"]

    NOTIFY --> SUCCESS["report_success via state-server MCP\nDynamoDB: status = completed"]

    SUCCESS --> LEARNINGS["save_learnings via state-server MCP\nrepo-specific knowledge → S3\nloaded next session for this repo"]

    LEARNINGS --> DONE(["Task complete\nPR open · Jira updated · Team notified\nSystem learned from this repo"])
```

### 6.4 Full End-to-End SDLC

```mermaid
flowchart LR
    subgraph PLAN["📋  Planning Phase"]
        REQ["Requirements\nfrom developer"] --> BR["/breakdown-requirements\nlocal · interactive"]
        BR --> JIRA_C["Jira\nEpic + Stories"]
    end

    subgraph BUILD["🔨  Build Phase"]
        JIRA_C --> PICKUP["/pickup-jira\nor webhook trigger"]
        PICKUP --> IMPL2["/implement-from-jira"]
        IMPL2 --> AGENT_CHAIN["code-analyzer\n↓\nrequirement-coder\n↓\ntest-writer"]
    end

    subgraph GATES["🛡️  Quality Gates"]
        PRE_COMMIT["Pre-Commit\ncompile\ncode quality\nduplication\ntest coverage"]
        PRE_PUSH["Pre-Push\nvulnerability scan\nEOL check"]
        HEAL["Self-Healing\ncode-fixer\nquality-fixer\ntest-writer\nsecurity-fixer"]
        PRE_COMMIT <-->|"block → fix → retry"| HEAL
        PRE_PUSH <-->|"block → fix → retry"| HEAL
    end

    subgraph DELIVER["🚀  Delivery Phase"]
        PR2["Pull Request\ncreated"]
        JIRA_U["Jira\nupdated"]
        NOTIFY2["Slack\nnotified"]
        LEARN["Learnings\nsaved to S3"]
    end

    AGENT_CHAIN --> PRE_COMMIT
    PRE_COMMIT --> PRE_PUSH
    PRE_PUSH --> PR2
    PR2 --> JIRA_U & NOTIFY2 & LEARN
```

---

## 7. Tech Stack Awareness

All tech-stack logic lives in exactly one file: **`detect-tech.sh`**. Every hook, every runner script, every skill that needs to run a command consumes this single source of truth.

```mermaid
flowchart TD
    DT["detect-tech.sh"]

    CHECK{"TECH_STACK\nenv var set?"}
    DT --> CHECK

    CHECK -->|"yes — sandbox\nManager already detected it"| ENV["Read TECH_STACK directly\nno file scan needed"]
    CHECK -->|"no — local dev machine"| SCAN["Scan marker files\npom.xml · build.gradle\npyproject.toml · requirements.txt\npackage.json · go.mod · Cargo.toml"]

    ENV --> EXPORT
    SCAN --> EXPORT

    EXPORT["Export full command set\nBUILD_CMD · LINT_CMD · TEST_CMD\nCOVERAGE_CMD · DUPLICATION_CMD · VULN_CMD"]

    EXPORT --> JM["java-maven\nmvn compile\nmvn checkstyle:check\nmvn jacoco:report\nmvn pmd:cpd\nmvn dependency-check:check"]

    EXPORT --> JG["java-gradle\ngradlew compileJava\ngradlew checkstyleMain\ngradlew jacocoTestReport\ngradlew cpdCheck\ngradlew dependencyCheckAnalyze"]

    EXPORT --> PY["python\npy_compile\nruff check\npytest --cov --cov-report=json\npylint R0801\npip-audit"]

    EXPORT --> ND["node\nnpm run build\nnpm run lint\njest --coverage\njscpd src\nnpm audit --audit-level=high"]

    EXPORT --> GO["go\ngo build ./...\ngolangci-lint run\ngo test -coverprofile\ndupl -t 50\ngovulncheck ./..."]

    EXPORT --> RS["rust\ncargo build\ncargo clippy -- -D warnings\ncargo tarpaulin --out Json\ncargo audit"]
```

### The Payoff

| Change | Files Touched |
|---|---|
| Add support for a new tech stack (e.g., .NET) | **1** — `detect-tech.sh` |
| Change the Python linter from ruff to flake8 | **1** — `detect-tech.sh` |
| Add a new quality gate (e.g., licence check) | **2** — new hook + new runner script |
| Support a new EOL data source | **1** — `check-eol.sh` |

---

## 8. Package Structure

```
.lighthouse/
│
├── agents/                           # Subagent definitions (markdown + YAML frontmatter)
│   ├── code-analyzer.md              # Haiku · read-only · always first              [existing]
│   ├── requirement-coder.md          # Opus · implement features                     [existing]
│   ├── test-writer.md                # Sonnet · write tests to coverage targets       [existing]
│   ├── code-fixer.md                 # Sonnet · fix bugs and compilation errors       [existing]
│   ├── quality-fixer.md              # Sonnet · fix quality violations + duplication  [NEW]
│   └── security-fixer.md             # Sonnet · fix CVEs and EOL dependencies        [NEW]
│
├── skills/                           # Workflow playbooks (markdown)
│   ├── breakdown-requirements.md     # Local: requirements → Jira epics + stories    [NEW]
│   ├── pickup-jira.md                # Local: select and begin next ticket            [NEW]
│   ├── implement-from-jira.md        # Both: full implementation workflow             [NEW]
│   ├── fix-build.md                  # Auto: orchestrate fix for compile failures     [NEW]
│   ├── fix-quality.md                # Auto: orchestrate fix for quality + dup issues [NEW]
│   ├── fix-coverage.md               # Auto: orchestrate fix for coverage drops       [NEW]
│   └── fix-vulnerabilities.md        # Auto: orchestrate fix for CVEs and EOL        [NEW]
│
├── hooks/                            # Gate enforcement scripts
│   ├── compile-check.sh              # Pre-commit: compilation gate                  [NEW]
│   ├── code-quality.sh               # Pre-commit: lint + complexity gate             [replaces pre-commit-lint.sh]
│   ├── duplication-check.sh          # Pre-commit: duplicate code gate               [NEW]
│   ├── coverage-check.sh             # Pre-commit: test coverage gate                [NEW]
│   ├── vulnerability-scan.sh         # Pre-push: CVE scan gate                       [NEW]
│   ├── eol-check.sh                  # Pre-push: EOL dependency gate                 [NEW]
│   ├── protect-files.sh              # Pre-edit: sensitive file guard                [existing]
│   ├── audit-log.sh                  # Post-tool: async audit trail                  [existing]
│   └── verify-result-reported.sh     # Stop: sandbox safety net (Layer 2)            [existing]
│
├── scripts/                          # Tech-stack-aware runners                      [NEW LAYER]
│   ├── detect-tech.sh                # Master: detect stack, export all commands
│   ├── run-compile.sh                # Runs $BUILD_CMD
│   ├── run-quality.sh                # Runs $LINT_CMD + complexity analyser
│   ├── run-duplication.sh            # Runs $DUPLICATION_CMD
│   ├── run-coverage.sh               # Runs $COVERAGE_CMD for changed files only
│   ├── run-vuln-scan.sh              # Runs $VULN_CMD
│   └── check-eol.sh                  # Parses dep files + hits endoflife.date API
│
├── mcp-servers/                      # External system bridges
│   ├── jira-server/                  # Jira REST API — extended with 3 new tools     [extended]
│   ├── state-server/                 # DynamoDB + S3 lifecycle tracking              [existing]
│   ├── pr-server/                    # GitHub / Bitbucket PR API                     [existing]
│   ├── artifact-server/              # S3 log + report uploads                       [existing]
│   └── notify-server/                # Slack Block Kit notifications                 [existing]
│
├── settings.json                     # Hook registrations — extended                 [extended]
└── CLAUDE.md                         # Agent instructions — updated                  [updated]
```

### settings.json

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash(git commit *)",
        "hooks": [
          { "type": "command", "command": ".lighthouse/hooks/compile-check.sh",     "timeout": 60000  },
          { "type": "command", "command": ".lighthouse/hooks/code-quality.sh",      "timeout": 30000  },
          { "type": "command", "command": ".lighthouse/hooks/duplication-check.sh", "timeout": 30000  },
          { "type": "command", "command": ".lighthouse/hooks/coverage-check.sh",    "timeout": 120000 }
        ]
      },
      {
        "matcher": "Bash(git push *)",
        "hooks": [
          { "type": "command", "command": ".lighthouse/hooks/vulnerability-scan.sh", "timeout": 120000 },
          { "type": "command", "command": ".lighthouse/hooks/eol-check.sh",          "timeout": 30000  }
        ]
      },
      {
        "matcher": "Edit|Write",
        "hooks": [
          { "type": "command", "command": ".lighthouse/hooks/protect-files.sh",      "timeout": 5000   }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          { "type": "command", "command": ".lighthouse/hooks/audit-log.sh", "timeout": 5000, "isAsync": true }
        ]
      }
    ],
    "Stop": [
      {
        "matcher": "",
        "hooks": [
          { "type": "command", "command": ".lighthouse/hooks/verify-result-reported.sh", "timeout": 10000 }
        ]
      }
    ]
  }
}
```

---

## 9. Design Decisions & Rationale

### Why not put quality checks in MCPs?

MCPs are for external systems. Running `pylint`, `jacoco`, or `npm audit` is a local process invoked via the Bash tool. A skill teaches Claude which tool to run for the detected tech stack and how to interpret its output. No network call, no MCP process, no added latency, no additional maintenance surface.

**Rule:** If Claude can do it by shelling out to a CLI or reading a file — it is a script or skill. MCP is reserved for systems Claude cannot reach natively.

### Why a scripts layer between hooks and tools?

Without a shared scripts layer, every hook must independently detect the tech stack and know the right command per technology. Six hooks × six tech stacks = 36 combinations of duplicated logic scattered across six files. With `detect-tech.sh` as the single source of truth, each hook is under 15 lines, and adding a new tech stack touches exactly one file.

### Why pre-commit for some gates and pre-push for others?

Pre-commit gates (compile, quality, duplication, coverage) must be fast — the developer is waiting. They run on changed files only where possible. Pre-push gates (vulnerability scan, EOL check) involve external API calls and full dependency analysis — they are slower but appropriate at push time since pushes are less frequent than commits.

### Why do hooks output structured JSON?

Claude reads the hook output and must decide which skill to invoke and what to tell the subagent. Unstructured text forces Claude to parse human-readable output, introducing ambiguity. Structured JSON with `gate`, `findings`, `file`, `line`, and `message` fields gives Claude exactly what it needs to dispatch the right subagent with precise, actionable context.

### Why separate `quality-fixer` and `security-fixer` subagents?

Their knowledge domains are genuinely different:
- `quality-fixer` understands code structure, refactoring patterns, clean code principles, when to extract a function vs inline it
- `security-fixer` understands CVE databases, semantic versioning guarantees, how to read a changelog for breaking changes, when to upgrade vs when to find an alternative library

Combining them into one subagent would produce mediocre results in both domains. Specialisation produces excellence.

### Why max 3 retries per gate?

Without a limit, a gate that can never pass (a CVE with no available fix, a coverage requirement on generated code) creates an infinite loop. Three attempts gives the subagent enough tries for genuine fixes while failing fast on genuinely unsolvable problems. At three failures, escalation provides the developer or system with a specific, actionable failure report — not a vague "could not fix."

### Why is `/breakdown-requirements` local only?

Requirements breakdown requires interactive clarification with the person who holds the requirements. What is the scope? What are the edge cases? What is the priority relative to other work? In autonomous sandbox mode, there is no person present to answer these questions. The Jira ticket with its acceptance criteria IS the requirement.

### Why does the sandbox not use `/pickup-jira`?

The Watcher → Manager pipeline already determines the task from the webhook event. The sandbox receives the specific Jira ticket key (or PR ID) in `LIGHTHOUSE_EVENT_PAYLOAD`. There is nothing to pick — the work is already assigned before the sandbox boots.

### Why is `code-analyzer` always first?

Every implementation, fix, and quality improvement requires understanding the codebase before touching it. Naming conventions, existing patterns, test structure, build commands — these are repo-specific and cannot be assumed. Running `code-analyzer` first, cheaply (Haiku model), gives every subsequent subagent the context it needs to make decisions that fit the repo rather than imposing external patterns on it.
