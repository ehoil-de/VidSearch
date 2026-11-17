"""python -m backend.worker.consumer [--once]"""

import argparse
import asyncio
import logging

from backend.db.database import engine
from backend.worker import job_state, jobs
from backend.worker.services import queue
from backend.worker.services.storage import MediaStorageError

logger = logging.getLogger(__name__)


async def renew(claim, receipt):
    while True:
        await asyncio.sleep(30)
        await job_state.heartbeat(claim)
        await queue.visibility(receipt)


async def handle(message):
    receipt = message["ReceiptHandle"]
    try:
        job_id = queue.parse_message(message["Body"])
    except queue.QueueError:
        logger.warning("지원하지 않는 메시지: DLQ 재전달 정책에 맡깁니다.")
        return "invalid"
    outcome, claim = await job_state.claim_job(job_id)
    if outcome in {"completed", "missing"}:
        await queue.acknowledge(receipt)
        return outcome
    if outcome != "claimed":
        await queue.visibility(receipt, job_state.RETRY_SECONDS)
        return outcome
    processing = asyncio.create_task(jobs.process(claim))
    renewal = asyncio.create_task(renew(claim, receipt))
    try:
        done, _ = await asyncio.wait({processing, renewal}, timeout=3 * 60 * 60, return_when=asyncio.FIRST_COMPLETED)
        if not done:
            raise TimeoutError("분석 제한 시간을 초과했습니다.")
        if renewal in done:
            await renewal
            raise job_state.LeaseLost("분석 실행권 갱신이 중단됐습니다.")
        await processing
    except (Exception, asyncio.CancelledError) as exc:
        processing.cancel()
        await asyncio.gather(processing, return_exceptions=True)
        message_text = str(exc) if isinstance(exc, (ValueError, MediaStorageError, TimeoutError)) else "영상 분석에 실패했습니다. Worker 상태를 확인하세요."
        try:
            state = await job_state.fail(claim, message_text)
        except job_state.LeaseLost:
            state = "lease_lost"
        logger.warning("분석 작업 %s: %s (%s)", claim.job_id, state, type(exc).__name__)
        if isinstance(exc, asyncio.CancelledError):
            raise
        await queue.visibility(receipt, job_state.RETRY_SECONDS)
        return state
    else:
        # 결과·완료 상태를 커밋한 다음에만 메시지를 삭제한다.
        await queue.acknowledge(receipt)
        return "completed"
    finally:
        renewal.cancel()
        await asyncio.gather(renewal, return_exceptions=True)


async def run(once=False):
    if not queue.queue_enabled():
        raise queue.QueueError("독립 Worker는 TASK_QUEUE=sqs 설정이 필요합니다.")
    try:
        while True:
            try:
                await job_state.publish_pending()
                for message in await queue.receive():
                    outcome = await handle(message)
                    logger.info("메시지 처리 결과: %s", outcome)
            except Exception as exc:
                logger.error("Worker 요청 실패: %s", type(exc).__name__)
                if once:
                    raise
                await asyncio.sleep(5)
            if once:
                return
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SQS 분석 작업을 처리합니다.")
    parser.add_argument("--once", action="store_true", help="대기 작업 전송 후 메시지 하나를 처리하고 종료")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(run(args.once))
    except KeyboardInterrupt:
        logger.info("Worker를 종료했습니다.")
