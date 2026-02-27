import aws_cdk as cdk
from constructs import Construct
from aws_cdk import aws_sqs as sqs


class QueueStack(cdk.Stack):
    """SQS FIFO queue with dead-letter queue for Lighthouse tasks."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # -----------------------------------------------------------
        # Dead-letter queue
        # -----------------------------------------------------------
        self.dead_letter_queue = sqs.Queue(
            self,
            "TaskDLQ",
            queue_name="lighthouse-task-dlq.fifo",
            fifo=True,
            retention_period=cdk.Duration.days(14),
        )

        # -----------------------------------------------------------
        # Main FIFO queue
        # -----------------------------------------------------------
        self.task_queue = sqs.Queue(
            self,
            "TaskQueue",
            queue_name="lighthouse-task-queue.fifo",
            fifo=True,
            content_based_deduplication=True,
            visibility_timeout=cdk.Duration.seconds(900),
            retention_period=cdk.Duration.days(14),
            dead_letter_queue=sqs.DeadLetterQueue(
                max_receive_count=3,
                queue=self.dead_letter_queue,
            ),
        )

        # -----------------------------------------------------------
        # Outputs
        # -----------------------------------------------------------
        cdk.CfnOutput(self, "TaskQueueUrl", value=self.task_queue.queue_url)
        cdk.CfnOutput(self, "TaskQueueArn", value=self.task_queue.queue_arn)
        cdk.CfnOutput(self, "DLQUrl", value=self.dead_letter_queue.queue_url)
