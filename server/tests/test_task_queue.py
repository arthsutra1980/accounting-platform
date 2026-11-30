"""Plan 0007 Phase C — TaskQueue adapters, queue selection and worker dispatch.
RQ is faked: no Redis, no network, no database."""
from __future__ import annotations

import sys
import types

import pytest

from app import deps, worker
from app.adapters.task_queue.inline import InlineTaskQueue
from app.adapters.task_queue.registry import HandlerRegistry, UnknownJob
from app.adapters.task_queue.rq_queue import RqTaskQueue
from app.ports.task_queue import EXTRACT_DOCUMENT_JOB
from app.settings import Settings

PAYLOAD = {"document_id": "d", "org_id": "o", "company_id": "c",
           "storage_ref": "local:x"}


class _Retry:
    def __init__(self, max, interval):
        self.max, self.interval = max, interval


class _Queue:
    def __init__(self, name, connection):
        self.name, self.connection, self.calls = name, connection, []

    def enqueue(self, f, *args, **kwargs):
        self.calls.append((f, args, kwargs))


class _Worker:
    started = []

    def __init__(self, queues, connection):
        self.queues, self.connection = queues, connection

    def work(self, **kwargs):
        self.started.append((self, kwargs))


class _SimpleWorker(_Worker):
    pass


@pytest.fixture(autouse=True)
def fake_rq(monkeypatch):
    module = types.ModuleType("rq")
    module.Queue, module.Retry, module.Worker = _Queue, _Retry, _Worker
    module.SimpleWorker = _SimpleWorker
    monkeypatch.setitem(sys.modules, "rq", module)
    _Worker.started = []


@pytest.fixture()
def configure(monkeypatch):
    """Point deps at the given settings, ignoring .env / config.yaml values."""
    cached = (deps.get_task_queue, deps.get_queue_redis, deps.get_job_registry)

    def clear():
        for provider in cached:
            provider.cache_clear()

    def apply(**values):
        values = {"queue": "inline", "queue_redis_url": "", **values}
        settings = Settings(**values)
        monkeypatch.setattr(deps, "get_settings", lambda: settings)
        clear()

    clear()
    yield apply
    clear()


def test_inline_runs_the_handler_before_enqueue_returns():
    seen = []
    registry = HandlerRegistry()
    registry.register("dummy", seen.append)
    InlineTaskQueue(registry).enqueue("dummy", PAYLOAD)
    assert seen == [PAYLOAD]


def test_unregistered_job_raises():
    with pytest.raises(UnknownJob):
        InlineTaskQueue(HandlerRegistry()).enqueue("nope", PAYLOAD)


def test_rq_enqueue_passes_job_payload_retry_and_failure_ttl():
    queue = _Queue("extraction", connection=None)
    RqTaskQueue(queue).enqueue(EXTRACT_DOCUMENT_JOB, PAYLOAD)
    [(function, args, kwargs)] = queue.calls
    assert function == "app.worker.run_job"
    assert args == (EXTRACT_DOCUMENT_JOB, PAYLOAD)
    assert kwargs["retry"].max == 3
    assert len(kwargs["retry"].interval) == 3
    assert kwargs["failure_ttl"] > 0


def test_deps_default_to_inline(configure):
    assert Settings.model_fields["queue"].default == "inline"
    configure()
    assert isinstance(deps.get_task_queue(), InlineTaskQueue)


def test_deps_redis_uses_the_dedicated_queue_redis(configure):
    configure(queue="redis", queue_redis_url="redis://queue-host:6390/2",
              redis_url="redis://sessions-host:6379/0")
    task_queue = deps.get_task_queue()
    assert isinstance(task_queue, RqTaskQueue)
    connection = task_queue._queue.connection      # redis-py connects lazily
    assert connection.connection_pool.connection_kwargs["host"] == "queue-host"
    assert task_queue._queue.name == "extraction"


@pytest.mark.parametrize("values, error", [
    ({"queue": "redis"}, ValueError),
    ({"queue": "sqs"}, NotImplementedError),
])
def test_deps_reject_bad_queue_config(configure, values, error):
    configure(**values)
    with pytest.raises(error):
        deps.get_task_queue()


def test_worker_dispatches_by_job_name(configure):
    configure()
    seen = []
    deps.get_job_registry().register("dummy", seen.append)
    worker.run_job("dummy", PAYLOAD)
    assert seen == [PAYLOAD]


def test_worker_main_consumes_the_extraction_queue_with_scheduler(configure):
    configure(queue="redis", queue_redis_url="redis://queue-host:6390/2")
    worker.main()
    [(started, kwargs)] = _Worker.started
    assert [q.name for q in started.queues] == ["extraction"]
    assert started.connection is deps.get_queue_redis()
    assert kwargs == {"with_scheduler": True}


def test_worker_class_runs_jobs_in_process_on_macos():
    assert worker._worker_class("darwin") is _SimpleWorker


def test_worker_class_forks_on_linux():
    assert worker._worker_class("linux") is _Worker
