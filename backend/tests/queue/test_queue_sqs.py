import boto3
import pytest
from moto import mock_aws

from offerkavach.config import get_settings
from offerkavach.contracts.domain import Job, JobType
from offerkavach.queue import factory
from offerkavach.queue.memory import MemoryQueue
from offerkavach.queue.sqs import VISIBILITY_TIMEOUT_SECONDS, SqsQueue, SqsReceivedJob

REGION = "ap-south-1"


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.delenv("AWS_ENDPOINT_URL_SQS", raising=False)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        yield


@pytest.fixture
def client(aws):
    return boto3.client("sqs", region_name=REGION)


@pytest.fixture
def queue_url(client):
    return client.create_queue(QueueName="jobs")["QueueUrl"]


def _job(key="k1"):
    return Job(type=JobType.INVESTIGATE, idempotency_key=key, payload={"company_id": "c1"})


def test_roundtrip_and_ack(client, queue_url):
    queue = SqsQueue(queue_url, region=REGION)
    queue.enqueue(_job())

    [received] = queue.receive(wait_seconds=0)
    assert received.job == _job()
    assert isinstance(received, SqsReceivedJob)
    assert received.receive_count == 1

    # In flight: hidden from other receivers for the visibility timeout.
    assert queue.receive(wait_seconds=0) == []
    queue.ack(received.receipt)
    attrs = client.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["All"])["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == "0"
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == "0"


def test_nack_makes_the_job_visible_again_and_counts_the_delivery(queue_url):
    queue = SqsQueue(queue_url, region=REGION, nack_delay=0)
    queue.enqueue(_job())
    [first] = queue.receive(wait_seconds=0)
    queue.nack(first.receipt)

    [second] = queue.receive(wait_seconds=0)
    assert second.job.idempotency_key == "k1"
    assert second.receive_count == 2
    queue.ack(second.receipt)
    assert queue.receive(wait_seconds=0) == []


def test_receive_uses_long_polling_and_the_long_visibility_timeout(queue_url):
    calls = []

    class Spy:
        def __init__(self, inner):
            self._inner = inner

        def receive_message(self, **kwargs):
            calls.append(kwargs)
            return self._inner.receive_message(**{**kwargs, "WaitTimeSeconds": 0})

        def __getattr__(self, name):
            return getattr(self._inner, name)

    queue = SqsQueue(queue_url, client=Spy(boto3.client("sqs", region_name=REGION)))
    queue.receive(max_jobs=50, wait_seconds=60)
    [call] = calls
    assert call["WaitTimeSeconds"] == 20  # the SQS maximum
    assert call["MaxNumberOfMessages"] == 10
    assert call["VisibilityTimeout"] == VISIBILITY_TIMEOUT_SECONDS == 900


def test_max_jobs(queue_url):
    queue = SqsQueue(queue_url, region=REGION)
    for i in range(3):
        queue.enqueue(_job(f"k{i}"))
    received = queue.receive(max_jobs=3, wait_seconds=0)
    assert sorted(r.job.idempotency_key for r in received) == ["k0", "k1", "k2"]


def test_unparseable_message_is_skipped_and_left_for_the_dead_letter_queue(client, queue_url):
    client.send_message(QueueUrl=queue_url, MessageBody="not json")
    client.send_message(QueueUrl=queue_url, MessageBody='{"type": "nope", "idempotency_key": "x"}')
    queue = SqsQueue(queue_url, region=REGION)
    queue.enqueue(_job())

    received = queue.receive(max_jobs=10, wait_seconds=0)
    assert [r.job.idempotency_key for r in received] == ["k1"]
    attrs = client.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["All"])["Attributes"]
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == "3"  # not deleted


def test_queue_url_is_required():
    with pytest.raises(ValueError):
        SqsQueue("")


def test_factory_selects_backend(aws, queue_url, monkeypatch):
    monkeypatch.setenv("QUEUE_BACKEND", "sqs")
    monkeypatch.setenv("SQS_QUEUE_URL", queue_url)
    monkeypatch.setenv("AWS_REGION", REGION)
    get_settings.cache_clear()
    factory.get_queue.cache_clear()
    try:
        queue = factory.get_queue()
        assert isinstance(queue, SqsQueue)
        queue.enqueue(_job())
        assert len(queue.receive(wait_seconds=0)) == 1

        monkeypatch.setenv("QUEUE_BACKEND", "memory")
        get_settings.cache_clear()
        factory.get_queue.cache_clear()
        assert isinstance(factory.get_queue(), MemoryQueue)
    finally:
        get_settings.cache_clear()
        factory.get_queue.cache_clear()


def test_memory_queue_behaviour_is_unchanged():
    queue = MemoryQueue()
    queue.enqueue(_job())
    [received] = queue.receive()
    assert len(queue) == 0
    queue.nack(received.receipt)
    assert len(queue) == 1
    [again] = queue.receive()
    queue.ack(again.receipt)
    assert queue.receive() == []


def test_missing_receive_count_is_reported_as_unknown():
    class Client:
        def receive_message(self, **kwargs):
            return {"Messages": [{"Body": _job().model_dump_json(), "ReceiptHandle": "r1"}]}

    [received] = SqsQueue("https://sqs.example/q", client=Client()).receive(wait_seconds=0)
    assert received.receive_count is None
    assert received.receipt == "r1"
