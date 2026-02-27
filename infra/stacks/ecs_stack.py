import aws_cdk as cdk
from constructs import Construct
from aws_cdk import (
    aws_ec2 as ec2,
    aws_ecr as ecr,
    aws_ecs as ecs,
    aws_iam as iam,
    aws_logs as logs,
    aws_elasticloadbalancingv2 as elbv2,
    aws_dynamodb as dynamodb,
    aws_s3 as s3,
    aws_sqs as sqs,
    aws_secretsmanager as secretsmanager,
)


class EcsStack(cdk.Stack):
    """ECS Fargate cluster, ECR repos, security groups, services, and task definitions."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        vpc: ec2.IVpc,
        tasks_table: dynamodb.ITable,
        idempotency_table: dynamodb.ITable,
        tech_cache_table: dynamodb.ITable,
        artifacts_bucket: s3.IBucket,
        task_queue: sqs.IQueue,
        anthropic_api_key: secretsmanager.ISecret,
        jira_api_token: secretsmanager.ISecret,
        git_access_token: secretsmanager.ISecret,
        slack_webhook_url: secretsmanager.ISecret,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # ECS Cluster
        # -----------------------------------------------------------
        self.cluster = ecs.Cluster(
            self,
            "LighthouseCluster",
            cluster_name="lighthouse",
            vpc=vpc,
            container_insights_v2=ecs.ContainerInsights.ENABLED,
        )

        # -----------------------------------------------------------
        # ECR Repositories
        # -----------------------------------------------------------
        repo_names = [
            "watcher-service",
            "sandbox-manager",
            "sandbox-base",
            "sandbox-java21",
            "sandbox-java17",
            "sandbox-python",
            "sandbox-node",
        ]
        self.ecr_repos: dict[str, ecr.Repository] = {}
        for name in repo_names:
            self.ecr_repos[name] = ecr.Repository(
                self,
                f"Ecr-{name}",
                repository_name=f"lighthouse/{name}",
                removal_policy=cdk.RemovalPolicy.DESTROY,
                empty_on_delete=True,
            )

        # -----------------------------------------------------------
        # Security Groups
        # -----------------------------------------------------------
        alb_sg = ec2.SecurityGroup(
            self, "AlbSg", vpc=vpc, description="ALB security group"
        )
        alb_sg.add_ingress_rule(
            ec2.Peer.any_ipv4(), ec2.Port.tcp(80), "HTTP from anywhere"
        )
        alb_sg.add_ingress_rule(
            ec2.Peer.any_ipv4(), ec2.Port.tcp(443), "HTTPS from anywhere"
        )

        watcher_sg = ec2.SecurityGroup(
            self, "WatcherSg", vpc=vpc, description="Watcher service security group"
        )
        watcher_sg.add_ingress_rule(
            alb_sg, ec2.Port.tcp(3000), "Traffic from ALB only"
        )

        manager_sg = ec2.SecurityGroup(
            self,
            "ManagerSg",
            vpc=vpc,
            description="Sandbox manager security group",
            allow_all_outbound=True,
        )

        self.sandbox_sg = ec2.SecurityGroup(
            self,
            "SandboxSg",
            vpc=vpc,
            description="Sandbox tasks security group",
            allow_all_outbound=True,
        )

        # -----------------------------------------------------------
        # Watcher Service
        # -----------------------------------------------------------
        watcher_task_role = iam.Role(
            self,
            "WatcherTaskRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        tasks_table.grant_read_write_data(watcher_task_role)
        idempotency_table.grant_read_write_data(watcher_task_role)
        task_queue.grant_send_messages(watcher_task_role)

        watcher_task_def = ecs.FargateTaskDefinition(
            self,
            "WatcherTaskDef",
            family="lighthouse-watcher",
            cpu=512,
            memory_limit_mib=1024,
            task_role=watcher_task_role,
        )

        watcher_container = watcher_task_def.add_container(
            "watcher",
            image=ecs.ContainerImage.from_ecr_repository(
                self.ecr_repos["watcher-service"]
            ),
            logging=ecs.LogDrivers.aws_logs(
                stream_prefix="watcher",
                log_group=logs.LogGroup(
                    self,
                    "WatcherLogGroup",
                    log_group_name="/ecs/lighthouse-watcher",
                    retention=logs.RetentionDays.TWO_WEEKS,
                    removal_policy=cdk.RemovalPolicy.DESTROY,
                ),
            ),
            environment={
                "SQS_QUEUE_URL": task_queue.queue_url,
                "DYNAMODB_TASKS_TABLE": tasks_table.table_name,
                "DYNAMODB_IDEMPOTENCY_TABLE": idempotency_table.table_name,
            },
        )
        watcher_container.add_port_mappings(
            ecs.PortMapping(container_port=3000, protocol=ecs.Protocol.TCP)
        )

        watcher_service = ecs.FargateService(
            self,
            "WatcherService",
            service_name="lighthouse-watcher",
            cluster=self.cluster,
            task_definition=watcher_task_def,
            desired_count=1,
            security_groups=[watcher_sg],
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
            ),
        )

        # ALB for watcher
        alb = elbv2.ApplicationLoadBalancer(
            self,
            "WatcherAlb",
            load_balancer_name="lighthouse-alb",
            vpc=vpc,
            internet_facing=True,
            security_group=alb_sg,
        )

        listener = alb.add_listener("HttpListener", port=80)
        listener.add_targets(
            "WatcherTarget",
            port=3000,
            targets=[watcher_service],
            health_check=elbv2.HealthCheck(
                path="/health",
                interval=cdk.Duration.seconds(30),
                healthy_threshold_count=2,
                unhealthy_threshold_count=3,
            ),
        )

        # -----------------------------------------------------------
        # Sandbox Manager
        # -----------------------------------------------------------
        private_subnet_ids = ",".join(
            [s.subnet_id for s in vpc.private_subnets]
        )

        manager_task_role = iam.Role(
            self,
            "ManagerTaskRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        task_queue.grant_consume_messages(manager_task_role)
        tasks_table.grant_read_write_data(manager_task_role)
        tech_cache_table.grant_read_write_data(manager_task_role)

        # ECS RunTask permission
        manager_task_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "ecs:RunTask",
                    "ecs:DescribeTasks",
                    "ecs:StopTask",
                ],
                resources=["*"],
            )
        )
        # IAM PassRole for task execution/task roles used by sandbox tasks
        manager_task_role.add_to_policy(
            iam.PolicyStatement(
                actions=["iam:PassRole"],
                resources=["*"],
                conditions={
                    "StringLike": {
                        "iam:PassedToService": "ecs-tasks.amazonaws.com"
                    }
                },
            )
        )
        # ECR pull
        manager_task_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "ecr:GetDownloadUrlForLayer",
                    "ecr:BatchGetImage",
                    "ecr:GetAuthorizationToken",
                ],
                resources=["*"],
            )
        )
        # Secrets read
        anthropic_api_key.grant_read(manager_task_role)
        jira_api_token.grant_read(manager_task_role)
        git_access_token.grant_read(manager_task_role)
        slack_webhook_url.grant_read(manager_task_role)

        manager_task_def = ecs.FargateTaskDefinition(
            self,
            "ManagerTaskDef",
            family="lighthouse-sandbox-manager",
            cpu=256,
            memory_limit_mib=512,
            task_role=manager_task_role,
        )

        manager_task_def.add_container(
            "manager",
            image=ecs.ContainerImage.from_ecr_repository(
                self.ecr_repos["sandbox-manager"]
            ),
            logging=ecs.LogDrivers.aws_logs(
                stream_prefix="manager",
                log_group=logs.LogGroup(
                    self,
                    "ManagerLogGroup",
                    log_group_name="/ecs/lighthouse-sandbox-manager",
                    retention=logs.RetentionDays.TWO_WEEKS,
                    removal_policy=cdk.RemovalPolicy.DESTROY,
                ),
            ),
            environment={
                "SQS_QUEUE_URL": task_queue.queue_url,
                "ECS_CLUSTER_ARN": self.cluster.cluster_arn,
                "DYNAMODB_TASKS_TABLE": tasks_table.table_name,
                "DYNAMODB_TECH_CACHE_TABLE": tech_cache_table.table_name,
                "SANDBOX_SUBNETS": private_subnet_ids,
                "SANDBOX_SECURITY_GROUP": self.sandbox_sg.security_group_id,
                "LIGHTHOUSE_ARTIFACTS_BUCKET": artifacts_bucket.bucket_name,
            },
        )

        ecs.FargateService(
            self,
            "ManagerService",
            service_name="lighthouse-sandbox-manager",
            cluster=self.cluster,
            task_definition=manager_task_def,
            desired_count=1,
            security_groups=[manager_sg],
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
            ),
        )

        # -----------------------------------------------------------
        # Sandbox Task Definitions (5 variants)
        # -----------------------------------------------------------
        sandbox_task_role = iam.Role(
            self,
            "SandboxTaskRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        tasks_table.grant_read_write_data(sandbox_task_role)
        artifacts_bucket.grant_read_write(sandbox_task_role)

        sandbox_execution_role = iam.Role(
            self,
            "SandboxExecutionRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name(
                    "service-role/AmazonECSTaskExecutionRolePolicy"
                ),
            ],
        )
        # Execution role needs to pull secrets
        anthropic_api_key.grant_read(sandbox_execution_role)
        jira_api_token.grant_read(sandbox_execution_role)
        git_access_token.grant_read(sandbox_execution_role)
        slack_webhook_url.grant_read(sandbox_execution_role)

        sandbox_variants = {
            "default": "sandbox-base",
            "java-21": "sandbox-java21",
            "java-17": "sandbox-java17",
            "python": "sandbox-python",
            "node": "sandbox-node",
        }

        self.sandbox_task_defs: dict[str, ecs.FargateTaskDefinition] = {}

        for variant, repo_key in sandbox_variants.items():
            task_def = ecs.FargateTaskDefinition(
                self,
                f"SandboxTaskDef-{variant}",
                family=f"lighthouse-sandbox-{variant}",
                cpu=2048,
                memory_limit_mib=4096,
                task_role=sandbox_task_role,
                execution_role=sandbox_execution_role,
            )

            task_def.add_container(
                "sandbox",
                image=ecs.ContainerImage.from_ecr_repository(
                    self.ecr_repos[repo_key]
                ),
                logging=ecs.LogDrivers.aws_logs(
                    stream_prefix=f"sandbox-{variant}",
                    log_group=logs.LogGroup(
                        self,
                        f"SandboxLogGroup-{variant}",
                        log_group_name=f"/ecs/lighthouse-sandbox-{variant}",
                        retention=logs.RetentionDays.TWO_WEEKS,
                        removal_policy=cdk.RemovalPolicy.DESTROY,
                    ),
                ),
                environment={
                    "AWS_REGION": cdk.Aws.REGION,
                    "LIGHTHOUSE_ARTIFACTS_BUCKET": artifacts_bucket.bucket_name,
                },
                secrets={
                    "ANTHROPIC_API_KEY": ecs.Secret.from_secrets_manager(
                        anthropic_api_key
                    ),
                    "JIRA_API_TOKEN": ecs.Secret.from_secrets_manager(
                        jira_api_token
                    ),
                    "GIT_TOKEN": ecs.Secret.from_secrets_manager(
                        git_access_token
                    ),
                    "SLACK_WEBHOOK_URL": ecs.Secret.from_secrets_manager(
                        slack_webhook_url
                    ),
                },
            )

            self.sandbox_task_defs[variant] = task_def

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(
            self, "ClusterArn", value=self.cluster.cluster_arn
        )
        cdk.CfnOutput(
            self,
            "AlbDnsName",
            value=alb.load_balancer_dns_name,
        )
        cdk.CfnOutput(
            self,
            "SandboxSecurityGroupId",
            value=self.sandbox_sg.security_group_id,
        )
