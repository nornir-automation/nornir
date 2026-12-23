"""Type-checked by ``make mypy``: the types the caller of an Operation sees.

The functions are never called; only the type checker reads them.
"""

from __future__ import annotations

import asyncio
from typing import Any

from typing_extensions import assert_type

from nornir.core import Nornir
from nornir.core.exceptions import OperationNotRegisteredError, OperationOutputError
from nornir.core.inventory import Host
from nornir.core.operations import OperationKind, OperationRegistry, Registration
from nornir.core.run import AsyncRunHandle, AsyncRunStream, RunHandle, RunStream
from nornir.core.task import (
    AsyncResultWithProgress,
    MultiResult,
    PartialResult,
    Result,
    ResultWithProgress,
    Task,
)
from tests.core.operations_helpers import (
    GetConfig,
    GetConfigInput,
    GetConfigOutput,
    aios_get_config,
    ios_get_config,
)


def typed_operation_errors(
    output: OperationOutputError, registration: OperationNotRegisteredError
) -> None:
    assert_type(output.task_name, str)
    assert_type(output.host_name, str)
    assert_type(registration.connection, str)


def typed_from_the_class(nr: Nornir) -> None:
    stream = nr.run_operation(GetConfig, GetConfigInput(), connection="napalm")
    assert_type(stream, RunStream[GetConfigOutput])
    for res in stream.results():
        assert_type(res, Result[GetConfigOutput])
        assert_type(res.result.config, str)


def typed_with_a_mapping_and_a_callable(nr: Nornir) -> None:
    assert_type(
        nr.run_operation(GetConfig, {"retrieve": "startup"}, connection="napalm"),
        RunStream[GetConfigOutput],
    )
    assert_type(
        nr.run_operation(GetConfig, lambda host: GetConfigInput(retrieve=host.name)),
        RunStream[GetConfigOutput],
    )


def typed_events(nr: Nornir) -> None:
    for event in nr.run_operation(GetConfig):
        assert_type(event, PartialResult | Result[GetConfigOutput])


def typed_handles(nr: Nornir) -> None:
    handle = nr.submit_operation(GetConfig)
    assert_type(handle, RunHandle[GetConfigOutput])
    assert_type(nr.arun_operation(GetConfig), AsyncRunStream[GetConfigOutput])


async def typed_async_handle(nr: Nornir) -> None:
    handle = await nr.asubmit_operation(GetConfig)
    assert_type(handle, AsyncRunHandle[GetConfigOutput])
    async for res in handle.results():
        assert_type(res.result, GetConfigOutput)


def untyped_by_name(nr: Nornir) -> None:
    assert_type(nr.run_operation("get_config"), RunStream[Any])


# Bare names stay valid under disallow_any_generics, as they were before they became generic.
def bare_result(res: Result) -> Result:
    return res


def bare_run_objects(
    stream: RunStream, handle: RunHandle, astream: AsyncRunStream, ahandle: AsyncRunHandle
) -> tuple[RunStream, RunHandle, AsyncRunStream, AsyncRunHandle]:
    return stream, handle, astream, ahandle


def implementation(task: Any, params: GetConfigInput) -> GetConfigOutput | Result[GetConfigOutput]:
    return GetConfigOutput(config=params.retrieve)


def per_host(host: Host) -> GetConfigInput:
    return GetConfigInput(retrieve=host.name)


def result_task(task: Task, params: GetConfigInput) -> Result[GetConfigOutput]:
    return Result(task.host, result=GetConfigOutput(config=params.retrieve))


def progress_task(task: Task, params: GetConfigInput) -> ResultWithProgress[GetConfigOutput]:
    yield PartialResult(task.host, progress=0.5)
    return Result(  # noqa: B901 - the final result of a task that reports progress
        task.host, result=GetConfigOutput(config=params.retrieve)
    )


async def aprogress_task(
    task: Task, params: GetConfigInput
) -> AsyncResultWithProgress[GetConfigOutput]:
    await asyncio.sleep(0)
    yield Result(task.host, result=GetConfigOutput(config=params.retrieve))


def typed_registration() -> None:
    sync_registration = GetConfig.register(platform="ios", connection="napalm", task=ios_get_config)
    async_registration = GetConfig.register(
        platform="ios", connection="napalm", task=aios_get_config
    )
    assert_type(sync_registration, Registration)
    assert_type(sync_registration.kind, OperationKind)
    assert_type(async_registration.kind, OperationKind)
    GetConfig.register(platform="ios", connection="napalm", task=result_task)
    GetConfig.register(platform="ios", connection="napalm", task=progress_task)
    GetConfig.register(platform="ios", connection="napalm", task=aprogress_task)
    GetConfig.register(platform="ios", connection="napalm", task=implementation)


def typed_kind_filters(nr: Nornir) -> None:
    key = ("get_config", "ios", "napalm")
    assert_type(OperationRegistry.get(*key, kind=OperationKind.SYNC), Registration)
    assert_type(OperationRegistry.get(*key, kind="async").kind, OperationKind)
    assert_type(OperationRegistry.get(*key, kind=None), Registration)
    assert_type(nr.run_operation(GetConfig), RunStream[GetConfigOutput])
    assert_type(nr.arun_operation(GetConfig), AsyncRunStream[GetConfigOutput])
    OperationRegistry.deregister(
        operation="get_config", platform="ios", connection="napalm", kind=OperationKind.SYNC
    )
    OperationRegistry.deregister(
        operation="get_config", platform="ios", connection="napalm", kind="async"
    )
    OperationRegistry.deregister(
        operation="get_config", platform="ios", connection="napalm", kind=None
    )


def typed_subtask(task: Task) -> None:
    result = task.run_operation(GetConfig, GetConfigInput())
    assert_type(result, MultiResult[GetConfigOutput])
    assert_type(result.result.config, str)
    assert_type(
        task.run_operation(GetConfig, {"retrieve": "startup"}), MultiResult[GetConfigOutput]
    )
    assert_type(task.run_operation("get_config"), MultiResult[Any])


async def typed_async_subtask(task: Task) -> None:
    assert_type(await task.arun_operation(GetConfig), MultiResult[GetConfigOutput])
    assert_type(await task.arun_operation("get_config"), MultiResult[Any])
