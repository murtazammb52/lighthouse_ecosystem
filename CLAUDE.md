# Lighthouse — Ambient Agentic SDLC System

## What Is This Project?

Lighthouse is an autonomous, event-driven system that runs in the background, detects SDLC events from multiple sources (Jira, Bitbucket), and dispatches AI agents powered by Claude Code CLI to improve codebases — pull requests, bug fixes, code reviews, test coverage — without developer intervention.

## Quick Orientation

```
├── watcher-service/     # FastAPI webhook receiver (Jira, Bitbucket)
├── sandbox-manager/     # SQS poller → tech detection → ECS task launcher
├── sandbox-base/        # The brain: Claude Code CLI sandbox container
│   └── opt/lighthouse/  # entrypoint, hooks, agents, MCP servers, prompts
├── sandbox-java21/      # Extends sandbox-base with JDK 21
├── sandbox-java17/      # Extends sandbox-base with JDK 17
├── sandbox-python/      # Extends sandbox-base with poetry/ruff/pytest
├── sandbox-node/        # Extends sandbox-base with yarn/pnpm/typescript
├── crash-detector/      # Safety-net Lambda (~30 lines)
├── infra/               # AWS CDK (Python) — 7 stacks
└── docs/                # architecture.md, system-flow.md (comprehensive)
```

## Design Philosophy

1. **Thin orchestration, thick intelligence** — Watcher and Manager are dumb routers. ALL thinking happens inside Claude Code CLI in the sandbox.
2. **No silent failures** — Four independent layers guarantee every task gets a final status (MCP tool → Stop hook → entrypoint.sh → EventBridge Lambda).
3. **Per-repo sequencing** — SQS FIFO `MessageGroupId = "{owner}/{repo}"` prevents conflicts. No distributed locks.
4. **Cost-bounded autonomy** — `--max-budget-usd` and `--max-turns` per task type. Hard caps.
5. **Repo learning** — Learnings saved to S3 after each task, loaded on next boot. System gets smarter per repo.
6. **Plugin extensibility** — New event source = one new connector class. Nothing else changes.

## Tech Stack — ALL PYTHON

| Layer | Technology |
|---|---|
| Watcher webhooks | FastAPI + uvicorn |
| AWS services | boto3 (SQS, DynamoDB, ECS, S3, Secrets Manager) |
| Data models | Pydantic v2 |
| Logging | structlog (JSON in prod, console in dev) |
| HTTP clients | httpx (async) |
| MCP servers | `mcp` package — `from mcp.server.fastmcp import FastMCP` |
| Infrastructure | AWS CDK v2 (Python) |
| Shell scripts | Bash (entrypoint, hooks, prompt building, failure reporting) |
| Container base | `python:3.12-slim` + Node.js 20 (for Claude Code CLI npm package) |

**There is NO TypeScript or JavaScript in the application code.** Node.js is only installed in sandbox containers because Claude Code CLI is an npm package.

## Architecture at a Glance

```
Jira/Bitbucket webhooks
    → ALB → Watcher Service (FastAPI, ECS Fargate)
        → validates HMAC, deduplicates (DynamoDB), filters, normalizes
        → writes "queued" audit → pushes to SQS FIFO

SQS FIFO Queue (MessageGroupId = owner/repo)
    → Sandbox Manager (ECS Fargate, long-polls SQS)
        → detects tech stack (Git API, DynamoDB cache)
        → resolves model/budget/turns + container image
        → launches ECS Fargate task → writes "dispatched" audit
        → deletes SQS message

Sandbox Instance (ECS Fargate Task)
    → entrypoint.sh: clone repo, pull S3 learnings, set up workspace
    → claude -p "$PROMPT" --model X --max-turns Y --max-budget-usd Z
    → Claude Code: sub-agents + MCP tools + native git
    → result reported via lighthouse-state MCP → DynamoDB

Safety Net (EventBridge + Lambda)
    → catches ECS task crashes → marks "crashed" → Slack alert
```

## Key Data Flow

### Event Pipeline
`Webhook → HMAC validation → Idempotency check → Filter → Normalize → Audit (queued) → SQS FIFO → Tech detect → Config resolve → ECS RunTask → Audit (dispatched) → Sandbox boots → Claude Code works → Result reported`

