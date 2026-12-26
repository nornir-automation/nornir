"""Errors a task raises, typed registration, and Operations run from within a task."""

from __future__ import annotations

import asyncio
import copy
import pickle  # noqa: S403 - round trips of the errors defined by the tests
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

import pytest

from nornir.core import OperationRegistry
from nornir.core.exceptions import (
    AsyncTaskOnSyncRunError,
    NornirSubTaskError,
    OperationAlreadyRegisteredError,
    OperationConnectionNotSetError,
    OperationContractNotFoundError,
    OperationDeviceRejectedError,
    OperationError,
    OperationInputError,
    OperationNotRegisteredError,
    OperationOutputError,
    OperationUnsupportedInputError,
)
from nornir.core.inventory import ConnectionOptions
from nornir.core.operations import Operation
from nornir.core.task import Result, Task
from nornir.plugins.runners import AsyncioRunner, SerialRunner, ThreadedRunner
from tests.core.operations_helpers import (
    Backup,
    BackupInput,
    BackupOutput,
    DualModeTasks,
    GetConfig,
    GetConfigInput,
    GetConfigOutput,
    aios_get_config,
    backup_task,
    eos_get_config,
    ios_get_config,
    make_nornir,
    register_get_config,
)
from tests.core.run_helpers import EventLog

if TYPE_CHECKING:
    from nornir.core.inventory import Host
    from nornir.core.plugins.runners import RunnerPlugin
    from nornir.core.task import AggregatedResult

pytestmark = pytest.mark.usefixtures("operation_registry")

RUNNERS = [SerialRunner(), ThreadedRunner(num_workers=2)]

InT = TypeVar("InT")
OutT = TypeVar("OutT")


class KeywordOnlyError(OperationError):
    """An error as a package can define it: keyword-only arguments and its own attribute."""

    def __init__(self, *, operation: str | None = None, code: int) -> None:
        self.code = code
        super().__init__(operation, f"error {code}")


class CommitRejectedError(OperationDeviceRejectedError):
    action = "the commit"


class SlottedError(OperationError):
    __slots__ = ("code", "detail")

    def __new__(cls, *, code: int) -> SlottedError:
        return super().__new__(cls, code)

    def __init__(self, *, code: int) -> None:
        super().__init__("commit_config", "commit failed")
        self.code = code
        self.detail = self
        self.related = self


def roundtrips(error: OperationError) -> list[OperationError]:
    return [
        copy.copy(error),
        copy.deepcopy(error),
        pickle.loads(pickle.dumps(error)),  # noqa: S301 - round trip of our own object
    ]


