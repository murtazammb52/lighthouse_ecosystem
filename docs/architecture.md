# Lighthouse: Ambient Agentic SDLC System — Architecture

## Overview

Lighthouse is an autonomous, event-driven system that runs in the background, detects SDLC events from multiple sources (Jira, Git/Bitbucket), and dispatches AI agents powered by Claude Code CLI to improve codebases — without developer intervention.

## Components

### 1. Watcher Service
- Receives webhooks from Jira/Bitbucket via ALB
- Plugin-based connector architecture (IEventConnector)
- Event filtering, idempotency dedup, normalization
- Writes "queued" audit state → pushes to SQS FIFO

### 2. Sandbox Manager
- Polls SQS FIFO queue
- Detects tech stack via Git provider API (cached)
- Selects container image + model/budget/turns config
- Launches ECS Fargate sandbox task
- Writes "dispatched" audit state

### 3. Sandbox Instance (The Brain)
- Clones repo, pulls learnings, sets up Claude Code workspace
- Invokes `claude -p` with event-specific prompt
- Claude Code uses sub-agents + MCP tools autonomously
- Four-layer result reporting safety net

### 4. Safety Net (EventBridge + Lambda)
- Catches ECS task crashes at infrastructure level
- Marks tasks as "crashed" in DynamoDB
- Sends Slack alerts

## Key Infrastructure
- **SQS FIFO**: Per-repo sequencing via MessageGroupId
- **DynamoDB**: Tasks table (audit trail), idempotency, tech cache
- **S3**: Artifacts, usage metrics, repo learnings
- **ECS Fargate**: All compute (watcher, manager, sandboxes)
- **Secrets Manager**: API keys and tokens

## Task Types
| Type | Model | Budget | Turns |
|------|-------|--------|-------|
| review | sonnet | $2.00 | 5 |
| fix | sonnet | $5.00 | 10 |
| implement | opus | $10.00 | 15 |
| test | sonnet | $3.00 | 8 |

## Tech Stack
- **Python 3.12** throughout all services
- **FastAPI** for watcher-service webhooks
- **boto3** for all AWS services
- **Pydantic** for data models
- **structlog** for structured logging
- **httpx** for HTTP API calls
- **mcp** (Python MCP SDK) for MCP servers
- **AWS CDK v2** (Python) for infrastructure
- Bash scripts for sandbox entrypoint, hooks, prompt building

## Deployment
```bash
cd infra
pip install -r requirements.txt
cdk deploy --all
```
