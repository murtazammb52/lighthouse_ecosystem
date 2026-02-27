import aws_cdk as cdk
from constructs import Construct
from aws_cdk import (
    aws_cloudwatch as cloudwatch,
    aws_sns as sns,
    aws_cloudwatch_actions as cw_actions,
    aws_sqs as sqs,
)


class MonitoringStack(cdk.Stack):
    """CloudWatch dashboard, SNS alerts topic, and alarms for queue metrics."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        task_queue: sqs.IQueue,
        dead_letter_queue: sqs.IQueue,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # SNS Alerts Topic
        # -----------------------------------------------------------
        self.alerts_topic = sns.Topic(
            self,
            "AlertsTopic",
            topic_name="lighthouse-alerts",
        )

        # -----------------------------------------------------------
        # Alarm: Queue depth > 50
        # -----------------------------------------------------------
        queue_depth_metric = task_queue.metric_approximate_number_of_messages_visible(
            period=cdk.Duration.minutes(1),
            statistic="Maximum",
        )

        queue_depth_alarm = cloudwatch.Alarm(
            self,
            "QueueDepthAlarm",
            alarm_name="lighthouse-queue-depth-high",
            metric=queue_depth_metric,
            threshold=50,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
            alarm_description="Lighthouse task queue depth exceeds 50 messages",
        )
        queue_depth_alarm.add_alarm_action(
            cw_actions.SnsAction(self.alerts_topic)
        )

        # -----------------------------------------------------------
        # Alarm: DLQ > 0
        # -----------------------------------------------------------
        dlq_depth_metric = dead_letter_queue.metric_approximate_number_of_messages_visible(
            period=cdk.Duration.minutes(1),
            statistic="Maximum",
        )

        dlq_alarm = cloudwatch.Alarm(
            self,
            "DlqAlarm",
            alarm_name="lighthouse-dlq-not-empty",
            metric=dlq_depth_metric,
            threshold=0,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
            alarm_description="Lighthouse dead-letter queue has messages — tasks are failing",
        )
        dlq_alarm.add_alarm_action(cw_actions.SnsAction(self.alerts_topic))

        # -----------------------------------------------------------
        # Dashboard
        # -----------------------------------------------------------
        dashboard = cloudwatch.Dashboard(
            self,
            "LighthouseDashboard",
            dashboard_name="lighthouse-dashboard",
        )

        dashboard.add_widgets(
            cloudwatch.GraphWidget(
                title="Task Queue — Visible Messages",
                left=[queue_depth_metric],
                width=12,
            ),
            cloudwatch.GraphWidget(
                title="Task Queue — Messages Sent / Received",
                left=[
                    task_queue.metric_number_of_messages_sent(
                        period=cdk.Duration.minutes(5),
                        statistic="Sum",
                    ),
                    task_queue.metric_number_of_messages_received(
                        period=cdk.Duration.minutes(5),
                        statistic="Sum",
                    ),
                ],
                width=12,
            ),
        )

        dashboard.add_widgets(
            cloudwatch.GraphWidget(
                title="Dead Letter Queue — Visible Messages",
                left=[dlq_depth_metric],
                width=12,
            ),
            cloudwatch.SingleValueWidget(
                title="DLQ Message Count",
                metrics=[dlq_depth_metric],
                width=12,
            ),
        )

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(
            self, "AlertsTopicArn", value=self.alerts_topic.topic_arn
        )
        cdk.CfnOutput(
            self, "DashboardName", value=dashboard.dashboard_name
        )