# --- Copy and pickle of any subclass ---------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        KeywordOnlyError(operation="commit_config", code=42),
        OperationUnsupportedInputError("revert_in", "multiples of 60 only", operation="op"),
        OperationUnsupportedInputError("revert_in", "multiples of 60 only"),
        OperationDeviceRejectedError("% Invalid input", operation="op"),
        CommitRejectedError(),
        OperationError("op", "free text"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_any_operation_error_survives_copy_and_pickle(error: OperationError) -> None:
    for clone in roundtrips(error):
        assert type(clone) is type(error)
        assert str(clone) == str(error)
        assert clone.args == error.args
        assert clone.__dict__ == error.__dict__


def test_a_copied_error_does_not_share_its_attributes() -> None:
    error = OperationNotRegisteredError("op", "ios", "napalm", ("eos.napalm",), "r1")

    clone = copy.copy(error)
    clone.operation = "other"

    assert error.operation == "op"


def test_copy_and_pickle_restore_slots_and_recursive_state() -> None:
    error = SlottedError(code=42)
    shallow, deep, restored = roundtrips(error)

    assert isinstance(shallow, SlottedError)
    assert shallow.code == 42
    assert shallow.detail is error
    for clone in (deep, restored):
        assert isinstance(clone, SlottedError)
        assert clone.code == 42
        assert clone.detail is clone
        assert clone.related is clone


# --- Errors any Operation can raise ----------------------------------------------------


def test_unsupported_input_error_attributes_and_message() -> None:
    error = OperationUnsupportedInputError("revert_in", "multiples of 60 only")

    assert isinstance(error, OperationError)
    assert (error.field, error.reason, error.operation) == (
        "revert_in",
        "multiples of 60 only",
        None,
    )
    assert str(error) == "cannot honor input 'revert_in': multiples of 60 only"

    error.operation = "commit_config"
    assert str(error) == (
        "operation 'commit_config': cannot honor input 'revert_in': multiples of 60 only"
    )


def test_device_rejected_error_attributes_and_message() -> None:
    assert str(OperationDeviceRejectedError()) == "the device rejected the action"
    assert OperationDeviceRejectedError().device_output is None

    error = CommitRejectedError("% Invalid input", operation="commit_config")

    assert isinstance(error, OperationDeviceRejectedError)
    assert error.device_output == "% Invalid input"
    assert str(error) == (
        "operation 'commit_config': the device rejected the commit\n% Invalid input"
    )


# --- The name of the Operation is set by Nornir ----------------------------------------


@pytest.mark.parametrize("runner", RUNNERS, ids=lambda runner: type(runner).__name__)
def test_an_error_raised_without_a_name_gets_the_name_of_the_operation(
    runner: RunnerPlugin,
) -> None:
    def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        raise OperationUnsupportedInputError("sanitized", "not on this platform")

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    GetConfig.register(platform="eos", connection="napalm", task=eos_get_config)
    nr = make_nornir(runner, {"r1": "ios", "r2": "eos"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationUnsupportedInputError)
    assert error.operation == "get_config"
    assert error.field == "sanitized"
    # The text of the traceback kept in the result names the Operation too.
    assert "operation 'get_config' on host 'r1'" in result["r1"][0].result
    assert "cannot honor input 'sanitized'" in result["r1"][0].result
    assert not result["r2"].failed


def test_an_error_raised_with_a_name_keeps_it() -> None:
    def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        raise KeywordOnlyError(operation="another", code=1)

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, KeywordOnlyError)
    assert error.operation == "another"


def test_the_name_is_set_on_the_asynchronous_path() -> None:
    async def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        await asyncio.sleep(0)
        raise KeywordOnlyError(code=7)

    GetConfig.register(platform="ios", connection="napalm", task=ios)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        result = await nr.arun_operation(
            GetConfig, connection="napalm", raise_on_error=False
        ).result()
        error = result["r1"][0].exception
        assert isinstance(error, KeywordOnlyError)
        assert error.operation == "get_config"

    asyncio.run(scenario())


def test_a_plain_task_does_not_name_the_error() -> None:
    def plain(task: Task) -> None:
        raise OperationUnsupportedInputError("field", "reason")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    error = nr.run(task=plain, raise_on_error=False)["r1"][0].exception

    assert isinstance(error, OperationUnsupportedInputError)
    assert error.operation is None


# --- The host, the platform and the task are recorded by Nornir ------------------------


def unsupported(task: Task, params: GetConfigInput) -> GetConfigOutput:
    raise OperationUnsupportedInputError("sanitized", "not on this platform")


def broken(task: Task, params: GetConfigInput) -> GetConfigOutput:
    msg = "no such command"
    raise ValueError(msg)


def wrong_output(task: Task, params: GetConfigInput) -> GetConfigOutput:
    return "text"  # type: ignore[return-value]  # the wrong type is the point of the test


UNSUPPORTED = f"{__name__}.unsupported"


@pytest.mark.parametrize("runner", RUNNERS, ids=lambda runner: type(runner).__name__)
def test_an_operation_error_records_the_host_the_platform_and_the_task(
    runner: RunnerPlugin,
) -> None:
    GetConfig.register(platform="ios", connection="napalm", task=unsupported)
    nr = make_nornir(runner, {"r1": "ios", "r2": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    for host_name in ("r1", "r2"):
        error = result[host_name][0].exception
        assert isinstance(error, OperationUnsupportedInputError)
        assert (error.host_name, error.platform, error.connection, error.task_name) == (
            host_name,
            "ios",
            "napalm",
            UNSUPPORTED,
        )
        assert str(error) == (
            f"operation 'get_config' on host {host_name!r} (platform 'ios', "
            f"task {UNSUPPORTED!r}): cannot honor input 'sanitized': not on this platform"
        )
        assert all(clone.task_name == UNSUPPORTED for clone in roundtrips(error))


def test_the_platform_recorded_is_the_one_of_the_connection() -> None:
    GetConfig.register(platform="junos", connection="napalm", task=unsupported)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})
    nr.inventory.hosts["r1"].connection_options["napalm"] = ConnectionOptions(platform="junos")

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationUnsupportedInputError)
    assert error.platform == "junos"


