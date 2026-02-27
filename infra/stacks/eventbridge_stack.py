import aws_cdk as cdk
from constructs import Construct
from aws_cdk import (
    aws_events as events,
    aws_events_targets as targets,
    aws_lambda as lambda_,
)


class EventBridgeStack(cdk.Stack):
    """EventBridge rule to trigger crash-detector Lambda on ECS task stop events."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        crash_detector: lambda_.IFunction,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # Rule: ECS Task State Change → Crash Detector
        # -----------------------------------------------------------
        rule = events.Rule(
            self,
            "SandboxStoppedRule",
            rule_name="lighthouse-sandbox-stopped",
            event_pattern=events.EventPattern(
                source=["aws.ecs"],
                detail_type=["ECS Task State Change"],
                detail={
                    "lastStatus": ["STOPPED"],
                    "group": [{"prefix": "family:lighthouse-sandbox"}],
                },
            ),
        )

        rule.add_target(targets.LambdaFunction(crash_detector))

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(self, "RuleName", value=rule.rule_name)
