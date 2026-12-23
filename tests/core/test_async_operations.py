from __future__ import annotations

import asyncio
from importlib import metadata
from typing import TYPE_CHECKING, Any

import pytest

from nornir.core.exceptions import (
    OperationAlreadyRegisteredError,
    OperationEntryPointError,
    OperationError,
    OperationNotRegisteredError,
    RunnerCapabilityError,
    RunnerNotAsyncError,
    SyncTaskOnAsyncRunError,
)
from nornir.core.operations import OPERATION_TASKS_GROUP, OperationRegistry
from nornir.core.task import PartialResult, Result
from nornir.plugins.runners import AsyncioRunner, SerialRunner, ThreadedRunner
from tests.core.operations_helpers import (
    DualModeTasks,
    GetConfig,
    GetConfigInput,
    GetConfigOutput,
    aeos_get_config,
    aios_get_config,
    junos_get_config,
    make_nornir,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Coroutine

    from nornir.core.inventory import Host
    from nornir.core.task import Task

pytestmark = pytest.mark.usefixtures("operation_registry")


def run(coro: Coroutine[Any, Any, None]) -> None:
    asyncio.run(coro)


def register_async() -> None:
    for platform, task in (("ios", aios_get_config), ("eos", aeos_get_config)):
        OperationRegistry.register(
            operation="get_config", platform=platform, connection="napalm", task=task
        )


def test_arun_operation_yields_typed_results() -> None:
    register_async()

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios", "r2": "eos"})
        stream = nr.arun_operation(
            GetConfig, GetConfigInput(retrieve="startup"), connection="napalm"
        )
        configs = {}
        async for res in stream.results():
            assert res.host is not None
            configs[res.host.name] = res.result.config
        assert configs == {"r1": "ios startup r1", "r2": "eos startup r2"}
        assert not (await stream.result()).failed

    run(scenario())


@pytest.mark.parametrize(
    ("kinds", "expected_error"),
    [
        (("sync", "async"), None),
        (("async", "sync"), None),
        (("sync",), SyncTaskOnAsyncRunError),
        (("async",), None),
        ((), OperationNotRegisteredError),
    ],
)
def test_arun_operation_selects_by_mode(
    kinds: tuple[str, ...], expected_error: type[Exception] | None
) -> None:
    tasks = DualModeTasks()
    for kind in kinds:
        GetConfig.register(
            platform="eos",
            connection="scrapli",
            task=tasks.sync if kind == "sync" else tasks.async_,
        )

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "eos"}, "scrapli")
        result = await nr.arun_operation(GetConfig, GetConfigInput(retrieve="startup")).result()

        assert tasks.sync_hosts == []
        if expected_error is None:
            assert not result.failed
            assert result["r1"].result == GetConfigOutput(config="async startup r1")
            assert tasks.async_hosts == ["r1"]
        else:
            assert result["r1"].failed
            assert isinstance(result["r1"].exception, expected_error)
            assert tasks.async_hosts == []

    run(scenario())


def test_asubmit_operation_returns_a_handle() -> None:
    register_async()

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios", "r2": "eos"})
        handle = await nr.asubmit_operation(GetConfig, connection="napalm")
        configs = {res.host.name: res.result.config async for res in handle.results() if res.host}
        assert configs == {"r1": "ios running r1", "r2": "eos running r2"}
        assert not (await handle.result()).failed

    run(scenario())


def test_asubmit_operation_keeps_a_healthy_dual_registration_running() -> None:
    tasks = DualModeTasks()
    for platform in ("eos", "junos"):
        GetConfig.register(platform=platform, connection="scrapli", task=tasks.sync)
    GetConfig.register(platform="eos", connection="scrapli", task=tasks.async_)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "eos", "r2": "junos"}, "scrapli")
        handle = await nr.asubmit_operation(GetConfig)
        results = {res.host.name: res async for res in handle.results() if res.host}
        assert set(results) == {"r1", "r2"}
        assert results["r1"].result == GetConfigOutput(config="async running r1")
        assert isinstance(results["r2"].exception, SyncTaskOnAsyncRunError)
        assert (await handle.result()).failed_hosts.keys() == {"r2"}
        assert tasks.sync_hosts == []
        assert tasks.async_hosts == ["r1"]

    run(scenario())


def test_async_stream_yields_partial_results() -> None:
    async def progress(task: Task, params: GetConfigInput) -> AsyncGenerator[Any, None]:
        yield PartialResult(task.host, "fetching")
        await asyncio.sleep(0)
        yield Result(task.host, result=GetConfigOutput(config="ios"))

    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=progress
    )

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        events = [e async for e in nr.arun_operation(GetConfig, connection="napalm")]
        assert [type(e).__name__ for e in events] == ["PartialResult", "Result"]

    run(scenario())


def test_async_stream_selects_the_async_generator_from_a_pair() -> None:
    tasks = DualModeTasks()

    async def progress(
        task: Task, params: GetConfigInput
    ) -> AsyncGenerator[PartialResult | Result[GetConfigOutput], None]:
        yield PartialResult(task.host, "fetching")
        yield Result(task.host, result=await tasks.async_(task, params))

    GetConfig.register(platform="eos", connection="scrapli", task=progress)
    GetConfig.register(platform="eos", connection="scrapli", task=tasks.sync)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "eos"}, "scrapli")
        stream = nr.arun_operation(GetConfig)
        events = [event async for event in stream]
        assert len(events) == 2
        assert isinstance(events[0], PartialResult)
        assert isinstance(events[1], Result)
        assert events[1].result == GetConfigOutput(config="async running r1")
        assert not (await stream.result()).failed
        assert tasks.sync_hosts == []
        assert tasks.async_hosts == ["r1"]

    run(scenario())


