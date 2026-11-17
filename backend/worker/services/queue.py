import asyncio
import json
import os
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from backend.worker.services.storage import MediaStorageError, storage_enabled


class QueueError(RuntimeError):
    pass


def queue_enabled():
    mode = os.getenv("TASK_QUEUE", "background").strip().lower()
    if mode not in {"background", "sqs"}:
        raise QueueError("TASK_QUEUE는 background 또는 sqs여야 합니다.")
    if mode == "sqs":
        try:
            ready = storage_enabled() and bool(os.getenv("S3_BUCKET", "").strip()) and bool(os.getenv("SQS_QUEUE_URL", "").strip())
        except MediaStorageError as exc:
            raise QueueError(str(exc)) from exc
        if not ready:
            raise QueueError("SQS 처리에는 MEDIA_STORAGE=s3, S3_BUCKET, SQS_QUEUE_URL 설정이 필요합니다.")
    return mode == "sqs"


def sqs_client():
    return boto3.Session(profile_name=os.getenv("AWS_PROFILE") or None).client(
        "sqs", region_name=os.getenv("AWS_REGION", "ap-southeast-2"),
        config=Config(connect_timeout=10, read_timeout=30, retries={"mode": "standard", "max_attempts": 3}),
    )


def message_body(job_id):
    return json.dumps({"version": 1, "job_id": str(uuid.UUID(str(job_id)))})


def parse_message(body):
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or set(payload) != {"version", "job_id"} or type(payload["version"]) is not int or payload["version"] != 1:
            raise ValueError()
        return uuid.UUID(payload["job_id"])
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise QueueError("지원하지 않는 분석 작업 메시지입니다.") from exc


async def request(operation, **kwargs):
    def invoke():
        return getattr(sqs_client(), operation)(QueueUrl=os.environ["SQS_QUEUE_URL"], **kwargs)
    try:
        return await asyncio.to_thread(invoke)
    except (BotoCoreError, ClientError, OSError) as exc:
        raise QueueError("SQS 요청에 실패했습니다. AWS 인증·큐 권한·네트워크를 확인하세요.") from exc


async def send(job_id):
    return await request("send_message", MessageBody=message_body(job_id))


async def receive(wait_seconds=20):
    result = await request("receive_message", MaxNumberOfMessages=1, WaitTimeSeconds=wait_seconds, VisibilityTimeout=180)
    return result.get("Messages", [])


async def acknowledge(receipt):
    await request("delete_message", ReceiptHandle=receipt)


async def visibility(receipt, seconds=180):
    await request("change_message_visibility", ReceiptHandle=receipt, VisibilityTimeout=seconds)