def test_a_value_given_by_the_task_is_kept() -> None:
    def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        error = OperationUnsupportedInputError("sanitized", "not on this platform")
        error.host_name = "another"
        raise error

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationUnsupportedInputError)
    assert (error.host_name, error.platform) == ("another", "ios")


def test_the_context_is_recorded_on_the_asynchronous_path() -> None:
    async def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        await asyncio.sleep(0)
        raise KeywordOnlyError(code=7)

    GetConfig.register(platform="ios", connection="napalm", task=ios)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        result = await nr.arun_operation(
            GetConfig, connection="napalm", raise_on_error=False
        ).result()
        error = result["r1"][0].exception
        assert isinstance(error, KeywordOnlyError)
        assert (error.host_name, error.platform, error.connection) == ("r1", "ios", "napalm")
        assert error.task_name is not None
        assert error.task_name.endswith(".ios")

    asyncio.run(scenario())


def test_an_error_raised_before_a_task_is_selected_has_no_task() -> None:
    GetConfig.register(platform="eos", connection="napalm", task=eos_get_config)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationNotRegisteredError)
    assert (error.host_name, error.platform, error.connection, error.task_name) == (
        "r1",
        "ios",
        "napalm",
        None,
    )


def test_an_output_error_records_the_platform_and_the_connection() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=wrong_output)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationOutputError)
    assert (error.host_name, error.platform, error.connection) == ("r1", "ios", "napalm")


def test_an_output_error_records_the_task_with_its_module() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=wrong_output)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationOutputError)
    assert error.task_name == f"{__name__}.wrong_output"
    assert str(error).startswith("task 'wrong_output' for operation 'get_config'")
    assert all(clone.task_name == error.task_name for clone in roundtrips(error))


def test_the_error_of_a_step_records_the_task_of_the_step() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=unsupported)

    def audit(task: Task) -> None:
        task.run_operation(GetConfig, connection="napalm")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run(task=audit, raise_on_error=False)

    error = result["r1"][1].exception
    assert isinstance(error, OperationUnsupportedInputError)
    assert (error.host_name, error.platform, error.task_name) == ("r1", "ios", UNSUPPORTED)


@pytest.mark.skipif(not hasattr(BaseException, "add_note"), reason="notes need Python 3.11")
def test_an_error_of_any_class_gets_a_note_with_the_selected_task() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=broken)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    note = (
        f"Operation 'get_config' on host 'r1': task '{__name__}.broken' was selected "
        "(platform 'ios', connection 'napalm')."
    )
    assert isinstance(error, ValueError)
    assert getattr(error, "__notes__", []) == [note]
    # The note is part of the traceback text kept in the result.
    assert note in result["r1"][0].result


