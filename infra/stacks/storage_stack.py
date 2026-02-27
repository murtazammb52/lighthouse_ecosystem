import aws_cdk as cdk
from constructs import Construct
from aws_cdk import (
    aws_dynamodb as dynamodb,
    aws_s3 as s3,
    aws_secretsmanager as secretsmanager,
)


class StorageStack(cdk.Stack):
    """DynamoDB tables, S3 artifacts bucket, and Secrets Manager secrets."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # DynamoDB: lighthouse-tasks
        # -----------------------------------------------------------
        self.tasks_table = dynamodb.Table(
            self,
            "TasksTable",
            table_name="lighthouse-tasks",
            partition_key=dynamodb.Attribute(
                name="correlationId", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        self.tasks_table.add_global_secondary_index(
            index_name="status-index",
            partition_key=dynamodb.Attribute(
                name="status", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="queuedAt", type=dynamodb.AttributeType.STRING
            ),
        )

        self.tasks_table.add_global_secondary_index(
            index_name="repo-index",
            partition_key=dynamodb.Attribute(
                name="repository", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="queuedAt", type=dynamodb.AttributeType.STRING
            ),
        )

        # -----------------------------------------------------------
        # DynamoDB: lighthouse-idempotency
        # -----------------------------------------------------------
        self.idempotency_table = dynamodb.Table(
            self,
            "IdempotencyTable",
            table_name="lighthouse-idempotency",
            partition_key=dynamodb.Attribute(
                name="idempotencyKey", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiresAt",
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        # -----------------------------------------------------------
        # DynamoDB: lighthouse-tech-cache
        # -----------------------------------------------------------
        self.tech_cache_table = dynamodb.Table(
            self,
            "TechCacheTable",
            table_name="lighthouse-tech-cache",
            partition_key=dynamodb.Attribute(
                name="repoKey", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiresAt",
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        # -----------------------------------------------------------
        # S3: lighthouse-artifacts
        # -----------------------------------------------------------
        self.artifacts_bucket = s3.Bucket(
            self,
            "ArtifactsBucket",
            bucket_name=f"lighthouse-artifacts-{cdk.Aws.ACCOUNT_ID}",
            versioned=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            lifecycle_rules=[
                s3.LifecycleRule(
                    transitions=[
                        s3.Transition(
                            storage_class=s3.StorageClass.INFREQUENT_ACCESS,
                            transition_after=cdk.Duration.days(30),
                        ),
                    ],
                    expiration=cdk.Duration.days(90),
                ),
            ],
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # -----------------------------------------------------------
        # Secrets Manager — placeholder secrets
        # -----------------------------------------------------------
        self.anthropic_api_key = secretsmanager.Secret(
            self,
            "AnthropicApiKey",
            secret_name="lighthouse/anthropic-api-key",
            secret_string_value=cdk.SecretValue.unsafe_plain_text("CHANGE_ME"),
        )

        self.jira_api_token = secretsmanager.Secret(
            self,
            "JiraApiToken",
            secret_name="lighthouse/jira-api-token",
            secret_string_value=cdk.SecretValue.unsafe_plain_text("CHANGE_ME"),
        )

        self.git_access_token = secretsmanager.Secret(
            self,
            "GitAccessToken",
            secret_name="lighthouse/git-access-token",
            secret_string_value=cdk.SecretValue.unsafe_plain_text("CHANGE_ME"),
        )

        self.slack_webhook_url = secretsmanager.Secret(
            self,
            "SlackWebhookUrl",
            secret_name="lighthouse/slack-webhook-url",
            secret_string_value=cdk.SecretValue.unsafe_plain_text("CHANGE_ME"),
        )

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(self, "TasksTableName", value=self.tasks_table.table_name)
        cdk.CfnOutput(
            self, "IdempotencyTableName", value=self.idempotency_table.table_name
        )
        cdk.CfnOutput(
            self, "TechCacheTableName", value=self.tech_cache_table.table_name
        )
        cdk.CfnOutput(
            self, "ArtifactsBucketName", value=self.artifacts_bucket.bucket_name
        )