### LighthouseEvent (canonical model)
Defined in `watcher-service/watcher/models/events.py`. Every webhook normalizes into:
- `event_id`, `timestamp`, `source`, `source_event_type`, `task_type`
- `repository` (url, branch, owner, name, provider)
- `context.pull_request` OR `context.jira_ticket`
- `metadata` (source_delivery_id, correlation_id)

### Task Types and Cost Config
Defined in `sandbox-manager/manager/config/task_type.py`:

| Task Type | Model | Budget | Turns | Triggered By |
|---|---|---|---|---|
| review | sonnet | $2.00 | 5 | PR opened |
| fix | sonnet | $5.00 | 10 | Bug ticket |
| implement | opus | $10.00 | 15 | Story ticket |
| test | sonnet | $3.00 | 8 | Test coverage request |

## Component Details

### Watcher Service (`watcher-service/`)
- **FastAPI app** at `watcher/main.py`, routes at `watcher/routes/webhooks.py`
- **Plugin connectors**: `BaseConnector` ABC in `connectors/base.py`, implemented by `JiraConnector` and `BitbucketConnector`
- **8-step pipeline**: validate signature → parse → idempotency (DynamoDB conditional put, 24h TTL) → filter → normalize → audit ("queued") → SQS push → respond
- **Jira filters**: must have `lighthouse`/`auto-implement` label, Story/Bug types only, skip assigned
- **Bitbucket filters**: target main/master/develop only, skip drafts, skip self-created PRs
- **ECS config**: 512 CPU / 1024 MB, behind ALB on port 3000

### Sandbox Manager (`sandbox-manager/`)
- **Async polling loop** at `manager/main.py` using `asyncio.gather` for concurrent message processing
- **Tech detection** at `manager/analyzer/tech_stack.py` — calls GitHub/Bitbucket API, checks root files (pom.xml, package.json, etc.), caches in DynamoDB 7-day TTL
- **ECS launcher** at `manager/launcher/ecs.py` — passes event as base64-encoded env var + 4 secrets from Secrets Manager
- **Graceful shutdown** via SIGTERM/SIGINT signal handlers
- **ECS config**: 256 CPU / 512 MB

### Sandbox Instance (`sandbox-base/`)
- **entrypoint.sh**: 9-step boot (decode → clone → pull learnings → setup workspace → build prompt → invoke Claude → parse output → upload metrics → fallback reporting)
- **build-prompt.sh**: generates task-specific prompt (review/implement/fix/test) from event JSON
- **report-failure.sh**: DynamoDB update + Slack alert on failure
- **CLAUDE.md** (in `opt/lighthouse/`): system instructions for the sandboxed Claude Code — NOT the same as this file
- **settings.json**: Claude Code hooks config (pre-commit lint, file protection, audit log, stop verification)
- **4 sub-agent definitions** in `opt/lighthouse/agents/`:
  - `code-analyzer.md` (haiku, read-only)
  - `test-writer.md` (sonnet)
  - `code-fixer.md` (sonnet)
  - `requirement-coder.md` (opus)
- **4 hook scripts** in `opt/lighthouse/hooks/`:
  - `pre-commit-lint.sh` — blocks commits on lint failure
  - `protect-files.sh` — blocks edits to .env, lock files, CI configs
  - `audit-log.sh` — async logging of all tool use
  - `verify-result-reported.sh` — Stop hook, ensures result was reported
- **5 MCP servers** in `opt/lighthouse/mcp-servers/`, each a standalone FastMCP Python process:
  - `state-server/server.py` — report_progress, report_success, report_failure, save_learnings (DynamoDB + S3)
  - `pr-server/server.py` — create_pr, get_pr_diff, add_pr_comment, approve_pr (GitHub/Bitbucket API)
  - `jira-server/server.py` — get_ticket, update_ticket, add_comment, get_linked_tickets (Jira REST API)
  - `artifact-server/server.py` — upload_log, upload_report (S3)
  - `notify-server/server.py` — send_slack (Slack Block Kit via webhook)
- **Container**: python:3.12-slim + Node.js 20 + AWS CLI v2 + Claude Code CLI + git/jq/curl
- **ECS config**: 2048 CPU / 4096 MB per sandbox task

### Crash Detector (`crash-detector/`)
- `handler.py` — Lambda triggered by EventBridge on ECS task STOPPED events
- Checks DynamoDB for non-final status → marks "crashed" → Slack alert
- Layer 4 of the four-layer safety net

