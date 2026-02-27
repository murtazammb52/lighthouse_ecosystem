#!/usr/bin/env python3
"""Lighthouse AWS CDK application entry point."""

import os
import aws_cdk as cdk

from stacks.vpc_stack import VpcStack
from stacks.storage_stack import StorageStack
from stacks.queue_stack import QueueStack
from stacks.ecs_stack import EcsStack
from stacks.lambda_stack import LambdaStack
from stacks.eventbridge_stack import EventBridgeStack
from stacks.monitoring_stack import MonitoringStack

app = cdk.App()

env = cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION", "us-east-1"),
)

# --- Foundation stacks (no cross-stack dependencies) ---

vpc_stack = VpcStack(app, "LighthouseVpc", env=env)

storage_stack = StorageStack(app, "LighthouseStorage", env=env)

queue_stack = QueueStack(app, "LighthouseQueues", env=env)

# --- ECS stack (depends on vpc, storage, queues) ---

ecs_stack = EcsStack(
    app,
    "LighthouseEcs",
    env=env,
    vpc=vpc_stack.vpc,
    tasks_table=storage_stack.tasks_table,
    idempotency_table=storage_stack.idempotency_table,
    tech_cache_table=storage_stack.tech_cache_table,
    artifacts_bucket=storage_stack.artifacts_bucket,
    task_queue=queue_stack.task_queue,
    anthropic_api_key=storage_stack.anthropic_api_key,
    jira_api_token=storage_stack.jira_api_token,
    git_access_token=storage_stack.git_access_token,
    slack_webhook_url=storage_stack.slack_webhook_url,
)
ecs_stack.add_dependency(vpc_stack)
ecs_stack.add_dependency(storage_stack)
ecs_stack.add_dependency(queue_stack)

# --- Lambda stack (depends on storage) ---

lambda_stack = LambdaStack(
    app,
    "LighthouseLambda",
    env=env,
    tasks_table=storage_stack.tasks_table,
    slack_webhook_url=storage_stack.slack_webhook_url,
)
lambda_stack.add_dependency(storage_stack)

# --- EventBridge stack (depends on lambda) ---

eventbridge_stack = EventBridgeStack(
    app,
    "LighthouseEventBridge",
    env=env,
    crash_detector=lambda_stack.crash_detector,
)
eventbridge_stack.add_dependency(lambda_stack)

# --- Monitoring stack (depends on queues) ---

monitoring_stack = MonitoringStack(
    app,
    "LighthouseMonitoring",
    env=env,
    task_queue=queue_stack.task_queue,
    dead_letter_queue=queue_stack.dead_letter_queue,
)
monitoring_stack.add_dependency(queue_stack)

app.synth()