def test_leaving_async_results_early_cancels_the_run() -> None:
    async def slow(task: Task, params: GetConfigInput) -> GetConfigOutput:
        if task.host.name != "r1":
            for _ in range(100):
                task.checkpoint()
                await asyncio.sleep(0.01)
        return GetConfigOutput(config=task.host.name)

    for platform in ("ios", "eos"):
        OperationRegistry.register(
            operation="get_config", platform=platform, connection="napalm", task=slow
        )

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios", "r2": "eos"})
        stream = nr.arun_operation(GetConfig, connection="napalm")
        results = stream.results()
        async for _ in results:
            break
        await results.aclose()
        result = await stream.result()
        assert result["r2"].failed

    run(scenario())


def test_synchronous_task_on_an_asynchronous_run_fails_the_host() -> None:
    register_async()
    OperationRegistry.register(
        operation="get_config", platform="junos", connection="napalm", task=junos_get_config
    )

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner())
        result = await nr.arun_operation(GetConfig, connection="napalm").result()
        assert result["r1"][0].exception is None
        assert result["r2"][0].exception is None
        error = result["r3"][0].exception
        assert isinstance(error, SyncTaskOnAsyncRunError)
        assert str(error).startswith(
            "Task 'junos_get_config' (selected for operation 'get_config' on host 'r3') is "
            "synchronous and cannot run asynchronously."
        )

    run(scenario())


@pytest.mark.parametrize(
    ("sync_tasks", "async_tasks", "expected_error"),
    [
        (
            ("eos_get_config", "junos_get_config"),
            ("aios_get_config", "aeos_get_config"),
            OperationAlreadyRegisteredError,
        ),
        (("aios_get_config",), ("junos_get_config",), OperationEntryPointError),
        (("missing_task",), ("missing_task",), OperationEntryPointError),
    ],
    ids=["conflict", "mislabeled", "import-error"],
)
def test_arun_operation_isolates_discovery_failures_by_kind_and_host(
    monkeypatch: pytest.MonkeyPatch,
    sync_tasks: tuple[str, ...],
    async_tasks: tuple[str, ...],
    expected_error: type[OperationError],
) -> None:
    declarations = {
        "get_config.eos.scrapli.async": ("aeos_get_config",),
        "get_config.eos.scrapli.sync": sync_tasks,
        "get_config.junos.scrapli.async": async_tasks,
    }

    def entry_points(*, group: str) -> metadata.EntryPoints:
        return metadata.EntryPoints(
            metadata.EntryPoint(name, f"tests.core.operations_helpers:{task}", group)
            for name, tasks in declarations.items()
            for task in tasks
            if group == OPERATION_TASKS_GROUP
        )

    monkeypatch.setattr(metadata, "entry_points", entry_points)
    monkeypatch.setattr(OperationRegistry, "_loaded", False)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "eos", "r2": "junos"}, "scrapli")
        result = await nr.arun_operation(GetConfig, GetConfigInput(retrieve="startup")).result()

        assert result["r1"].result == GetConfigOutput(config="eos startup r1")
        assert result.failed_hosts.keys() == {"r2"}
        error = result["r2"].exception
        assert isinstance(error, expected_error)
        assert (error.host_name, error.platform, error.connection) == ("r2", "junos", "scrapli")
        if async_tasks == ("missing_task",):
            assert isinstance(error.__cause__, AttributeError)

        with pytest.raises(expected_error):
            OperationRegistry.get("get_config", "eos", "scrapli", kind="sync")

    run(scenario())


def test_arun_operation_on_a_synchronous_runner_raises() -> None:
    register_async()

    async def scenario() -> None:
        nr = make_nornir(SerialRunner())
        with pytest.raises(RunnerNotAsyncError):
            nr.arun_operation(GetConfig, connection="napalm")
        with pytest.raises(RunnerNotAsyncError):
            await nr.asubmit_operation(GetConfig, connection="napalm")

    run(scenario())


def test_capability_error_names_the_operation_method() -> None:
    error = RunnerCapabilityError("MyRunner", "arun_operation")
    assert "Implement AsyncStreamingRunner" in str(error)


def test_arun_operation_awaits_an_async_params_function() -> None:
    register_async()

    async def startup_config(host: Host) -> GetConfigInput:
        await asyncio.sleep(0)
        return GetConfigInput(retrieve="startup")

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        result = await nr.arun_operation(GetConfig, startup_config, connection="napalm").result()
        assert not result.failed
        assert result["r1"][0].result == GetConfigOutput(config="ios startup r1")

    run(scenario())


def test_an_async_params_function_that_raises_fails_the_host() -> None:
    register_async()

    async def no_config(host: Host) -> GetConfigInput:
        await asyncio.sleep(0)
        msg = "the API is down"
        raise RuntimeError(msg)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        result = await nr.arun_operation(GetConfig, no_config, connection="napalm").result()
        assert str(result["r1"].exception) == (
            "invalid input for operation 'get_config' on host 'r1': the params callable "
            "raised RuntimeError('the API is down')"
        )

    run(scenario())


def test_arun_operation_on_threaded_runner_suggests_run_operation() -> None:
    nr = make_nornir(ThreadedRunner(num_workers=1), {"r1": "ios"})

    with pytest.raises(RunnerNotAsyncError, match="run_operation"):
        nr.arun_operation(GetConfig, connection="napalm")
