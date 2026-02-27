# Lighthouse: Complete System Flow & Architecture Documentation

> **Lighthouse** is an autonomous, event-driven SDLC system that detects development events from Jira and Bitbucket, dispatches AI-powered sandbox agents (Claude Code CLI), and delivers code changes — pull requests, bug fixes, test coverage, code reviews — without developer intervention.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [High-Level Architecture](#2-high-level-architecture)
3. [Component Deep Dives](#3-component-deep-dives)
   - 3.1 [Watcher Service](#31-watcher-service)
   - 3.2 [SQS FIFO Queue](#32-sqs-fifo-queue)
   - 3.3 [Sandbox Manager](#33-sandbox-manager)
   - 3.4 [Sandbox Instance (The Brain)](#34-sandbox-instance-the-brain)
   - 3.5 [Crash Detector (Safety Net)](#35-crash-detector-safety-net)
4. [End-to-End Flows](#4-end-to-end-flows)
   - 4.1 [Jira Ticket → Feature Implementation](#41-jira-ticket--feature-implementation)
   - 4.2 [Bitbucket PR → Code Review](#42-bitbucket-pr--code-review)
   - 4.3 [Jira Bug → Bug Fix](#43-jira-bug--bug-fix)
5. [Data Models](#5-data-models)
6. [Concurrency & Sequencing](#6-concurrency--sequencing)
7. [Result Reporting: The Four-Layer Safety Net](#7-result-reporting-the-four-layer-safety-net)
8. [Hooks System](#8-hooks-system)
9. [MCP Tools](#9-mcp-tools)
10. [Sub-Agent Architecture](#10-sub-agent-architecture)
11. [Repo-Specific Learning](#11-repo-specific-learning)
12. [Cost Controls](#12-cost-controls)
13. [AWS Infrastructure](#13-aws-infrastructure)
14. [Security Model](#14-security-model)
15. [Monitoring & Observability](#15-monitoring--observability)
16. [Failure Modes & Recovery](#16-failure-modes--recovery)
17. [Flowcharts](#17-flowcharts)

---

## 1. System Overview

Lighthouse operates on a simple principle: **developers create work items (Jira tickets, pull requests), and Lighthouse autonomously picks them up, writes/reviews code, and delivers results.**

The system is intentionally divided into a **thin orchestration layer** (Watcher + Manager) that knows nothing about code or AI, and a **thick intelligence layer** (Sandbox Instance with Claude Code CLI) that does all reasoning, coding, and decision-making.

### Design Philosophy

| Principle | Implementation |
|---|---|
| **Thin orchestration, thick intelligence** | Watcher and Manager are simple routers. Claude Code does ALL thinking. |
| **No silent failures** | Four independent layers guarantee every task gets a final status. |
| **Per-repo sequencing** | SQS FIFO message groups prevent conflicts. No distributed locks. |
| **Cost-bounded autonomy** | `--max-budget-usd` and `--max-turns` per task type. Hard caps. |
| **Learning over time** | Repo-specific learnings saved to S3, loaded on next boot. |
| **Plugin extensibility** | New event sources = one new connector class. Nothing else changes. |

---

## 2. High-Level Architecture

```mermaid
graph TB
    subgraph "EVENT SOURCES"
        JIRA["Jira<br/>(Webhooks)"]
        BB["Bitbucket<br/>(Webhooks)"]
        FUTURE["Future Sources<br/>(GitHub, Slack, CI...)"]
    end

    subgraph "ORCHESTRATION LAYER"
        ALB["Application<br/>Load Balancer"]
        WS["Watcher Service<br/>(ECS Fargate)"]
        SQS["SQS FIFO Queue<br/>MessageGroupId =<br/>owner/repo"]
        SM["Sandbox Manager<br/>(ECS Fargate)"]
    end

    subgraph "INTELLIGENCE LAYER"
        SB["Sandbox Instance<br/>(ECS Fargate Task)<br/>Claude Code CLI"]
    end

    subgraph "SAFETY NET"
        EB["EventBridge Rule"]
        LAMBDA["Crash Detector<br/>Lambda"]
    end

    subgraph "AWS SERVICES"
        DDB["DynamoDB<br/>(3 Tables)"]
        S3["S3<br/>(Artifacts)"]
        SM_SEC["Secrets Manager"]
        ECR["ECR<br/>(7 Repos)"]
        CW["CloudWatch"]
    end

    subgraph "EXTERNAL APIS"
        JIRA_API["Jira API"]
        GIT_API["Git Provider API<br/>(GitHub/Bitbucket)"]
        SLACK["Slack<br/>(Webhooks)"]
    end

    JIRA -->|webhook| ALB
    BB -->|webhook| ALB
    FUTURE -.->|webhook| ALB
    ALB --> WS
    WS -->|"push event"| SQS
    WS -->|"write 'queued'"| DDB
    SQS -->|"poll"| SM
    SM -->|"runTask()"| SB
    SM -->|"write 'dispatched'"| DDB
    SB -->|"MCP: state"| DDB
    SB -->|"MCP: artifacts"| S3
    SB -->|"MCP: PR"| GIT_API
    SB -->|"MCP: Jira"| JIRA_API
    SB -->|"MCP: notify"| SLACK
    SB -.->|"task stopped"| EB
    EB -->|"trigger"| LAMBDA
    LAMBDA -->|"mark 'crashed'"| DDB
    LAMBDA -->|"alert"| SLACK
    SM -->|"detect tech stack"| GIT_API
    SM_SEC -.->|"secrets"| SB
    ECR -.->|"images"| SB

    style WS fill:#4a90d9,color:#fff
    style SM fill:#4a90d9,color:#fff
    style SB fill:#e74c3c,color:#fff
    style LAMBDA fill:#f39c12,color:#fff
    style SQS fill:#27ae60,color:#fff
```

---

## 3. Component Deep Dives

### 3.1 Watcher Service

**Purpose:** Receive webhook events from external sources, validate, deduplicate, filter, normalize, audit, and push to SQS FIFO.

**Technology:** Python 3.12, FastAPI, uvicorn, boto3, Pydantic v2, structlog

**ECS Config:** 512 CPU / 1024 MB RAM, behind ALB

#### Plugin-Based Connector Architecture

The Watcher uses an abstract base class (`BaseConnector`) that all source-specific connectors implement. Adding a new event source means writing one new connector — nothing else in the system changes.

```mermaid
classDiagram
    class BaseConnector {
        <<abstract>>
        +validate_webhook(request) bool
        +parse_event(payload) ParsedSourceEvent
        +should_process(event) bool
        +normalize_event(event) LighthouseEvent
        +get_health_status() dict
    }

    class JiraConnector {
        -webhook_secret: str
        -filter_config: ConnectorFilterConfig
        +validate_webhook() bool
        +parse_event() ParsedSourceEvent
        +should_process() bool
        +normalize_event() LighthouseEvent
        -_extract_repo_from_ticket() Repository
        -_extract_acceptance_criteria() str
    }

    class BitbucketConnector {
        -webhook_secret: str
        -filter_config: ConnectorFilterConfig
        +validate_webhook() bool
        +parse_event() ParsedSourceEvent
        +should_process() bool
        +normalize_event() LighthouseEvent
        -_is_draft_pr() bool
    }

    class GitHubConnector {
        <<future>>
    }

    BaseConnector <|-- JiraConnector
    BaseConnector <|-- BitbucketConnector
    BaseConnector <|-- GitHubConnector

    class ConnectorFilterConfig {
        +allowed_labels: list[str]
        +allowed_types: list[str]
        +allowed_statuses: list[str]
        +target_branches: list[str]
        +skip_draft: bool
        +skip_self_created: bool
        +self_author_name: str
    }
```

#### Webhook Processing Pipeline (8 Steps)

Every webhook — regardless of source — passes through the same 8-step pipeline:

```mermaid
flowchart TD
    A["Webhook Arrives<br/>(POST /webhooks/jira<br/>or /webhooks/bitbucket)"] --> B["Step 1: Validate Signature<br/>HMAC-SHA256 verification"]
    B -->|"Invalid"| B_FAIL["Return 401 Unauthorized"]
    B -->|"Valid"| C["Step 2: Parse Event<br/>Extract source-specific fields"]
    C -->|"Unsupported event"| C_SKIP["Return 200 OK<br/>(silently skip)"]
    C -->|"Parsed"| D["Step 3: Idempotency Check<br/>DynamoDB conditional write<br/>Key: source#deliveryId"]
    D -->|"Duplicate"| D_DUP["Return 200 OK<br/>(already processed)"]
    D -->|"New event"| E["Step 4: Apply Filters<br/>Connector.should_process()"]
    E -->|"Filtered out"| E_SKIP["Return 200 OK<br/>(filtered)"]
    E -->|"Should process"| F["Step 5: Normalize<br/>→ LighthouseEvent"]
    F --> G["Step 6: Write Audit Trail<br/>DynamoDB: status = 'queued'"]
    G --> H["Step 7: Push to SQS FIFO<br/>MessageGroupId = owner/repo"]
    H --> I["Step 8: Return 200 OK<br/>{eventId, correlationId}"]

    style A fill:#3498db,color:#fff
    style B_FAIL fill:#e74c3c,color:#fff
    style C_SKIP fill:#95a5a6,color:#fff
    style D_DUP fill:#95a5a6,color:#fff
    style E_SKIP fill:#95a5a6,color:#fff
    style I fill:#27ae60,color:#fff
```

#### Event Filtering Rules

Not every webhook triggers a sandbox. Configurable per connector:

**Jira Filters:**
| Rule | Purpose |
|---|---|
| Must have `lighthouse` or `auto-implement` label | Opt-in. Only tagged tickets get processed. |
| Only Story and Bug types | Skip Epics, Sub-tasks, Spikes |
| Only transition to "Ready for Development" | Prevents premature processing |
| Skip if assigned to a human | Only process unassigned work |

**Bitbucket Filters:**
| Rule | Purpose |
|---|---|
| Target branch must be `main`, `master`, or `develop` | Skip feature-to-feature PRs |
| Skip PRs by "Lighthouse" author | Prevent feedback loops |
| Skip draft PRs | Don't review incomplete work |
| Skip PRs with `[WIP]` or `[DRAFT]` in title | Convention-based filtering |

#### Idempotency Mechanism

Webhooks can be delivered multiple times (retries, network issues). The idempotency layer prevents duplicate processing:

```mermaid
sequenceDiagram
    participant WH as Webhook
    participant WS as Watcher Service
    participant DDB as DynamoDB<br/>(idempotency table)

    WH->>WS: POST /webhooks/jira<br/>(deliveryId: "abc-123")
    WS->>DDB: ConditionalPut<br/>Key: "jira#abc-123"<br/>Condition: attribute_not_exists(dedup_key)
    alt First delivery
        DDB-->>WS: Success (item created, TTL = 24h)
        WS->>WS: Continue processing...
    else Duplicate delivery
        DDB-->>WS: ConditionalCheckFailedException
        WS-->>WH: 200 OK (already processed)
    end
```

**Key:** `{source}#{sourceDeliveryId}` (e.g., `jira#webhook-delivery-abc123`)
**TTL:** 24 hours (auto-cleanup via DynamoDB TTL)

#### Task Type Mapping

The Watcher determines the `taskType` based on the source and event type. This drives all downstream decisions (model, budget, turns):

```mermaid
flowchart LR
    subgraph "Jira Events"
        JS["Story Created"] -->|"taskType"| IMPL["implement"]
        JB["Bug Created"] -->|"taskType"| FIX["fix"]
    end

    subgraph "Bitbucket Events"
        PR["PR Opened"] -->|"taskType"| REV["review"]
        PC["PR Comment<br/>(@lighthouse)"] -->|"taskType"| REV
    end

    subgraph "Future"
        CI["CI Failure"] -.->|"taskType"| FIX
        TC["Test Coverage<br/>Drop"] -.->|"taskType"| TEST["test"]
    end
```

---

### 3.2 SQS FIFO Queue

**Purpose:** Decouple the Watcher from the Manager. Provide per-repo ordering guarantees.

**Queue:** `lighthouse-task-queue.fifo`
**DLQ:** `lighthouse-task-dlq.fifo` (after 3 failed receives)

```mermaid
flowchart LR
    subgraph "Messages In Flight"
        direction TB
        M1["repo-A: PROJ-101<br/>(MessageGroupId=myorg/repo-A)"]
        M2["repo-A: PROJ-102<br/>(waiting — same group)"]
        M3["repo-B: PROJ-103<br/>(MessageGroupId=myorg/repo-B)"]
        M4["repo-C: PROJ-104<br/>(MessageGroupId=myorg/repo-C)"]
    end

    M1 -->|"Delivered NOW"| MGR["Sandbox Manager"]
    M2 -.->|"Blocked until<br/>M1 deleted"| MGR
    M3 -->|"Delivered NOW<br/>(parallel)"| MGR
    M4 -->|"Delivered NOW<br/>(parallel)"| MGR

    style M1 fill:#27ae60,color:#fff
    style M2 fill:#e74c3c,color:#fff
    style M3 fill:#27ae60,color:#fff
    style M4 fill:#27ae60,color:#fff
```

**Key Properties:**
- `MessageGroupId = "{owner}/{repo}"` — sequential within repo, parallel across repos
- `ContentBasedDeduplication = true` — SQS-level dedup (in addition to Watcher-level)
- `VisibilityTimeout = 900s` (15 min) — enough time for Manager to launch ECS task
- `MessageRetentionPeriod = 14 days`
- `MaxReceiveCount = 3` before moving to DLQ

---

### 3.3 Sandbox Manager

**Purpose:** A thin routing layer. Zero intelligence about the task. It only polls SQS, detects tech stack, selects the right container image and cost config, launches an ECS task, and cleans up.

**Technology:** Python 3.12, boto3, structlog, httpx

**ECS Config:** 256 CPU / 512 MB RAM (minimal — it's just a router)

#### Manager Processing Flow

```mermaid
flowchart TD
    A["Poll SQS FIFO<br/>(long poll, 20s)"] --> B{"Messages<br/>received?"}
    B -->|"No"| A
    B -->|"Yes"| C["For each message<br/>(asyncio.gather)"]
    C --> D["Parse LighthouseEvent<br/>from message body"]
    D --> E["Detect Tech Stack<br/>(Git API + DynamoDB cache)"]
    E --> F["Resolve Task Config<br/>(model, budget, turns)"]
    F --> G["Resolve Container Image<br/>(ECR repo by tech stack)"]
    G --> H["Launch ECS Fargate Task<br/>(ecs.run_task)"]
    H --> I["Write Audit: 'dispatched'<br/>(DynamoDB update)"]
    I --> J["Delete SQS Message<br/>(acknowledge)"]
    J --> K{"More messages<br/>in batch?"}
    K -->|"Yes"| C
    K -->|"No"| A

    H -->|"Launch fails"| L["Log error<br/>Message returns to queue<br/>(visibility timeout)"]

    style A fill:#3498db,color:#fff
    style H fill:#e74c3c,color:#fff
    style J fill:#27ae60,color:#fff
```

#### Tech Stack Detection

The Manager inspects repository files via the Git provider API — **no cloning at this stage**. Results are cached in DynamoDB for 7 days.

```mermaid
flowchart TD
    A["Need tech stack for<br/>myorg/myrepo"] --> B["Check DynamoDB<br/>tech-cache table"]
    B -->|"Cache HIT<br/>(< 7 days old)"| C["Return cached<br/>tech stack"]
    B -->|"Cache MISS"| D["Call Git Provider API<br/>(GitHub or Bitbucket)"]
    D --> E["List files at repo root"]
    E --> F{"Which files<br/>are present?"}

    F -->|"pom.xml"| G["Read pom.xml content"]
    G -->|"java.version=21"| H1["java-21"]
    G -->|"java.version=17"| H2["java-17"]
    G -->|"no version hint"| H2

    F -->|"build.gradle<br/>build.gradle.kts"| H3["java-21<br/>(default Gradle)"]
    F -->|"package.json"| H4["node"]
    F -->|"requirements.txt<br/>pyproject.toml<br/>setup.py"| H5["python"]
    F -->|"go.mod"| H6["go"]
    F -->|"Cargo.toml"| H7["rust"]
    F -->|"none matched"| H8["default"]

    H1 --> I["Cache in DynamoDB<br/>(TTL = 7 days)"]
    H2 --> I
    H3 --> I
    H4 --> I
    H5 --> I
    H6 --> I
    H7 --> I
    H8 --> I

    style A fill:#3498db,color:#fff
    style C fill:#27ae60,color:#fff
    style I fill:#27ae60,color:#fff
```

#### Task Config Resolution

```mermaid
flowchart LR
    subgraph "Task Type → Cost Config"
        direction TB
        REV["review"] --> REV_CFG["model: sonnet<br/>budget: $2.00<br/>turns: 5"]
        FIX["fix"] --> FIX_CFG["model: sonnet<br/>budget: $5.00<br/>turns: 10"]
        IMPL["implement"] --> IMPL_CFG["model: opus<br/>budget: $10.00<br/>turns: 15"]
        TEST["test"] --> TEST_CFG["model: sonnet<br/>budget: $3.00<br/>turns: 8"]
    end

    subgraph "Tech Stack → Container Image"
        direction TB
        JAVA21["java-21"] --> IMG1["lighthouse/sandbox-java21"]
        JAVA17["java-17"] --> IMG2["lighthouse/sandbox-java17"]
        PY["python"] --> IMG3["lighthouse/sandbox-python"]
        NODE["node"] --> IMG4["lighthouse/sandbox-node"]
        DEF["default/go/rust"] --> IMG5["lighthouse/sandbox-base"]
    end
```

#### ECS Task Launch — Container Overrides

The Manager passes ALL context to the sandbox via environment variables:

| Variable | Source | Example |
|---|---|---|
| `LIGHTHOUSE_EVENT_PAYLOAD` | Base64-encoded LighthouseEvent JSON | `eyJldmVudElkIjoi...` |
| `LIGHTHOUSE_CORRELATION_ID` | From event metadata | `abc-123-def-456` |
| `LIGHTHOUSE_TASK_TYPE` | From event + mapping | `implement` |
| `LIGHTHOUSE_MODEL` | From task config | `opus` |
| `LIGHTHOUSE_MAX_TURNS` | From task config | `15` |
| `LIGHTHOUSE_MAX_BUDGET_USD` | From task config | `10.00` |
| `LIGHTHOUSE_ARTIFACTS_BUCKET` | From env | `lighthouse-artifacts-bucket` |
| `AWS_REGION` | From env | `us-east-1` |

**Secrets** (injected via ECS Secrets from AWS Secrets Manager):

| Variable | Content |
|---|---|
| `ANTHROPIC_API_KEY` | Claude API key |
| `GIT_TOKEN` | Git provider access token |
| `JIRA_API_TOKEN` | Jira API token |
| `SLACK_WEBHOOK_URL` | Slack incoming webhook URL |

---

### 3.4 Sandbox Instance (The Brain)

**Purpose:** This is where ALL intelligence lives. Claude Code CLI is the backbone. It receives the event context and autonomously decides what to do — analyze, fix, code, test, review — using sub-agents and MCP tools.

**Technology:** Python 3.12 base, Claude Code CLI (Node.js), AWS CLI, Git, jq

**ECS Config:** 2048 CPU / 4096 MB RAM (needs compute for building/testing)

#### Sandbox Boot Sequence (entrypoint.sh)

```mermaid
flowchart TD
    A["Container Starts<br/>(ECS Fargate)"] --> B["Step 1: Decode Event<br/>base64 -d EVENT_PAYLOAD<br/>→ extract repo URL, branch,<br/>owner, name, provider"]
    B --> C["Step 2: Clone Repository<br/>git clone --branch $BRANCH<br/>$REPO_URL /workspace"]
    C --> D["Step 3: Pull Repo Learnings<br/>aws s3 cp learnings.md<br/>from S3 (may not exist)"]
    D --> E["Step 4: Set Up Workspace"]

    E --> E1["Copy agent definitions<br/>→ .claude/agents/"]
    E --> E2["Assemble CLAUDE.md<br/>(Lighthouse + learnings<br/>+ repo's own CLAUDE.md)"]
    E --> E3["Copy .mcp.json<br/>Copy settings.json"]
    E --> E4["Configure git credentials<br/>(user, email, token)"]

    E1 --> F["Step 5: Build Prompt<br/>build-prompt.sh $EVENT_JSON<br/>→ task-specific prompt"]
    E2 --> F
    E3 --> F
    E4 --> F

    F --> G["Step 6: Invoke Claude Code CLI"]
    G --> G_CMD["claude -p '$PROMPT'<br/>--model $MODEL<br/>--max-turns $MAX_TURNS<br/>--max-budget-usd $MAX_BUDGET<br/>--append-system-prompt '...'<br/>--output-format json<br/>--dangerously-skip-permissions"]

    G_CMD --> H{"Exit Code?"}
    H -->|"0 (success)"| I["Step 7: Parse Output<br/>Extract token usage<br/>Upload metrics to S3"]
    H -->|"non-zero"| J["Step 8: Fallback Report<br/>report-failure.sh<br/>→ DynamoDB + Slack"]

    I --> K["Step 9: Push Updated Learnings<br/>If learnings file was updated,<br/>upload to S3"]
    K --> L["Container Exits (0)"]
    J --> M["Container Exits (non-zero)"]

    style A fill:#3498db,color:#fff
    style G_CMD fill:#e74c3c,color:#fff
    style L fill:#27ae60,color:#fff
    style M fill:#e74c3c,color:#fff
```

#### Prompt Building (build-prompt.sh)

The prompt builder generates a task-specific prompt based on the event type. Each prompt is structured markdown containing the event context that Claude Code needs.

```mermaid
flowchart TD
    A["build-prompt.sh<br/>receives EVENT_JSON"] --> B{"Task Type?"}

    B -->|"review"| C["PR Review Prompt<br/>─────────────<br/>- PR title & description<br/>- Source → target branch<br/>- PR author<br/>- Diff URL<br/>- Review instructions:<br/>  security, bugs, style,<br/>  performance"]

    B -->|"implement"| D["Feature Implementation Prompt<br/>─────────────<br/>- Jira ticket key & summary<br/>- Full description<br/>- Acceptance criteria<br/>- Priority & type<br/>- Implementation instructions:<br/>  analyze, implement, test,<br/>  create PR, update Jira"]

    B -->|"fix"| E["Bug Fix Prompt<br/>─────────────<br/>- Bug ticket key & summary<br/>- Description<br/>- Steps to reproduce<br/>- Priority<br/>- Fix instructions:<br/>  root cause, fix, test,<br/>  create PR, update Jira"]

    B -->|"test"| F["Test Writing Prompt<br/>─────────────<br/>- Ticket key & summary<br/>- Description<br/>- Coverage targets<br/>- Test instructions:<br/>  existing patterns, gaps,<br/>  write tests, verify"]

    B -->|"default"| G["Generic Prompt<br/>─────────────<br/>- Full event context dump<br/>- Generic instructions"]

    C --> H["All prompts include:<br/>correlationId for tracing<br/>+ final status reminder"]
    D --> H
    E --> H
    F --> H
    G --> H
```

#### What Claude Code Does Autonomously

Once invoked, Claude Code runs fully autonomously inside the sandbox. It has access to sub-agents, MCP tools, native Bash (git, build tools), and file operations. Here's a typical autonomous workflow:

```mermaid
sequenceDiagram
    participant EP as entrypoint.sh
    participant CC as Claude Code CLI
    participant SA as Sub-Agents
    participant MCP_S as MCP: State
    participant MCP_J as MCP: Jira
    participant MCP_P as MCP: PR
    participant MCP_N as MCP: Notify
    participant GIT as Native Git (Bash)

    EP->>CC: claude -p "$PROMPT" --model opus ...

    Note over CC: Autonomous execution begins

    CC->>MCP_S: report_progress("analyzing codebase")
    CC->>SA: Spawn code-analyzer (haiku)<br/>→ "analyze structure & patterns"
    SA-->>CC: Codebase analysis results

    CC->>MCP_J: get_ticket("PROJ-123")<br/>→ read acceptance criteria

    CC->>SA: Spawn requirement-coder (opus)<br/>→ "implement email validation"
    CC->>SA: Spawn test-writer (sonnet)<br/>→ "write tests for validation"
    Note over SA: Sub-agents work in parallel

    SA-->>CC: Implementation complete
    SA-->>CC: Tests written

    CC->>GIT: bash: mvn test / npm test / pytest
    Note over CC: Verify tests pass

    CC->>GIT: git checkout -b lighthouse/jira/PROJ-123
    CC->>GIT: git add . && git commit -m "feat: ..."
    CC->>GIT: git push origin lighthouse/jira/PROJ-123

    CC->>MCP_P: create_pr(title, description, base, head)
    MCP_P-->>CC: PR #42 created (URL)

    CC->>MCP_J: add_comment("PROJ-123", "PR created: URL")
    CC->>MCP_N: send_slack("PR #42 created for PROJ-123")
    CC->>MCP_S: save_learnings("Uses Spring Boot 3.2...")
    CC->>MCP_S: report_success(summary, prUrl)

    CC-->>EP: Exit 0 + JSON output
```

---

### 3.5 Crash Detector (Safety Net)

**Purpose:** Catch ECS Fargate task crashes that happen at the infrastructure level — OOM kills, spot termination, timeout — where none of the in-container safety mechanisms can fire.

**Technology:** Python 3.12 Lambda (~30 lines), triggered by EventBridge

```mermaid
flowchart TD
    A["ECS Fargate Task<br/>Stops (any reason)"] --> B["EventBridge Rule<br/>Source: aws.ecs<br/>Detail: lastStatus=STOPPED<br/>Family: lighthouse-sandbox-*"]
    B --> C["Crash Detector Lambda"]
    C --> D["Extract correlationId<br/>from task environment<br/>(container overrides)"]
    D --> E["Check DynamoDB<br/>lighthouse-tasks"]
    E --> F{"Current status?"}

    F -->|"completed<br/>or failed"| G["No action needed<br/>(result already reported)"]
    F -->|"dispatched<br/>or in_progress"| H["Mark status = 'crashed'<br/>Record stoppedReason<br/>Record crashedAt"]
    H --> I["Send Slack Alert<br/>with task details"]

    F -->|"Item not found<br/>(no correlationId)"| J["Log warning<br/>No action"]

    style A fill:#e74c3c,color:#fff
    style H fill:#e74c3c,color:#fff
    style G fill:#27ae60,color:#fff
```

---

## 4. End-to-End Flows

### 4.1 Jira Ticket → Feature Implementation

The most comprehensive flow. A developer creates a Jira Story → Lighthouse implements it → PR is created → Jira is updated → Slack is notified.

```mermaid
sequenceDiagram
    actor Dev as Developer
    participant JIRA as Jira
    participant ALB as ALB
    participant WS as Watcher Service
    participant DDB as DynamoDB
    participant SQS as SQS FIFO
    participant SM as Sandbox Manager
    participant GIT_API as Git Provider API
    participant ECS as ECS Fargate
    participant SB as Sandbox (Claude Code)
    participant S3 as S3
    participant SLACK as Slack

    Dev->>JIRA: Create Story "PROJ-123"<br/>Label: "lighthouse"<br/>Type: Story

    JIRA->>ALB: Webhook POST<br/>/webhooks/jira
    ALB->>WS: Forward request

    Note over WS: 8-Step Pipeline
    WS->>WS: 1. Validate HMAC-SHA256 signature
    WS->>WS: 2. Parse Jira payload
    WS->>DDB: 3. Idempotency check (conditional put)
    WS->>WS: 4. Filter: has "lighthouse" label ✓
    WS->>WS: 5. Normalize → LighthouseEvent<br/>taskType = "implement"
    WS->>DDB: 6. Write audit: status = "queued"
    WS->>SQS: 7. Push to FIFO<br/>GroupId = "myorg/myrepo"
    WS-->>ALB: 8. Return 200 OK

    SM->>SQS: Poll (long poll)
    SQS-->>SM: Deliver message

    SM->>GIT_API: Detect tech stack<br/>(or use DynamoDB cache)
    GIT_API-->>SM: Files at root → java-21

    Note over SM: Resolve config
    SM->>SM: implement → opus / $10 / 15 turns
    SM->>SM: java-21 → sandbox-java21 image

    SM->>ECS: RunTask (sandbox-java21)<br/>env: PAYLOAD, MODEL=opus,<br/>MAX_BUDGET=10, MAX_TURNS=15
    SM->>DDB: Write audit: status = "dispatched"
    SM->>SQS: Delete message

    Note over SB: Sandbox boots
    SB->>SB: Decode event payload
    SB->>SB: git clone --branch main repo
    SB->>S3: Pull repo learnings (if exist)
    SB->>SB: Set up workspace<br/>(agents, CLAUDE.md, MCP, hooks)
    SB->>SB: Build prompt (implement type)
    SB->>SB: claude -p "$PROMPT"<br/>--model opus --max-turns 15<br/>--max-budget-usd 10.00

    Note over SB: Claude Code autonomous work
    SB->>DDB: MCP: report_progress("analyzing")
    SB->>SB: Sub-agent: code-analyzer
    SB->>JIRA: MCP: get_ticket("PROJ-123")
    SB->>SB: Sub-agent: requirement-coder
    SB->>SB: Sub-agent: test-writer (parallel)
    SB->>SB: Run tests → all pass ✓
    SB->>SB: git branch, commit, push
    SB->>GIT_API: MCP: create_pr(...)
    SB->>JIRA: MCP: add_comment("PR created")
    SB->>SLACK: MCP: send_slack("PR #42 created")
    SB->>S3: MCP: save_learnings(...)
    SB->>DDB: MCP: report_success(summary, prUrl)
    SB->>S3: Upload usage metrics

    Note over SB: Container exits cleanly
```

### 4.2 Bitbucket PR → Code Review

A developer opens a PR → Lighthouse reviews it → review comments are posted.

```mermaid
sequenceDiagram
    actor Dev as Developer
    participant BB as Bitbucket
    participant WS as Watcher Service
    participant DDB as DynamoDB
    participant SQS as SQS FIFO
    participant SM as Sandbox Manager
    participant ECS as ECS Fargate
    participant SB as Sandbox (Claude Code)
    participant SLACK as Slack

    Dev->>BB: Open PR #42<br/>feature-branch → main

    BB->>WS: Webhook: pull_request.opened
    WS->>WS: Validate, parse, dedup, filter
    WS->>WS: Normalize → taskType = "review"
    WS->>DDB: status = "queued"
    WS->>SQS: Push (GroupId = owner/repo)

    SM->>SQS: Poll
    SM->>SM: Detect tech stack (cached)
    SM->>SM: review → sonnet / $2 / 5 turns
    SM->>ECS: RunTask (sandbox-python)
    SM->>DDB: status = "dispatched"

    SB->>SB: Boot, clone, setup
    SB->>SB: claude -p "$PROMPT"<br/>--model sonnet --max-turns 5<br/>--max-budget-usd 2.00

    SB->>DDB: report_progress("reviewing PR")
    SB->>SB: Sub-agent: code-analyzer
    SB->>BB: MCP: get_pr_diff(42)
    SB->>SB: Analyze changes for:<br/>security, bugs, style,<br/>performance, best practices
    SB->>BB: MCP: add_pr_comment(42,<br/>"Security concern on line 45...",<br/>file="auth.py", line=45)
    SB->>BB: MCP: add_pr_comment(42,<br/>"Consider using parameterized query...")
    SB->>SLACK: MCP: send_slack("Review complete for PR #42")
    SB->>DDB: report_success("Reviewed, 2 comments posted")
```

### 4.3 Jira Bug → Bug Fix

A bug ticket is created → Lighthouse fixes it → PR is created.

```mermaid
sequenceDiagram
    actor Dev as Developer
    participant JIRA as Jira
    participant WS as Watcher Service
    participant SQS as SQS FIFO
    participant SM as Sandbox Manager
    participant SB as Sandbox (Claude Code)
    participant DDB as DynamoDB

    Dev->>JIRA: Create Bug "BUG-456"<br/>Label: "lighthouse"

    JIRA->>WS: Webhook
    WS->>WS: Validate, filter, normalize<br/>taskType = "fix"
    WS->>SQS: Push

    SM->>SQS: Poll
    SM->>SM: fix → sonnet / $5 / 10 turns
    SM->>SB: Launch ECS task

    SB->>SB: Boot, clone, setup
    SB->>DDB: report_progress("analyzing bug")
    SB->>JIRA: get_ticket("BUG-456")
    Note over SB: Read bug description,<br/>steps to reproduce
    SB->>SB: Sub-agent: code-fixer (sonnet)
    Note over SB: Root cause analysis,<br/>implement fix
    SB->>SB: Run tests → verify fix
    SB->>SB: git branch, commit, push
    SB->>SB: MCP: create_pr(...)
    SB->>JIRA: add_comment("Fix PR: URL")
    SB->>DDB: report_success(summary, prUrl)
```

---

## 5. Data Models

### LighthouseEvent (Unified Event Model)

Every webhook from every source is normalized into this single structure before entering the pipeline:

```mermaid
classDiagram
    class LighthouseEvent {
        +str event_id  (auto UUID)
        +datetime timestamp  (auto now)
        +str source  ("jira" | "bitbucket")
        +str source_event_type
        +str task_type  ("review"|"implement"|"fix"|"test")
        +Repository repository
        +EventContext context
        +EventMetadata metadata
    }

    class Repository {
        +str url  (git clone URL)
        +str branch
        +str default_branch
        +str owner
        +str name
        +str provider  ("bitbucket"|"github")
    }

    class EventContext {
        +PullRequestContext? pull_request
        +JiraTicketContext? jira_ticket
    }

    class PullRequestContext {
        +str id
        +str title
        +str description
        +str diff_url
        +str author
        +str source_branch
        +str target_branch
    }

    class JiraTicketContext {
        +str key  (e.g., "PROJ-123")
        +str summary
        +str description
        +str type  ("Story"|"Bug")
        +str priority
        +str? acceptance_criteria
        +list~str~ labels
    }

    class EventMetadata {
        +str source_delivery_id
        +str correlation_id  (auto UUID)
    }

    LighthouseEvent --> Repository
    LighthouseEvent --> EventContext
    LighthouseEvent --> EventMetadata
    EventContext --> PullRequestContext
    EventContext --> JiraTicketContext
```

### DynamoDB Tables

```mermaid
erDiagram
    LIGHTHOUSE_TASKS {
        string correlationId PK
        string eventId
        string source
        string sourceEventType
        string taskType
        string repository
        string status
        string queuedAt
        string dispatchedAt
        string completedAt
        string failedAt
        string crashedAt
        string techStack
        string model
        number maxBudgetUsd
        number maxTurns
        string ecsTaskArn
        string prUrl
        string summary
        string failureReason
        string stoppedReason
        string progressMessage
        map eventPayload
    }

    LIGHTHOUSE_IDEMPOTENCY {
        string dedup_key PK
        number ttl
        string processed_at
    }

    LIGHTHOUSE_TECH_CACHE {
        string repo_key PK
        string tech_stack
        number ttl
        string detected_at
    }

    LIGHTHOUSE_TASKS ||--o{ LIGHTHOUSE_IDEMPOTENCY : "correlates"
    LIGHTHOUSE_TASKS ||--o{ LIGHTHOUSE_TECH_CACHE : "references"
```

### Task Lifecycle States

```mermaid
stateDiagram-v2
    [*] --> queued: Watcher writes<br/>initial record
    queued --> dispatched: Manager launches<br/>ECS task
    dispatched --> in_progress: Claude Code<br/>starts working<br/>(MCP: report_progress)
    in_progress --> completed: Claude Code<br/>finishes successfully<br/>(MCP: report_success)
    in_progress --> failed: Claude Code<br/>encounters error<br/>(MCP: report_failure)
    dispatched --> failed: Stop hook or<br/>entrypoint.sh<br/>fallback
    dispatched --> crashed: Infra-level failure<br/>(EventBridge Lambda)
    in_progress --> crashed: Infra-level failure<br/>(EventBridge Lambda)
    completed --> [*]
    failed --> [*]
    crashed --> [*]
```

---

## 6. Concurrency & Sequencing

### Why SQS FIFO?

The system processes multiple events for multiple repos simultaneously. But within a single repo, events must be processed sequentially to avoid conflicts (e.g., two sandboxes trying to modify the same files).

SQS FIFO message groups solve this without any distributed locking:

```mermaid
flowchart TD
    subgraph "Events Arrive"
        E1["Event: repo-A / PROJ-101"]
        E2["Event: repo-A / PROJ-102"]
        E3["Event: repo-B / PROJ-103"]
        E4["Event: repo-C / PROJ-104"]
        E5["Event: repo-B / PROJ-105"]
    end

    subgraph "SQS FIFO Queue"
        direction LR
        G1["Group: myorg/repo-A<br/>─────<br/>PROJ-101 ← processing<br/>PROJ-102 ← waiting"]
        G2["Group: myorg/repo-B<br/>─────<br/>PROJ-103 ← processing<br/>PROJ-105 ← waiting"]
        G3["Group: myorg/repo-C<br/>─────<br/>PROJ-104 ← processing"]
    end

    subgraph "Sandbox Manager"
        SM1["Process PROJ-101<br/>(repo-A)"]
        SM2["Process PROJ-103<br/>(repo-B)"]
        SM3["Process PROJ-104<br/>(repo-C)"]
    end

    subgraph "Running Sandboxes"
        SB1["Sandbox: repo-A<br/>Working on PROJ-101"]
        SB2["Sandbox: repo-B<br/>Working on PROJ-103"]
        SB3["Sandbox: repo-C<br/>Working on PROJ-104"]
    end

    E1 --> G1
    E2 --> G1
    E3 --> G2
    E4 --> G3
    E5 --> G2

    G1 -->|"deliver"| SM1
    G2 -->|"deliver"| SM2
    G3 -->|"deliver"| SM3

    SM1 -->|"launch"| SB1
    SM2 -->|"launch"| SB2
    SM3 -->|"launch"| SB3

    style SM1 fill:#27ae60,color:#fff
    style SM2 fill:#27ae60,color:#fff
    style SM3 fill:#27ae60,color:#fff
```

**Result:** Three repos processed in parallel. Within repo-A and repo-B, events are strictly sequential. PROJ-102 won't be delivered until PROJ-101's message is deleted. No locks, no races.

### Manager's SQS Lifecycle

```mermaid
sequenceDiagram
    participant SQS as SQS FIFO
    participant SM as Sandbox Manager
    participant ECS as ECS Fargate

    loop Every iteration
        SM->>SQS: ReceiveMessage<br/>(WaitTimeSeconds=20,<br/>MaxNumberOfMessages=10)
        alt No messages
            SQS-->>SM: Empty response
            Note over SM: Loop back (long poll)
        else Messages received
            SQS-->>SM: Messages (1-10)

            par For each message (concurrent)
                SM->>SM: Parse event
                SM->>SM: Detect tech stack
                SM->>SM: Resolve config
                SM->>ECS: RunTask
                SM->>SM: Write "dispatched"
                SM->>SQS: DeleteMessage ✓
            end
        end
    end

    Note over SM: Message deleted = next<br/>in same group unblocked
```

---

## 7. Result Reporting: The Four-Layer Safety Net

The most critical architectural guarantee: **no event is ever silently lost.** Four independent layers ensure every task gets a final status, no matter how it fails.

```mermaid
flowchart TD
    START["Sandbox Task Starts"] --> CC["Claude Code Runs"]

    CC -->|"Normal completion"| L1["LAYER 1: Claude Code MCP<br/>─────────────────<br/>Claude calls lighthouse-state:<br/>report_success() or report_failure()<br/>─────────────────<br/>✅ Happy path. Works 95% of the time."]

    CC -->|"Runs out of turns/budget<br/>without reporting"| L2["LAYER 2: Stop Hook<br/>─────────────────<br/>verify-result-reported.sh fires<br/>Checks audit log for MCP calls<br/>If missing → calls report-failure.sh<br/>─────────────────<br/>✅ Catches Claude Code stopping<br/>without explicit reporting."]

    CC -->|"Claude Code process crashes<br/>(segfault, OOM, etc)"| L3["LAYER 3: entrypoint.sh Fallback<br/>─────────────────<br/>Detects non-zero exit code<br/>Calls report-failure.sh directly<br/>→ DynamoDB + Slack<br/>─────────────────<br/>✅ Catches process-level crashes."]

    CC -->|"ECS kills container<br/>(OOM, timeout, spot)"| L4["LAYER 4: EventBridge Lambda<br/>─────────────────<br/>ECS Task State Change event<br/>→ crash-detector Lambda<br/>Checks if final status exists<br/>If not → marks 'crashed' + Slack<br/>─────────────────<br/>✅ Catches infrastructure crashes."]

    L1 --> DONE["Final Status Recorded ✓"]
    L2 --> DONE
    L3 --> DONE
    L4 --> DONE

    style L1 fill:#27ae60,color:#fff
    style L2 fill:#2980b9,color:#fff
    style L3 fill:#f39c12,color:#fff
    style L4 fill:#e74c3c,color:#fff
    style DONE fill:#2c3e50,color:#fff
```

### Layer Details

| Layer | Trigger | Mechanism | Who Reports | What It Catches |
|---|---|---|---|---|
| **1. MCP Tool** | Claude Code decides to report | `lighthouse-state` MCP → DynamoDB | Claude Code | Normal success/failure (happy path) |
| **2. Stop Hook** | Claude Code stops responding | `verify-result-reported.sh` checks `/tmp/audit.log` | Hook script | Claude ran out of turns/budget without reporting |
| **3. entrypoint.sh** | Claude Code process exits non-zero | `report-failure.sh` → DynamoDB + Slack | Shell script | Claude Code process crash (segfault, exception) |
| **4. EventBridge** | ECS task STOPPED event | Lambda checks DynamoDB for final status | Lambda | OOM kill, spot termination, ECS timeout |

### Why Four Layers?

```mermaid
flowchart LR
    subgraph "What can go wrong?"
        F1["Claude forgets<br/>to report"] --> L2["Caught by<br/>Stop Hook"]
        F2["Claude Code<br/>crashes"] --> L3["Caught by<br/>entrypoint.sh"]
        F3["Container<br/>OOM-killed"] --> L4["Caught by<br/>EventBridge"]
        F4["Nothing goes<br/>wrong"] --> L1["Reported by<br/>Claude MCP"]
    end

    L1 --> OK["Status Recorded ✓"]
    L2 --> OK
    L3 --> OK
    L4 --> OK
```

---

## 8. Hooks System

Claude Code hooks provide **deterministic** validation that doesn't depend on the AI deciding to do it. They fire automatically on every relevant tool call.

```mermaid
flowchart TD
    subgraph "PreToolUse Hooks (Before tool executes)"
        direction TB
        H1["pre-commit-lint.sh<br/>─────────<br/>Trigger: Bash(git commit *)<br/>Action: Run project linter<br/>On fail: Exit 2 → blocks commit<br/>+ tells Claude why"]
        H2["protect-files.sh<br/>─────────<br/>Trigger: Edit | Write<br/>Action: Check file path against<br/>protected patterns (.env,<br/>package-lock.json, CI configs)<br/>On match: Exit 2 → blocks edit"]
    end

    subgraph "PostToolUse Hooks (After tool executes)"
        direction TB
        H3["audit-log.sh<br/>─────────<br/>Trigger: * (all tools)<br/>Action: Log tool name, input,<br/>output to /tmp/audit.log<br/>Mode: Async (non-blocking)"]
    end

    subgraph "Stop Hook (When Claude stops)"
        direction TB
        H4["verify-result-reported.sh<br/>─────────<br/>Trigger: Claude Code stops<br/>Action: Grep audit log for<br/>report_success/report_failure<br/>If missing: Call report-failure.sh"]
    end
```

### Hook Execution Flow

```mermaid
sequenceDiagram
    participant CC as Claude Code
    participant HOOK as Hook Script
    participant TOOL as Tool (Edit/Bash/etc.)

    Note over CC: Claude wants to edit a file

    CC->>HOOK: PreToolUse: protect-files.sh<br/>stdin: {"tool":"Edit","input":{"file_path":".env"}}
    HOOK->>HOOK: Check against patterns
    alt Protected file
        HOOK-->>CC: Exit 2 + stderr: "BLOCKED: .env is protected"
        Note over CC: Claude sees the block reason<br/>and adjusts its approach
    else Allowed file
        HOOK-->>CC: Exit 0
        CC->>TOOL: Execute Edit
        TOOL-->>CC: Result
        CC->>HOOK: PostToolUse: audit-log.sh (async)
        HOOK->>HOOK: Append to /tmp/audit.log
    end
```

### Protected File Patterns

| Pattern | Why Protected |
|---|---|
| `.env*` | Environment secrets |
| `*-lock.json`, `*.lock`, `poetry.lock` | Dependency lock files |
| `Dockerfile`, `docker-compose*` | Container infrastructure |
| `.github/workflows/*` | CI/CD pipelines |
| `.gitlab-ci.yml` | CI/CD pipelines |
| `Jenkinsfile` | CI/CD pipelines |
| `.circleci/*` | CI/CD pipelines |
| `Makefile` | Build infrastructure |

---

## 9. MCP Tools

Five MCP (Model Context Protocol) servers give Claude Code access to external services. Each is a standalone Python process using the FastMCP framework.

```mermaid
flowchart TD
    CC["Claude Code CLI"]

    subgraph "MCP Servers (Python / FastMCP)"
        STATE["lighthouse-state<br/>─────────<br/>DynamoDB: report_progress,<br/>report_success, report_failure<br/>S3: save_learnings"]
        PR["lighthouse-pr<br/>─────────<br/>GitHub/Bitbucket API:<br/>create_pr, get_pr_diff,<br/>add_pr_comment, approve_pr"]
        JIRA["lighthouse-jira<br/>─────────<br/>Jira REST API:<br/>get_ticket, update_ticket,<br/>add_comment,<br/>get_linked_tickets"]
        ART["lighthouse-artifacts<br/>─────────<br/>S3: upload_log,<br/>upload_report"]
        NOTIFY["lighthouse-notify<br/>─────────<br/>Slack: send_slack<br/>(Block Kit formatting)"]
    end

    CC -->|"MCP"| STATE
    CC -->|"MCP"| PR
    CC -->|"MCP"| JIRA
    CC -->|"MCP"| ART
    CC -->|"MCP"| NOTIFY

    STATE --> DDB["DynamoDB<br/>lighthouse-tasks"]
    STATE --> S3_L["S3<br/>repo-learnings/"]
    PR --> GIT["GitHub/Bitbucket<br/>REST API"]
    JIRA --> JIRA_API["Jira<br/>REST API"]
    ART --> S3_A["S3<br/>artifacts/"]
    NOTIFY --> SLACK["Slack<br/>Incoming Webhook"]

    style CC fill:#e74c3c,color:#fff
    style STATE fill:#3498db,color:#fff
    style PR fill:#3498db,color:#fff
    style JIRA fill:#3498db,color:#fff
    style ART fill:#3498db,color:#fff
    style NOTIFY fill:#3498db,color:#fff
```

### Tool Reference

#### lighthouse-state (Task Lifecycle)

| Tool | Parameters | DynamoDB Action |
|---|---|---|
| `report_progress` | `message: str` | Update: status → "in_progress", progressMessage |
| `report_success` | `summary: str`, `pr_url: str?` | Update: status → "completed", completedAt, summary, prUrl |
| `report_failure` | `reason: str` | Update: status → "failed", failedAt, failureReason |
| `save_learnings` | `learnings: str` | S3 put: `repo-learnings/{owner}/{repo}/learnings.md` |

#### lighthouse-pr (Pull Request Operations)

| Tool | Parameters | API Action |
|---|---|---|
| `create_pr` | `owner, repo, title, description, source_branch, target_branch` | POST /repos/.../pullrequests |
| `get_pr_diff` | `owner, repo, pr_id` | GET /repos/.../pullrequests/{id}/diff |
| `add_pr_comment` | `owner, repo, pr_id, comment, file?, line?` | POST /repos/.../pullrequests/{id}/comments |
| `approve_pr` | `owner, repo, pr_id` | POST /repos/.../pullrequests/{id}/approve |

#### lighthouse-jira (Jira Operations)

| Tool | Parameters | API Action |
|---|---|---|
| `get_ticket` | `ticket_key` | GET /rest/api/3/issue/{key} |
| `update_ticket` | `ticket_key, status?, comment?` | POST /rest/api/3/issue/{key}/transitions + comment |
| `add_comment` | `ticket_key, comment` | POST /rest/api/3/issue/{key}/comment |
| `get_linked_tickets` | `ticket_key` | GET /rest/api/3/issue/{key} → parse issuelinks |

#### lighthouse-artifacts (S3 Storage)

| Tool | Parameters | S3 Path |
|---|---|---|
| `upload_log` | `content, name` | `{correlationId}/logs/{name}` |
| `upload_report` | `content, name` | `{correlationId}/reports/{name}` |

#### lighthouse-notify (Slack)

| Tool | Parameters | Action |
|---|---|---|
| `send_slack` | `message, channel?` | POST to Slack webhook (Block Kit format) |

---

## 10. Sub-Agent Architecture

Claude Code can spawn specialized sub-agents that work in parallel. Each sub-agent runs independently with its own model, focus, and tool access. They cannot communicate with each other — only the parent Claude Code instance coordinates.

```mermaid
flowchart TD
    CC["Claude Code (Parent)<br/>Model: opus or sonnet<br/>Role: Coordinator"]

    CC --> CA["code-analyzer<br/>─────────<br/>Model: haiku (fast, cheap)<br/>Tools: Read, Glob, Grep, Bash<br/>Role: Read-only codebase analysis<br/>Returns: structure, patterns,<br/>tech stack, test approach"]

    CC --> TW["test-writer<br/>─────────<br/>Model: sonnet<br/>Tools: Read, Write, Edit,<br/>Bash, Glob, Grep<br/>Role: Write tests following<br/>existing patterns<br/>Returns: test files written + pass/fail"]

    CC --> CF["code-fixer<br/>─────────<br/>Model: sonnet<br/>Tools: Read, Write, Edit,<br/>Bash, Glob, Grep<br/>Role: Root cause analysis,<br/>implement fix, verify<br/>Returns: fix applied + tests pass"]

    CC --> RC["requirement-coder<br/>─────────<br/>Model: opus<br/>Tools: Read, Write, Edit,<br/>Bash, Glob, Grep<br/>Role: Implement features from<br/>Jira requirements<br/>Returns: feature implemented + tests"]

    CA -.->|"results"| CC
    TW -.->|"results"| CC
    CF -.->|"results"| CC
    RC -.->|"results"| CC

    style CC fill:#e74c3c,color:#fff
    style CA fill:#27ae60,color:#fff
    style TW fill:#3498db,color:#fff
    style CF fill:#3498db,color:#fff
    style RC fill:#9b59b6,color:#fff
```

### Sub-Agent Usage by Task Type

| Task Type | Sub-Agents Used | Sequence |
|---|---|---|
| **implement** | code-analyzer → (requirement-coder + test-writer in parallel) | Analyze first, then implement + test in parallel |
| **fix** | code-analyzer → code-fixer → test-writer | Analyze → fix → verify with tests |
| **review** | code-analyzer only | Just read and analyze |
| **test** | code-analyzer → test-writer | Analyze → write tests |

```mermaid
flowchart LR
    subgraph "implement"
        I1["code-analyzer"] --> I2["requirement-coder"]
        I1 --> I3["test-writer"]
        Note1["(parallel)"]
    end

    subgraph "fix"
        F1["code-analyzer"] --> F2["code-fixer"] --> F3["test-writer"]
    end

    subgraph "review"
        R1["code-analyzer"]
    end

    subgraph "test"
        T1["code-analyzer"] --> T2["test-writer"]
    end
```

---

## 11. Repo-Specific Learning

Lighthouse gets smarter about each repo over time. After completing a task, Claude Code saves observations about the repo's patterns, conventions, and gotchas to S3. The next sandbox for the same repo loads these learnings.

```mermaid
sequenceDiagram
    participant SB1 as Sandbox (First Run)
    participant S3 as S3 Bucket
    participant SB2 as Sandbox (Second Run)

    Note over SB1: First time working on repo-A

    SB1->>S3: Pull learnings?
    S3-->>SB1: 404 (no learnings yet)

    SB1->>SB1: Analyze codebase from scratch<br/>Discover patterns (takes time + tokens)
    SB1->>SB1: Complete task successfully

    SB1->>S3: save_learnings:<br/>"Spring Boot 3.2, JUnit 5,<br/>Maven multi-module,<br/>Checkstyle required,<br/>Tests in src/test/java..."

    Note over SB1,SB2: Time passes...

    Note over SB2: Second time working on repo-A

    SB2->>S3: Pull learnings?
    S3-->>SB2: learnings.md found!

    SB2->>SB2: Learnings appended to CLAUDE.md<br/>before Claude Code starts
    SB2->>SB2: Claude Code starts with context:<br/>"This repo uses Spring Boot 3.2..."

    Note over SB2: Skips discovery phase<br/>→ faster, cheaper, more accurate
```

### CLAUDE.md Assembly

The entrypoint assembles the final CLAUDE.md from three sources:

```mermaid
flowchart TD
    A["Lighthouse CLAUDE.md<br/>(baked into image)<br/>─────────<br/>Agent instructions, available<br/>tools, workflow, rules"] --> D["Final CLAUDE.md<br/>─────────<br/>All three merged<br/>in order"]

    B["Repo Learnings<br/>(from S3, if exists)<br/>─────────<br/>Tech stack, build commands,<br/>conventions, gotchas"] --> D

    C["Repo's Own CLAUDE.md<br/>(from cloned repo, if exists)<br/>─────────<br/>Project-specific instructions<br/>from the development team"] --> D

    D --> E["Claude Code reads this<br/>as its system context"]

    style D fill:#e74c3c,color:#fff
```

---

## 12. Cost Controls

Every sandbox task is bounded by hard cost limits. The combination of `--max-budget-usd` and `--max-turns` prevents runaway spending.

```mermaid
flowchart TD
    subgraph "Cost Boundaries Per Task"
        REV["Review<br/>─────<br/>Model: sonnet<br/>Budget: $2.00<br/>Max Turns: 5<br/>Estimated: ~$0.50"]
        FIX["Fix<br/>─────<br/>Model: sonnet<br/>Budget: $5.00<br/>Max Turns: 10<br/>Estimated: ~$2.00"]
        IMPL["Implement<br/>─────<br/>Model: opus<br/>Budget: $10.00<br/>Max Turns: 15<br/>Estimated: ~$5.00"]
        TEST["Test<br/>─────<br/>Model: sonnet<br/>Budget: $3.00<br/>Max Turns: 8<br/>Estimated: ~$1.50"]
    end

    subgraph "What Happens at Limit"
        LIMIT["Claude Code stops<br/>(turns or budget hit)"]
        LIMIT --> HOOK["Stop hook fires:<br/>verify-result-reported.sh"]
        HOOK -->|"No result reported"| FAIL["Fallback: mark 'failed'<br/>Reason: budget/turns exceeded"]
        HOOK -->|"Result already reported"| OK["Clean exit"]
    end

    subgraph "Usage Tracking"
        METRICS["S3: usage/{correlationId}.json<br/>─────<br/>model, inputTokens,<br/>outputTokens, sessionId"]
    end
```

---

## 13. AWS Infrastructure

### Infrastructure Stacks (CDK)

The entire infrastructure is defined in AWS CDK (Python) across 7 stacks:

```mermaid
flowchart TD
    subgraph "CDK App (app.py)"
        VPC["VPC Stack<br/>─────<br/>VPC, 2 AZs, public/private<br/>subnets, NAT Gateway,<br/>VPC Flow Logs"]

        STORAGE["Storage Stack<br/>─────<br/>DynamoDB: 3 tables<br/>S3: artifacts bucket<br/>Secrets Manager: 4 secrets"]

        QUEUE["Queue Stack<br/>─────<br/>SQS FIFO + DLQ"]

        ECS["ECS Stack<br/>─────<br/>Cluster, 7 ECR repos,<br/>4 security groups,<br/>Watcher Service + ALB,<br/>Manager Service,<br/>5 Sandbox Task Defs"]

        LAMBDA_S["Lambda Stack<br/>─────<br/>crash-detector Lambda"]

        EB["EventBridge Stack<br/>─────<br/>ECS task stopped rule<br/>→ Lambda target"]

        MONITOR["Monitoring Stack<br/>─────<br/>SNS topic, CloudWatch<br/>alarms, dashboard"]
    end

    VPC --> ECS
    VPC --> LAMBDA_S
    STORAGE --> ECS
    STORAGE --> LAMBDA_S
    STORAGE --> EB
    QUEUE --> ECS
    LAMBDA_S --> EB
    ECS --> MONITOR
    QUEUE --> MONITOR

    style ECS fill:#e74c3c,color:#fff
```

### Stack Dependencies

```mermaid
flowchart LR
    VPC["VPC Stack"] --> ECS["ECS Stack"]
    STORAGE["Storage Stack"] --> ECS
    QUEUE["Queue Stack"] --> ECS
    VPC --> LAMBDA["Lambda Stack"]
    STORAGE --> LAMBDA
    ECS --> EB["EventBridge Stack"]
    LAMBDA --> EB
    STORAGE --> EB
    ECS --> MON["Monitoring Stack"]
    QUEUE --> MON

    style VPC fill:#3498db,color:#fff
    style STORAGE fill:#27ae60,color:#fff
    style QUEUE fill:#f39c12,color:#fff
    style ECS fill:#e74c3c,color:#fff
    style LAMBDA fill:#9b59b6,color:#fff
    style EB fill:#9b59b6,color:#fff
    style MON fill:#95a5a6,color:#fff
```

### Network Architecture

```mermaid
flowchart TD
    subgraph "VPC (2 Availability Zones)"
        subgraph "Public Subnets"
            ALB["Application<br/>Load Balancer<br/>(internet-facing)"]
            NAT["NAT Gateway<br/>(outbound internet)"]
        end

        subgraph "Private Subnets"
            WS["Watcher Service<br/>(ECS Fargate)<br/>Port 3000"]
            SM["Sandbox Manager<br/>(ECS Fargate)"]
            SB["Sandbox Tasks<br/>(ECS Fargate)<br/>[0..N instances]"]
        end

        ALB -->|"port 3000"| WS
        WS --> NAT
        SM --> NAT
        SB --> NAT
    end

    INTERNET["Internet<br/>(Webhooks, APIs)"] -->|"HTTP/HTTPS"| ALB
    NAT -->|"Outbound"| INTERNET

    subgraph "Security Groups"
        SG1["ALB SG<br/>Ingress: 80, 443"]
        SG2["Watcher SG<br/>Ingress: 3000 from ALB only"]
        SG3["Manager SG<br/>Outbound: all"]
        SG4["Sandbox SG<br/>Outbound: all"]
    end
```

### ECR Repositories

| Repository | Image | Used By |
|---|---|---|
| `lighthouse/watcher-service` | FastAPI webhook handler | Watcher ECS Service |
| `lighthouse/sandbox-manager` | SQS poller + ECS launcher | Manager ECS Service |
| `lighthouse/sandbox-base` | Python 3.12 + Claude Code + tools | Default sandbox tasks |
| `lighthouse/sandbox-java21` | Base + JDK 21 + Maven + Gradle | Java 21 projects |
| `lighthouse/sandbox-java17` | Base + JDK 17 + Maven + Gradle | Java 17 projects |
| `lighthouse/sandbox-python` | Base + poetry + ruff + pytest | Python projects |
| `lighthouse/sandbox-node` | Base + yarn + pnpm + typescript | Node/TS projects |

### Container Image Hierarchy

```mermaid
flowchart TD
    BASE["python:3.12-slim<br/>(OS base)"]
    SB["lighthouse/sandbox-base<br/>─────<br/>+ Node.js 20 (for Claude CLI)<br/>+ AWS CLI v2<br/>+ Claude Code CLI<br/>+ git, jq, curl<br/>+ MCP servers<br/>+ hooks, agents, scripts"]

    BASE --> SB
    SB --> J21["lighthouse/sandbox-java21<br/>+ JDK 21 + Maven + Gradle"]
    SB --> J17["lighthouse/sandbox-java17<br/>+ JDK 17 + Maven + Gradle"]
    SB --> PY["lighthouse/sandbox-python<br/>+ poetry + ruff + black<br/>+ pytest + mypy"]
    SB --> NODE["lighthouse/sandbox-node<br/>+ yarn + pnpm + typescript<br/>+ eslint + prettier + jest"]

    style SB fill:#e74c3c,color:#fff
```

---

## 14. Security Model

```mermaid
flowchart TD
    subgraph "Webhook Validation"
        WH["Incoming Webhook"] --> HMAC["HMAC-SHA256<br/>Signature Verification"]
        HMAC -->|"Invalid"| REJECT["401 Reject"]
        HMAC -->|"Valid"| ACCEPT["Process"]
    end

    subgraph "Network Isolation"
        ALB_PUB["ALB in Public Subnet"]
        SERVICES["All services in<br/>Private Subnets"]
        NAT_OUT["Outbound only<br/>via NAT Gateway"]
        ALB_PUB --> SERVICES
        SERVICES --> NAT_OUT
    end

    subgraph "Secrets Management"
        SM_SECRETS["AWS Secrets Manager"]
        SM_SECRETS -->|"ECS Secrets"| SANDBOX["Sandbox containers"]
        Note_Secrets["Secrets never in env vars,<br/>code, or logs"]
    end

    subgraph "Sandbox Isolation"
        FARGATE["ECS Fargate<br/>─────<br/>Each sandbox is an<br/>isolated container.<br/>No shared filesystem.<br/>No container-to-container<br/>networking."]
        SKIP["--dangerously-skip-permissions<br/>─────<br/>Safe because sandbox is<br/>ephemeral & isolated.<br/>No user data at risk."]
    end

    subgraph "File Protection (Hooks)"
        HOOKS["protect-files.sh<br/>─────<br/>Blocks edits to:<br/>.env, lock files,<br/>CI configs, Dockerfiles"]
    end

    subgraph "IAM Least Privilege"
        WATCHER_ROLE["Watcher Role<br/>─────<br/>DynamoDB: RW (tasks, idemp.)<br/>SQS: SendMessage only"]
        MANAGER_ROLE["Manager Role<br/>─────<br/>SQS: Consume<br/>ECS: RunTask<br/>DynamoDB: RW<br/>SecretsManager: Read"]
        SANDBOX_ROLE["Sandbox Role<br/>─────<br/>DynamoDB: RW (tasks only)<br/>S3: RW (artifacts only)"]
    end
```

---

## 15. Monitoring & Observability

### CloudWatch Dashboard

```mermaid
flowchart LR
    subgraph "Dashboard Widgets"
        W1["Queue Depth<br/>(SQS visible messages)"]
        W2["DLQ Depth<br/>(SQS DLQ messages)"]
        W3["Sandbox Count<br/>(running ECS tasks)"]
        W4["Error Rate<br/>(task failures/crashes)"]
    end

    subgraph "Alarms → SNS → Alert"
        A1["Queue > 50 messages<br/>→ Alarm → SNS"]
        A2["DLQ > 0 messages<br/>→ Alarm → SNS"]
        A3["Crash detected<br/>→ Direct Slack alert"]
    end
```

### Log Groups

| Log Group | Source | Retention |
|---|---|---|
| `/ecs/lighthouse-watcher` | Watcher Service | 14 days |
| `/ecs/lighthouse-sandbox-manager` | Sandbox Manager | 14 days |
| `/ecs/lighthouse-sandbox-default` | Default sandbox tasks | 14 days |
| `/ecs/lighthouse-sandbox-java-21` | Java 21 sandbox tasks | 14 days |
| `/ecs/lighthouse-sandbox-java-17` | Java 17 sandbox tasks | 14 days |
| `/ecs/lighthouse-sandbox-python` | Python sandbox tasks | 14 days |
| `/ecs/lighthouse-sandbox-node` | Node.js sandbox tasks | 14 days |
| `/aws/lambda/lighthouse-crash-detector` | Crash detector Lambda | 14 days |

### Audit Trail Query Patterns

Using DynamoDB Global Secondary Indexes:

```
# Find all tasks by status (e.g., all crashed tasks)
GSI: status-index (status + queuedAt)
Query: status = "crashed"

# Find all tasks for a specific repo
GSI: repo-index (repository + queuedAt)
Query: repository = "myorg/myrepo"

# Get full lifecycle for a task
Primary Key: correlationId = "abc-123"
→ Returns all timestamps: queuedAt, dispatchedAt, completedAt/failedAt/crashedAt
```

---

## 16. Failure Modes & Recovery

### Failure Scenarios and How Lighthouse Handles Them

```mermaid
flowchart TD
    subgraph "Webhook Delivery Failures"
        WF1["Webhook retry<br/>(duplicate delivery)"] --> WR1["Idempotency check<br/>→ silently skip"]
        WF2["Webhook signature<br/>mismatch"] --> WR2["401 Unauthorized<br/>→ logged, no processing"]
        WF3["Watcher Service down"] --> WR3["ALB health check fails<br/>→ ECS restarts service<br/>→ Webhooks queued by source"]
    end

    subgraph "Queue Failures"
        QF1["Message processing<br/>fails 3 times"] --> QR1["Message moves to DLQ<br/>→ Alarm triggers"]
        QF2["Manager crashes<br/>mid-processing"] --> QR2["Message returns to queue<br/>(visibility timeout)<br/>→ reprocessed"]
    end

    subgraph "Sandbox Failures"
        SF1["Claude Code succeeds"] --> SR1["Layer 1: MCP report ✓"]
        SF2["Claude exhausts<br/>turns/budget"] --> SR2["Layer 2: Stop hook ✓"]
        SF3["Claude Code process<br/>crashes"] --> SR3["Layer 3: entrypoint.sh ✓"]
        SF4["Container OOM/<br/>timeout/killed"] --> SR4["Layer 4: EventBridge ✓"]
    end

    subgraph "Merge Conflicts"
        MF1["Sandbox pushes branch<br/>but can't merge"] --> MR1["PR created anyway<br/>→ human resolves conflict<br/>→ Jira comment + Slack alert"]
    end
```

### Graceful Shutdown (Manager)

```mermaid
sequenceDiagram
    participant OS as OS / ECS
    participant SM as Sandbox Manager
    participant SQS as SQS Queue

    OS->>SM: SIGTERM
    SM->>SM: Set shutdown flag = True

    Note over SM: Finish current batch<br/>(don't start new poll)

    SM->>SM: Complete in-flight messages
    SM->>SQS: Delete processed messages
    SM->>SM: Log "Shutting down gracefully"
    SM->>OS: Exit 0
```

---

## 17. Flowcharts

### Complete System Sequence (Happy Path)

```mermaid
flowchart TD
    A["Developer creates<br/>Jira ticket / opens PR"] --> B["Source system sends<br/>webhook to ALB"]
    B --> C["Watcher Service receives<br/>POST /webhooks/{source}"]
    C --> D["Validate HMAC signature"]
    D -->|"✗"| D_FAIL["401 Unauthorized"]
    D -->|"✓"| E["Parse source-specific payload"]
    E --> F["Idempotency check<br/>(DynamoDB conditional put)"]
    F -->|"Duplicate"| F_DUP["200 OK (skip)"]
    F -->|"New"| G["Apply source filters<br/>(labels, types, branches)"]
    G -->|"Filtered"| G_SKIP["200 OK (filtered)"]
    G -->|"Pass"| H["Normalize → LighthouseEvent"]
    H --> I["Write audit: status='queued'<br/>(DynamoDB)"]
    I --> J["Push to SQS FIFO<br/>(GroupId = owner/repo)"]
    J --> K["Manager polls SQS"]
    K --> L["Detect tech stack<br/>(Git API / cache)"]
    L --> M["Resolve config<br/>(model, budget, turns, image)"]
    M --> N["Launch ECS Fargate task"]
    N --> O["Write audit: status='dispatched'"]
    O --> P["Delete SQS message"]
    P --> Q["Sandbox boots<br/>(entrypoint.sh)"]
    Q --> R["Clone repo + pull learnings"]
    R --> S["Set up workspace<br/>(agents, MCP, hooks)"]
    S --> T["Build task-specific prompt"]
    T --> U["claude -p '$PROMPT'<br/>--model --max-turns --max-budget"]
    U --> V["Claude Code works autonomously"]
    V --> W["Report result via MCP<br/>(success/failure)"]
    W --> X["Upload usage metrics to S3"]
    X --> Y["Container exits"]

    style A fill:#3498db,color:#fff
    style U fill:#e74c3c,color:#fff
    style W fill:#27ae60,color:#fff
    style D_FAIL fill:#e74c3c,color:#fff
```

### Message Flow Through the System

```mermaid
flowchart LR
    subgraph "Input"
        W1["Jira Webhook"]
        W2["Bitbucket Webhook"]
    end

    subgraph "Watcher"
        VALIDATE["Validate"]
        DEDUP["Dedup"]
        FILTER["Filter"]
        NORM["Normalize"]
    end

    subgraph "Queue"
        SQS["SQS FIFO<br/>(per-repo groups)"]
    end

    subgraph "Manager"
        DETECT["Detect<br/>Tech Stack"]
        CONFIG["Resolve<br/>Config"]
        LAUNCH["Launch<br/>ECS Task"]
    end

    subgraph "Sandbox"
        BOOT["Boot"]
        CLONE["Clone"]
        CLAUDE["Claude<br/>Code CLI"]
        REPORT["Report"]
    end

    W1 --> VALIDATE
    W2 --> VALIDATE
    VALIDATE --> DEDUP --> FILTER --> NORM --> SQS
    SQS --> DETECT --> CONFIG --> LAUNCH
    LAUNCH --> BOOT --> CLONE --> CLAUDE --> REPORT
```

### Data Flow: What Gets Stored Where

```mermaid
flowchart TD
    subgraph "DynamoDB: lighthouse-tasks"
        DDB_T["Partition Key: correlationId<br/>─────<br/>status, timestamps, taskType,<br/>model, budget, prUrl, summary,<br/>failureReason, eventPayload<br/>─────<br/>GSI: status-index<br/>GSI: repo-index"]
    end

    subgraph "DynamoDB: lighthouse-idempotency"
        DDB_I["Partition Key: dedup_key<br/>(source#deliveryId)<br/>TTL: 24 hours"]
    end

    subgraph "DynamoDB: lighthouse-tech-cache"
        DDB_TC["Partition Key: repo_key<br/>(owner/repo)<br/>TTL: 7 days"]
    end

    subgraph "S3: lighthouse-artifacts"
        S3_U["usage/{correlationId}.json<br/>(token counts, model, session)"]
        S3_L["repo-learnings/{owner}/{repo}/learnings.md<br/>(patterns, conventions, gotchas)"]
        S3_A["{correlationId}/logs/{name}<br/>{correlationId}/reports/{name}<br/>(task outputs)"]
    end

    WS["Watcher"] -->|"queued status"| DDB_T
    WS -->|"dedup check"| DDB_I
    SM["Manager"] -->|"dispatched status"| DDB_T
    SM -->|"tech cache"| DDB_TC
    SB["Sandbox"] -->|"in_progress/completed/failed"| DDB_T
    SB -->|"usage metrics"| S3_U
    SB -->|"repo learnings"| S3_L
    SB -->|"logs/reports"| S3_A
    LAMBDA["Crash Lambda"] -->|"crashed status"| DDB_T
```

### Complete Infrastructure Diagram

```mermaid
flowchart TD
    subgraph "Internet"
        JIRA_WH["Jira Webhooks"]
        BB_WH["Bitbucket Webhooks"]
    end

    subgraph "AWS Account"
        subgraph "VPC"
            subgraph "Public Subnets"
                ALB["ALB<br/>(lighthouse-alb)"]
                NAT["NAT Gateway"]
            end

            subgraph "Private Subnets"
                subgraph "ECS Cluster: lighthouse"
                    WS_SVC["Watcher Service<br/>512 CPU / 1GB<br/>Desired: 1"]
                    SM_SVC["Manager Service<br/>256 CPU / 512MB<br/>Desired: 1"]
                    SB_TASKS["Sandbox Tasks<br/>2048 CPU / 4GB<br/>0..N instances"]
                end
            end
        end

        subgraph "Messaging"
            SQS_Q["SQS FIFO<br/>lighthouse-task-queue.fifo"]
            SQS_DLQ["SQS DLQ<br/>lighthouse-task-dlq.fifo"]
        end

        subgraph "Storage"
            DDB1["DynamoDB<br/>lighthouse-tasks"]
            DDB2["DynamoDB<br/>lighthouse-idempotency"]
            DDB3["DynamoDB<br/>lighthouse-tech-cache"]
            S3_B["S3<br/>lighthouse-artifacts"]
        end

        subgraph "Security"
            SEC1["Secret: anthropic-api-key"]
            SEC2["Secret: jira-api-token"]
            SEC3["Secret: git-access-token"]
            SEC4["Secret: slack-webhook-url"]
        end

        subgraph "Compute"
            LAMBDA_F["Lambda<br/>crash-detector"]
        end

        subgraph "Events"
            EB_RULE["EventBridge Rule<br/>ECS Task Stopped"]
        end

        subgraph "Monitoring"
            CW["CloudWatch<br/>Dashboard + Alarms"]
            SNS["SNS Topic<br/>Alerts"]
        end

        subgraph "Container Registry"
            ECR1["ECR: watcher-service"]
            ECR2["ECR: sandbox-manager"]
            ECR3["ECR: sandbox-base"]
            ECR4["ECR: sandbox-java21"]
            ECR5["ECR: sandbox-java17"]
            ECR6["ECR: sandbox-python"]
            ECR7["ECR: sandbox-node"]
        end
    end

    JIRA_WH --> ALB
    BB_WH --> ALB
    ALB --> WS_SVC
    WS_SVC --> SQS_Q
    WS_SVC --> DDB1
    WS_SVC --> DDB2
    SQS_Q --> SM_SVC
    SQS_Q -->|"max receives"| SQS_DLQ
    SM_SVC --> DDB1
    SM_SVC --> DDB3
    SM_SVC --> SB_TASKS
    SB_TASKS --> DDB1
    SB_TASKS --> S3_B
    SB_TASKS -.-> EB_RULE
    EB_RULE --> LAMBDA_F
    LAMBDA_F --> DDB1
    SQS_Q --> CW
    SQS_DLQ --> CW
    CW --> SNS
```

---

## Appendix A: File Structure

```
lighthouse_ecosystem/
├── watcher-service/                    # Webhook receiver
│   ├── Dockerfile
│   ├── requirements.txt
│   └── watcher/
│       ├── main.py                     # FastAPI app factory
│       ├── models/
│       │   └── events.py               # Pydantic v2 event models
│       ├── connectors/
│       │   ├── base.py                 # BaseConnector ABC
│       │   ├── jira.py                 # Jira webhook connector
│       │   └── bitbucket.py            # Bitbucket webhook connector
│       ├── services/
│       │   ├── idempotency.py          # DynamoDB dedup
│       │   ├── audit.py                # DynamoDB audit trail
│       │   └── event_filter.py         # Filter delegation
│       └── routes/
│           └── webhooks.py             # FastAPI routes + pipeline
│
├── sandbox-manager/                    # SQS poller + ECS launcher
│   ├── Dockerfile
│   ├── requirements.txt
│   └── manager/
│       ├── main.py                     # Async SQS polling loop
│       ├── config/
│       │   └── task_type.py            # Model/budget/turns mapping
│       ├── analyzer/
│       │   └── tech_stack.py           # Git API tech detection
│       ├── launcher/
│       │   └── ecs.py                  # ECS RunTask wrapper
│       └── services/
│           └── audit.py                # DynamoDB "dispatched" writes
│
├── sandbox-base/                       # Base sandbox container
│   ├── Dockerfile                      # Python 3.12 + Node.js + Claude CLI
│   └── opt/lighthouse/
│       ├── entrypoint.sh               # Boot sequence
│       ├── build-prompt.sh             # Task-specific prompt builder
│       ├── report-failure.sh           # Fallback failure reporter
│       ├── CLAUDE.md                   # Claude Code system instructions
│       ├── settings.json               # Claude Code hooks config
│       ├── .mcp.json                   # MCP server definitions
│       ├── agents/
│       │   ├── code-analyzer.md        # Read-only analysis (haiku)
│       │   ├── test-writer.md          # Test engineering (sonnet)
│       │   ├── code-fixer.md           # Bug fixing (sonnet)
│       │   └── requirement-coder.md    # Feature impl (opus)
│       ├── hooks/
│       │   ├── pre-commit-lint.sh      # Linter gate
│       │   ├── protect-files.sh        # File protection
│       │   ├── audit-log.sh            # Tool use logging
│       │   └── verify-result-reported.sh # Stop safety net
│       └── mcp-servers/
│           ├── state-server/server.py  # DynamoDB state + S3 learnings
│           ├── pr-server/server.py     # GitHub/Bitbucket PR API
│           ├── jira-server/server.py   # Jira REST API
│           ├── artifact-server/server.py # S3 uploads
│           └── notify-server/server.py # Slack notifications
│
├── sandbox-java21/Dockerfile           # + JDK 21 + Maven + Gradle
├── sandbox-java17/Dockerfile           # + JDK 17 + Maven + Gradle
├── sandbox-python/Dockerfile           # + poetry + ruff + pytest
├── sandbox-node/Dockerfile             # + yarn + pnpm + typescript
│
├── crash-detector/                     # Safety net Lambda
│   ├── handler.py                      # ~30 lines
│   └── requirements.txt
│
├── infra/                              # AWS CDK (Python)
│   ├── app.py                          # CDK app entry point
│   ├── cdk.json
│   ├── requirements.txt
│   └── stacks/
│       ├── vpc_stack.py                # VPC, subnets, NAT
│       ├── storage_stack.py            # DynamoDB, S3, Secrets
│       ├── queue_stack.py              # SQS FIFO + DLQ
│       ├── ecs_stack.py                # ECS cluster, services, tasks
│       ├── lambda_stack.py             # Crash detector Lambda
│       ├── eventbridge_stack.py        # ECS task stopped rule
│       └── monitoring_stack.py         # CloudWatch, SNS, alarms
│
└── docs/
    ├── architecture.md                 # Architecture overview
    └── system-flow.md                  # This document
```

---

## Appendix B: Environment Variables Reference

### Watcher Service

| Variable | Source | Description |
|---|---|---|
| `SQS_QUEUE_URL` | CDK Output | SQS FIFO queue URL |
| `DYNAMODB_TASKS_TABLE` | CDK Output | Tasks audit table name |
| `DYNAMODB_IDEMPOTENCY_TABLE` | CDK Output | Idempotency table name |
| `JIRA_WEBHOOK_SECRET` | Config | HMAC secret for Jira webhooks |
| `BITBUCKET_WEBHOOK_SECRET` | Config | HMAC secret for Bitbucket webhooks |

### Sandbox Manager

| Variable | Source | Description |
|---|---|---|
| `SQS_QUEUE_URL` | CDK Output | SQS FIFO queue URL |
| `ECS_CLUSTER_ARN` | CDK Output | ECS cluster ARN |
| `DYNAMODB_TASKS_TABLE` | CDK Output | Tasks audit table name |
| `DYNAMODB_TECH_CACHE_TABLE` | CDK Output | Tech cache table name |
| `SANDBOX_SUBNETS` | CDK Output | Comma-separated private subnet IDs |
| `SANDBOX_SECURITY_GROUP` | CDK Output | Sandbox security group ID |
| `LIGHTHOUSE_ARTIFACTS_BUCKET` | CDK Output | S3 artifacts bucket name |

### Sandbox Container

| Variable | Source | Description |
|---|---|---|
| `LIGHTHOUSE_EVENT_PAYLOAD` | Manager (base64) | Full event JSON |
| `LIGHTHOUSE_CORRELATION_ID` | Manager | Tracing correlation ID |
| `LIGHTHOUSE_TASK_TYPE` | Manager | review / fix / implement / test |
| `LIGHTHOUSE_MODEL` | Manager | sonnet / opus |
| `LIGHTHOUSE_MAX_TURNS` | Manager | Max Claude Code turns |
| `LIGHTHOUSE_MAX_BUDGET_USD` | Manager | Max dollar spend |
| `LIGHTHOUSE_ARTIFACTS_BUCKET` | Manager | S3 bucket name |
| `AWS_REGION` | Manager | AWS region |
| `ANTHROPIC_API_KEY` | ECS Secret | Claude API key |
| `GIT_TOKEN` | ECS Secret | Git provider access token |
| `JIRA_API_TOKEN` | ECS Secret | Jira API token |
| `SLACK_WEBHOOK_URL` | ECS Secret | Slack webhook URL |

---

## Appendix C: Deployment

```bash
# 1. Install CDK dependencies
cd lighthouse_ecosystem/infra
pip install -r requirements.txt

# 2. Deploy all stacks (ordered by dependencies)
cdk deploy --all

# 3. Build and push container images
# (For each service/sandbox, from the respective directory)
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin {ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com

# Build and push sandbox-base first (other sandboxes depend on it)
cd sandbox-base
docker build -t lighthouse/sandbox-base .
docker tag lighthouse/sandbox-base:latest {ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/lighthouse/sandbox-base:latest
docker push {ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/lighthouse/sandbox-base:latest

# Then build tech-specific sandboxes
cd ../sandbox-java21
docker build -t lighthouse/sandbox-java21 .
# ... tag and push

# Build and push services
cd ../watcher-service
docker build -t lighthouse/watcher-service .
# ... tag and push

cd ../sandbox-manager
docker build -t lighthouse/sandbox-manager .
# ... tag and push

# 4. Set secrets in AWS Secrets Manager
aws secretsmanager put-secret-value --secret-id lighthouse/anthropic-api-key --secret-string "sk-ant-..."
aws secretsmanager put-secret-value --secret-id lighthouse/jira-api-token --secret-string "..."
aws secretsmanager put-secret-value --secret-id lighthouse/git-access-token --secret-string "..."
aws secretsmanager put-secret-value --secret-id lighthouse/slack-webhook-url --secret-string "https://hooks.slack.com/..."

# 5. Configure webhook URLs in source systems
# Jira: Settings → Webhooks → URL: http://{ALB_DNS}/webhooks/jira
# Bitbucket: Repo Settings → Webhooks → URL: http://{ALB_DNS}/webhooks/bitbucket
```