@pytest.mark.parametrize("runner", RUNNERS)
def test_unusual_exception_notes_do_not_abort_the_run(runner: RunnerPlugin) -> None:
    class DeviceError(Exception):
        def __init__(self, message: str) -> None:
            super().__init__(message)
            self.__notes__ = None

    def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        if task.host.name == "r1":
            raise DeviceError("device failed")
        return ios_get_config(task, params)

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    nr = make_nornir(runner, {"r1": "ios", "r2": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    assert isinstance(result["r1"][0].exception, DeviceError)
    assert "device failed" in result["r1"][0].result
    if sys.version_info >= (3, 11):
        assert "platform 'ios', connection 'napalm'" in result["r1"][0].result
    assert not result["r2"].failed


def test_a_returned_failure_records_operation_context() -> None:
    original = OperationUnsupportedInputError("sanitized", "not on this platform")

    def ios(task: Task, params: GetConfigInput) -> Result[GetConfigOutput]:
        return Result(task.host, exception=original, failed=True)

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    error = result["r1"][0].exception
    assert isinstance(error, OperationUnsupportedInputError)
    assert (error.operation, error.host_name, error.platform, error.connection) == (
        "get_config",
        "r1",
        "ios",
        "napalm",
    )
    assert error.task_name == f"{ios.__module__}.{ios.__qualname__}"
    assert original.operation is None


def test_a_reused_exception_is_enriched_separately_for_each_host() -> None:
    original = OperationUnsupportedInputError("sanitized", "not on this platform")
    if sys.version_info >= (3, 11):
        original.add_note("device note")

    def ios(task: Task, params: GetConfigInput) -> GetConfigOutput:
        raise original

    GetConfig.register(platform="ios", connection="napalm", task=ios)
    nr = make_nornir(SerialRunner(), {"r1": "ios", "r2": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm", raise_on_error=False).result()

    for host in ("r1", "r2"):
        error = result[host][0].exception
        assert isinstance(error, OperationUnsupportedInputError)
        assert error.host_name == host
        assert error.__traceback__ is not None
        if hasattr(BaseException, "add_note"):
            first, second = getattr(error, "__notes__", [])
            assert first == "device note"
            assert f"on host {host!r}" in second
    assert original.host_name is None


def test_a_plain_task_records_nothing() -> None:
    def plain(task: Task) -> None:
        raise OperationUnsupportedInputError("field", "reason")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    error = nr.run(task=plain, raise_on_error=False)["r1"][0].exception

    assert isinstance(error, OperationUnsupportedInputError)
    assert (error.host_name, error.platform, error.connection, error.task_name) == (
        None,
        None,
        None,
        None,
    )
    assert not hasattr(error, "__notes__")


# --- Typed registration ----------------------------------------------------------------


def test_register_from_the_operation_class() -> None:
    registration = GetConfig.register(platform="ios", connection="napalm", task=ios_get_config)

    assert registration is OperationRegistry.get("get_config", "ios", "napalm")
    assert registration.task is ios_get_config
    assert registration.kind == "sync"


def test_register_from_the_operation_class_accepts_an_asynchronous_task() -> None:
    registration = GetConfig.register(platform="ios", connection="napalm", task=aios_get_config)

    assert registration.kind == "async"


def test_register_from_the_operation_class_follows_replace() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=ios_get_config)

    with pytest.raises(OperationAlreadyRegisteredError):
        GetConfig.register(platform="ios", connection="napalm", task=eos_get_config)

    GetConfig.register(platform="ios", connection="napalm", task=eos_get_config, replace=True)
    assert OperationRegistry.get("get_config", "ios", "napalm").task is eos_get_config


def test_register_from_a_class_without_a_name_raises() -> None:
    class Base(Operation[InT, OutT]):
        pass

    def task(task: Task, params: Any) -> Any:
        return None

    with pytest.raises(TypeError, match="sets no name"):
        Base.register(platform="ios", connection="napalm", task=task)


# --- Run an Operation from within a task -----------------------------------------------


@dataclass
class SnapshotInput:
    path: str


@dataclass
class SnapshotOutput:
    config: str
    written: str


class Snapshot(Operation[SnapshotInput, SnapshotOutput]):
    name = "snapshot"


def snapshot(task: Task, params: SnapshotInput) -> SnapshotOutput:
    """One task for every platform, built from the Operations of its steps.

    Returns:
        The output of the two steps.

    """
    config = task.run_operation(GetConfig, GetConfigInput(retrieve="startup")).result
    written = task.run_operation(Backup, {"path": params.path}).result
    return SnapshotOutput(config=config.config, written=written.written)


def register_snapshot(connection: str = "napalm") -> None:
    register_get_config(connection)
    for platform in ("ios", "eos"):
        Backup.register(platform=platform, connection=connection, task=backup_task)
        Snapshot.register(platform=platform, connection=connection, task=snapshot)


@pytest.mark.parametrize("runner", RUNNERS, ids=lambda runner: type(runner).__name__)
def test_a_task_runs_the_operations_registered_for_the_platform_of_its_host(
    runner: RunnerPlugin,
) -> None:
    register_snapshot()
    nr = make_nornir(runner, {"r1": "ios", "r2": "eos"})

    result = nr.run_operation(Snapshot, SnapshotInput(path="/b"), connection="napalm").result()

    assert result["r1"][0].result == SnapshotOutput(config="ios startup r1", written="/b")
    assert result["r2"][0].result == SnapshotOutput(config="eos startup r2", written="/b")
    assert [r.name for r in result["r1"]] == ["snapshot", "get_config", "backup"]
    assert result["r1"][1].result == GetConfigOutput(config="ios startup r1")


def test_the_subtask_uses_the_connection_of_the_operation_that_runs() -> None:
    register_snapshot("scrapli")
    nr = make_nornir(SerialRunner(), {"r1": "ios"}, operation_connection="napalm")

    result = nr.run_operation(Snapshot, SnapshotInput(path="/b"), connection="scrapli").result()

    assert not result.failed


def test_a_plain_task_uses_the_configured_connection_or_the_one_given() -> None:
    register_get_config("napalm")
    register_get_config("scrapli")

    def plain(task: Task, connection: str | None = None) -> str:
        return str(task.run_operation("get_config", connection=connection).result.config)

    nr = make_nornir(SerialRunner(), {"r1": "ios"}, operation_connection="napalm")

    assert nr.run(task=plain)["r1"][0].result == "ios running r1"
    assert nr.run(task=plain, connection="scrapli")["r1"][0].result == "ios running r1"


def test_a_plain_task_without_any_connection_fails_with_connection_not_set() -> None:
    register_get_config()

    def plain(task: Task) -> None:
        task.run_operation(GetConfig)

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    error = nr.run(task=plain, raise_on_error=False)["r1"][0].exception

    assert isinstance(error, OperationConnectionNotSetError)


def test_an_invalid_input_raises_in_the_calling_task() -> None:
    register_get_config()
    caught: list[OperationInputError] = []

    def plain(task: Task) -> None:
        try:
            task.run_operation(GetConfig, {"sanitize": True}, connection="napalm")
        except OperationInputError as error:
            caught.append(error)

    nr = make_nornir(SerialRunner(), {"r1": "ios"})
    result = nr.run(task=plain)

    assert caught[0].host_name == "r1"
    assert "did you mean 'sanitized'" in str(caught[0])
    assert len(result["r1"]) == 1


def test_an_input_of_the_wrong_type_is_described_for_the_entry_point_that_received_it() -> None:
    register_get_config()
    caught: list[OperationInputError] = []
    wrong: Any = 5  # typed Any: the wrong type is the point of the test

    def plain(task: Task) -> None:
        try:
            task.run_operation(GetConfig, wrong, connection="napalm")
        except OperationInputError as error:
            caught.append(error)

    nr = make_nornir(SerialRunner(), {"r1": "ios"})
    nr.run(task=plain)
    with pytest.raises(OperationInputError) as excinfo:
        nr.run_operation(GetConfig, wrong, connection="napalm")

    # A task gives the input of its own host, so it cannot give a callable.
    assert "expected GetConfigInput or a mapping of its fields, got 'int'" in str(caught[0])
    assert (
        "expected GetConfigInput, a mapping of its fields, or a callable that receives the "
        "host, got 'int'"
    ) in str(excinfo.value)


def test_an_unknown_operation_name_raises_in_the_calling_task() -> None:
    def plain(task: Task) -> None:
        task.run_operation("no_such_operation", connection="napalm")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    error = nr.run(task=plain, raise_on_error=False)["r1"][0].exception

    assert isinstance(error, OperationContractNotFoundError)


def test_a_host_without_a_registered_task_fails_the_subtask() -> None:
    register_get_config()
    Snapshot.register(platform="panos", connection="napalm", task=snapshot)
    nr = make_nornir(SerialRunner(), {"fw1": "panos"})

    result = nr.run_operation(
        Snapshot, SnapshotInput(path="/b"), connection="napalm", raise_on_error=False
    ).result()

    assert isinstance(result["fw1"][0].exception, NornirSubTaskError)
    assert isinstance(result["fw1"][1].exception, OperationNotRegisteredError)
    assert result["fw1"][1].name == "get_config"


def test_the_error_of_a_step_keeps_the_name_of_its_operation() -> None:
    def failing_backup(task: Task, params: BackupInput) -> BackupOutput:
        raise OperationDeviceRejectedError("disk full")

    register_get_config()
    Backup.register(platform="ios", connection="napalm", task=failing_backup)
    Snapshot.register(platform="ios", connection="napalm", task=snapshot)
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(
        Snapshot, SnapshotInput(path="/b"), connection="napalm", raise_on_error=False
    ).result()

    error = result["r1"][2].exception
    assert isinstance(error, OperationDeviceRejectedError)
    assert error.operation == "backup"
    assert error.device_output == "disk full"


def test_the_output_of_a_subtask_is_checked_against_the_output_model() -> None:
    def wrong(task: Task, params: Any) -> Any:
        return {"config": "text"}

    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=wrong
    )

    def plain(task: Task) -> None:
        task.run_operation(GetConfig, connection="napalm")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run(task=plain, raise_on_error=False)

    assert isinstance(result["r1"][1].exception, OperationOutputError)


def test_a_result_with_changed_and_diff_is_kept_for_a_subtask() -> None:
    def changing(task: Task, params: BackupInput) -> Result[BackupOutput]:
        return Result(task.host, result=BackupOutput(written=params.path), changed=True, diff="+")

    Backup.register(platform="ios", connection="napalm", task=changing)

    def plain(task: Task) -> bool:
        return task.run_operation(Backup, BackupInput(path="/b"), connection="napalm").changed

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run(task=plain)

    assert result["r1"][0].result is True
    assert result["r1"][1].diff == "+"


def test_processors_receive_the_subtask_events_with_the_selected_task() -> None:
    register_snapshot()
    log = EventLog()
    nr = make_nornir(SerialRunner(), {"r1": "ios"}, processors=[log])

    nr.run_operation(Snapshot, SnapshotInput(path="/b"), connection="napalm").result()

    started = [event for event in log.events if event[0] == "subtask_instance_started"]
    assert [event[1] for event in started] == ["get_config", "backup"]


def test_name_and_severity_level_of_the_subtask() -> None:
    register_get_config()

    def plain(task: Task) -> None:
        task.run_operation(GetConfig, connection="napalm", name="read", severity_level=10)

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run(task=plain)

    assert result["r1"][1].name == "read"
    assert result["r1"][1].severity_level == 10


def test_an_asynchronous_task_runs_an_operation_with_arun_operation() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=aios_get_config)

    async def asnapshot(task: Task, params: SnapshotInput) -> SnapshotOutput:
        config = (await task.arun_operation(GetConfig)).result
        return SnapshotOutput(config=config.config, written=params.path)

    Snapshot.register(platform="ios", connection="napalm", task=asnapshot)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"})
        result = await nr.arun_operation(
            Snapshot, SnapshotInput(path="/b"), connection="napalm"
        ).result()
        assert result["r1"][0].result == SnapshotOutput(config="ios running r1", written="/b")

    asyncio.run(scenario())


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("connection", [None, "scrapli"], ids=["inherited", "explicit"])
def test_nested_operation_selects_its_kind_and_connection(
    asynchronous: bool, connection: str | None
) -> None:
    napalm = DualModeTasks()
    scrapli = DualModeTasks()
    for name, pair in (("napalm", napalm), ("scrapli", scrapli)):
        GetConfig.register(platform="ios", connection=name, task=pair.sync)
        GetConfig.register(platform="ios", connection=name, task=pair.async_)

    def run_snapshot(task: Task, params: SnapshotInput) -> SnapshotOutput:
        config = task.run_operation(
            GetConfig, GetConfigInput(retrieve="startup"), connection=connection
        ).result
        return SnapshotOutput(config=config.config, written=params.path)

    async def arun_snapshot(task: Task, params: SnapshotInput) -> SnapshotOutput:
        config = (
            await task.arun_operation(
                GetConfig, GetConfigInput(retrieve="startup"), connection=connection
            )
        ).result
        return SnapshotOutput(config=config.config, written=params.path)

    children: list[Task] = []

    class ChildTaskLog(EventLog):
        def subtask_instance_started(self, task: Task, host: Host) -> None:
            super().subtask_instance_started(task, host)
            children.append(task)

    log = ChildTaskLog()
    Snapshot.register(
        platform="ios",
        connection="napalm",
        task=arun_snapshot if asynchronous else run_snapshot,
    )
    params = SnapshotInput(path="/b")

    async def scenario() -> AggregatedResult[SnapshotOutput]:
        nr = make_nornir(AsyncioRunner(), {"r1": "ios"}, "unused", processors=[log])
        return await nr.arun_operation(Snapshot, params, connection="napalm").result()

    if asynchronous:
        result = asyncio.run(scenario())
    else:
        nr = make_nornir(SerialRunner(), {"r1": "ios"}, "unused", processors=[log])
        result = nr.run_operation(Snapshot, params, connection="napalm").result()

    chosen, unused = (napalm, scrapli) if connection is None else (scrapli, napalm)
    mode = "async" if asynchronous else "sync"
    expected_config = f"{mode} startup r1"
    parent, child = result["r1"]
    assert parent.result == SnapshotOutput(config=expected_config, written="/b")
    assert child.result == GetConfigOutput(config=expected_config)
    assert child.name == "get_config"
    (selected_task,) = children
    assert selected_task.task == (chosen.async_ if asynchronous else chosen.sync)
    assert chosen.async_hosts == (["r1"] if asynchronous else [])
    assert chosen.sync_hosts == ([] if asynchronous else ["r1"])
    assert unused.async_hosts == unused.sync_hosts == []


def test_run_operation_with_an_asynchronous_task_registered_fails_the_subtask() -> None:
    GetConfig.register(platform="ios", connection="napalm", task=aios_get_config)

    def plain(task: Task) -> None:
        task.run_operation(GetConfig, connection="napalm")

    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run(task=plain, raise_on_error=False)

    assert isinstance(result["r1"][0].exception, NornirSubTaskError)
    subtask = result["r1"][1]
    assert subtask.failed
    assert isinstance(subtask.exception, AsyncTaskOnSyncRunError)
    if hasattr(BaseException, "add_note"):
        assert f"{aios_get_config.__module__}.{aios_get_config.__qualname__}" in subtask.result
        assert "platform 'ios', connection 'napalm'" in subtask.result
