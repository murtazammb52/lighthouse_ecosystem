import aws_cdk as cdk
from constructs import Construct
from aws_cdk import (
    aws_lambda as lambda_,
    aws_dynamodb as dynamodb,
    aws_secretsmanager as secretsmanager,
)


class LambdaStack(cdk.Stack):
    """Lambda function for detecting sandbox crashes."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        tasks_table: dynamodb.ITable,
        slack_webhook_url: secretsmanager.ISecret,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # Crash Detector Lambda
        # -----------------------------------------------------------
        self.crash_detector = lambda_.Function(
            self,
            "CrashDetector",
            function_name="lighthouse-crash-detector",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=lambda_.Code.from_asset("crash-detector"),
            memory_size=128,
            timeout=cdk.Duration.seconds(30),
            environment={
                "DYNAMODB_TABLE": tasks_table.table_name,
                "SLACK_WEBHOOK_URL": slack_webhook_url.secret_value.unsafe_unwrap(),
            },
        )

        tasks_table.grant_read_write_data(self.crash_detector)

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(
            self,
            "CrashDetectorArn",
            value=self.crash_detector.function_arn,
        )