### Infrastructure (`infra/`)
- **CDK entry**: `app.py` wires 7 stacks with dependency ordering
- **VPC** (`vpc_stack.py`): 2 AZs, public/private subnets, NAT Gateway, flow logs
- **Storage** (`storage_stack.py`): 3 DynamoDB tables (tasks with 2 GSIs, idempotency with TTL, tech-cache with TTL), S3 bucket (versioned, encrypted), 4 Secrets Manager secrets
- **Queue** (`queue_stack.py`): SQS FIFO + DLQ, 900s visibility, content-based dedup
- **ECS** (`ecs_stack.py`): Cluster, 7 ECR repos, 4 security groups, Watcher service + ALB, Manager service, 5 sandbox task definitions (default/java-21/java-17/python/node)
- **Lambda** (`lambda_stack.py`): crash-detector, Python 3.12, 128MB
- **EventBridge** (`eventbridge_stack.py`): rule for ECS task stopped → Lambda
- **Monitoring** (`monitoring_stack.py`): SNS topic, CloudWatch alarms (queue depth, DLQ), dashboard

## Four-Layer Safety Net

Every task is guaranteed a final status, no matter how it fails:

| Layer | What | Catches | Where |
|---|---|---|---|
| 1 | Claude Code calls MCP `report_success`/`report_failure` | Normal completion | `state-server/server.py` |
| 2 | Stop hook checks if result was reported | Claude ran out of turns/budget without reporting | `hooks/verify-result-reported.sh` |
| 3 | entrypoint.sh detects non-zero exit code | Claude Code process crash | `report-failure.sh` |
| 4 | EventBridge Lambda checks for non-final status | ECS infra kills container (OOM, timeout) | `crash-detector/handler.py` |

## DynamoDB Tables

| Table | Partition Key | Purpose |
|---|---|---|
| `lighthouse-tasks` | `correlationId` | Full task lifecycle audit trail. GSIs: `status-index`, `repo-index` |
| `lighthouse-idempotency` | `dedup_key` (`{source}#{deliveryId}`) | Webhook deduplication. TTL: 24h |
| `lighthouse-tech-cache` | `repo_key` (`{owner}/{repo}`) | Tech stack detection cache. TTL: 7 days |

## Task Lifecycle States
`queued → dispatched → in_progress → completed | failed | crashed`

## SQS FIFO Concurrency
- `MessageGroupId = "{owner}/{repo}"` — sequential within repo, parallel across repos
- Manager deletes message immediately after ECS launch — keeps Manager stateless
- DLQ after 3 failed receives

## Deployment

```bash
cd infra
pip install -r requirements.txt
cdk deploy --all
```

Then build/push Docker images (sandbox-base first, others depend on it), set Secrets Manager values, configure webhook URLs in Jira/Bitbucket pointing to ALB DNS.

## Key Files to Read First

If you need to understand the system quickly, read these in order:
1. `docs/system-flow.md` — comprehensive doc with 30+ Mermaid flowcharts
2. `docs/architecture.md` — concise architecture overview
3. `watcher-service/watcher/routes/webhooks.py` — the 8-step webhook pipeline
4. `watcher-service/watcher/models/events.py` — canonical event model
5. `sandbox-manager/manager/main.py` — SQS polling + dispatch loop
6. `sandbox-base/opt/lighthouse/entrypoint.sh` — sandbox boot sequence
7. `sandbox-base/opt/lighthouse/CLAUDE.md` — what the sandboxed Claude Code sees
8. `infra/app.py` — CDK stack wiring

## Important Conventions

- **All application code is Python 3.12** — no TypeScript, no JavaScript
- **MCP servers** use `from mcp.server.fastmcp import FastMCP` and `mcp.run(transport="stdio")`
- **Logging** is structlog everywhere — JSON in prod, console renderer in dev
- **Data models** are Pydantic v2 `BaseModel` with `Field(default_factory=...)`
- **Async** — Watcher uses FastAPI async routes; Manager uses `asyncio.gather`; MCP servers are sync
- **Environment variables** are the only runtime config — no config files, no CLI args
- **Secrets** flow via ECS Secrets (referencing Secrets Manager), never as plain env vars in CDK
- **Two different CLAUDE.md files exist**: this one (for us, the developers) and `sandbox-base/opt/lighthouse/CLAUDE.md` (for the sandboxed Claude Code agent at runtime)

## Status

The full system is implemented: 72 files (39 Python, 7 shell, 26 configs/docs). No tests written yet. Not deployed yet.
