from __future__ import annotations

import copy
import sys
from types import MemberDescriptorType
from typing import TYPE_CHECKING, Any, ClassVar, Literal

if TYPE_CHECKING:
    from nornir.core.connection import Connection
    from nornir.core.plugins.connections import ConnectionCapability
    from nornir.core.result import AggregatedResult, MultiResult, Result
    from nornir.core.tasks import Task


SYNC_TASKS_IN_ASYNC_RUNS_ISSUE = "https://github.com/nornir-automation/nornir/issues/1120"


class SyncAsyncMismatchError(Exception):
    """Raised when an operation is used from an unsupported execution mode."""


def _operation_context(operation: str | None, host_name: str | None) -> str:
    if operation is None:
        return ""
    return f" (selected for operation {operation!r} on host {host_name!r})"


class SyncTaskOnAsyncRunError(SyncAsyncMismatchError):
    """Raised when an asynchronous run receives a synchronous task.

    For an Operation, ``operation`` and ``host_name`` name the host the task was selected
    for.
    """

    def __init__(
        self, task_name: str, operation: str | None = None, host_name: str | None = None
    ) -> None:
        self.task_name = task_name
        self.operation = operation
        self.host_name = host_name
        if operation is None:
            hint = "Define it with 'async def' or use a synchronous runner."
        else:
            hint = (
                "Register an 'async def' task for this platform and connection, or use "
                "'nr.run_operation(...)' with a synchronous runner."
            )
        super().__init__(
            f"Task {task_name!r}{_operation_context(operation, host_name)} is synchronous "
            f"and cannot run asynchronously. {hint} See {SYNC_TASKS_IN_ASYNC_RUNS_ISSUE}."
        )


class AsyncTaskOnSyncRunError(SyncAsyncMismatchError):
    """Raised when a synchronous run receives an asynchronous task.

    For an Operation, ``operation`` and ``host_name`` name the host the task was selected
    for.
    """

    def __init__(
        self, task_name: str, operation: str | None = None, host_name: str | None = None
    ) -> None:
        self.task_name = task_name
        self.operation = operation
        self.host_name = host_name
        if operation is None:
            hint = (
                "Use 'await nr.arun(...)' or 'await task.arun(...)', or define a synchronous task."
            )
        else:
            hint = (
                "Use 'nr.arun_operation(...)' with an asyncio runner, or register a "
                "synchronous task for this platform and connection."
            )
        super().__init__(
            f"Task {task_name!r}{_operation_context(operation, host_name)} is asynchronous "
            f"and cannot run synchronously. {hint}"
        )


_OPERATION_ENTRY_POINTS = {
    "run_operation",
    "submit_operation",
    "arun_operation",
    "asubmit_operation",
}


class RunnerNotSyncError(SyncAsyncMismatchError):
    """Raised when a runner does not support synchronous operations.

    Arguments:
        runner_name: Class name of the runner
        entry_point: The method that was called, which selects the suggestion

    """

    def __init__(self, runner_name: str, entry_point: str | None = None) -> None:
        self.runner_name = runner_name
        self.entry_point = entry_point
        if entry_point in _OPERATION_ENTRY_POINTS:
            hint = "Use 'nr.arun_operation(...)' or 'await nr.asubmit_operation(...)'."
        else:
            hint = "Use 'await nr.arun(...)', 'await nr.aclose_connections()', or 'async with nr'."
        super().__init__(f"Runner {runner_name!r} does not support synchronous operations. {hint}")


class RunnerNotAsyncError(SyncAsyncMismatchError):
    """Raised when a runner does not support asynchronous operations.

    Arguments:
        runner_name: Class name of the runner
        entry_point: The method that was called, which selects the suggestion

    """

    def __init__(self, runner_name: str, entry_point: str | None = None) -> None:
        self.runner_name = runner_name
        self.entry_point = entry_point
        if entry_point in _OPERATION_ENTRY_POINTS:
            hint = (
                "Use 'nr.run_operation(...)' or 'nr.submit_operation(...)', or select an "
                "asyncio runner."
            )
        else:
            hint = (
                "Use 'nr.run(...)', 'nr.close_connections()', or 'with nr', or select an "
                "asyncio runner."
            )
        super().__init__(f"Runner {runner_name!r} does not support asynchronous operations. {hint}")


class ConnectionException(Exception):
    """Superclass for all the Connection* Exceptions."""

    def __init__(self, connection: Connection) -> None:
        self.connection = connection


class ConnectionPluginNotAsyncError(SyncAsyncMismatchError, ConnectionException):
    """Raised when a connection plugin does not support asyncio."""

    def __init__(self, connection_name: str) -> None:
        self.connection_name = connection_name
        self.connection = connection_name
        Exception.__init__(
            self,
            f"Connection plugin {connection_name!r} does not declare asyncio support. "
            "Use 'get_connection(...)' from a synchronous task.",
        )


class ConnectionPluginNotSyncError(SyncAsyncMismatchError, ConnectionException):
    """Raised when a connection plugin does not support synchronous operations."""

    def __init__(self, connection_name: str) -> None:
        self.connection_name = connection_name
        self.connection = connection_name
        Exception.__init__(
            self,
            f"Connection plugin {connection_name!r} does not declare synchronous support. "
            "Use 'aget_connection(...)', 'aopen_connection(...)', or "
            "'aclose_connection(...)'.",
        )


class InventoryPluginNotSyncError(SyncAsyncMismatchError):
    """Raised when InitNornir is given an inventory plugin that only loads asynchronously."""

    def __init__(self, plugin_name: str) -> None:
        self.plugin_name = plugin_name
        super().__init__(
            f"Inventory plugin {plugin_name!r} only declares asyncio support and cannot be "
            "loaded by InitNornir(). Use 'nr = await AInitNornir(...)' instead, or ask the "
            "plugin author for synchronous support."
        )


class TransformFunctionNotSyncError(SyncAsyncMismatchError):
    """Raised when InitNornir is given a transform function defined with ``async def``."""

    def __init__(self, transform_name: str) -> None:
        self.transform_name = transform_name
        super().__init__(
            f"Transform function {transform_name!r} is defined with 'async def' and cannot "
            "be applied by InitNornir(). Use 'nr = await AInitNornir(...)' instead, or define "
            "a synchronous transform function."
        )


_MODE_METHODS: dict[str, tuple[str, str, str]] = {
    "sync": ("a synchronous", "'get_connection(...)'", "'close_connection(...)'"),
    "asyncio": ("an asyncio", "'aget_connection(...)'", "'aclose_connection(...)'"),
}


class ConnectionModeMismatchError(SyncAsyncMismatchError, ConnectionException):
    """Raised when an open connection is used from the mode that did not open it.

    A connection is bound to the execution mode that opened it until it is closed.
    """

    def __init__(
        self,
        connection_name: str,
        opened_in: ConnectionCapability,
        requested: ConnectionCapability,
    ) -> None:
        self.connection_name = connection_name
        self.connection = connection_name
        self.opened_in = opened_in
        self.requested = requested
        task_kind, get_method, close_method = _MODE_METHODS[opened_in]
        Exception.__init__(
            self,
            f"Connection {connection_name!r} is open in {opened_in} mode and was requested "
            f"in {requested} mode. Use {get_method} from {task_kind} task, or close it with "
            f"{close_method} before reopening it in {requested} mode.",
        )


class ConnectionPluginAmbiguousError(ConnectionException):
    """Raised when a connection name is registered in both plugin registries."""

    def __init__(self, connection_name: str) -> None:
        super().__init__(connection_name)
        self.connection_name = connection_name
        Exception.__init__(
            self,
            f"Connection plugin {connection_name!r} is registered in both the legacy and "
            "capability-aware registries. Remove one registration or rename the plugin.",
        )


class ConnectionPluginContractError(ConnectionException):
    """Raised when a capability-aware connection plugin violates its contract."""

    def __init__(self, connection_name: str, reason: str) -> None:
        super().__init__(connection_name)
        self.connection_name = connection_name
        self.reason = reason
        Exception.__init__(
            self, f"Connection plugin {connection_name!r} violates its contract: {reason}"
        )


class InventoryPluginAmbiguousError(Exception):
    """Raised when an inventory plugin name is registered in both inventory registries."""

    def __init__(self, plugin_name: str) -> None:
        self.plugin_name = plugin_name
        super().__init__(
            f"Inventory plugin {plugin_name!r} is registered in both the legacy and "
            "capability-aware inventory registries. Remove one registration or rename "
            "the plugin."
        )


class InventoryPluginContractError(Exception):
    """Raised when a capability-aware inventory plugin violates its contract."""

    def __init__(self, plugin_name: str, reason: str) -> None:
        self.plugin_name = plugin_name
        self.reason = reason
        super().__init__(f"Inventory plugin {plugin_name!r} violates its contract: {reason}")


class TransformFunctionAmbiguousError(Exception):
    """Raised when a transform function name is registered in both transform registries."""

    def __init__(self, transform_name: str) -> None:
        self.transform_name = transform_name
        super().__init__(
            f"Transform function {transform_name!r} is registered in both the synchronous "
            "and async transform function registries. Remove one registration or rename "
            "the transform function."
        )


class ConnectionAlreadyOpen(ConnectionException):
    """Raised when opening an already opened connection."""


class ConnectionNotOpen(ConnectionException):
    """Raised when trying to close a connection that isn't open."""


class PluginAlreadyRegistered(Exception):
    """Raised when trying to register an already registered plugin."""


class PluginNotRegistered(Exception):
    """Raised when trying to access a plugin that is not registered."""


class NornirExecutionError(Exception):
    """Raised by nornir when any of the tasks managed by :meth:`nornir.core.Nornir.run` fail."""

    def __init__(self, result: AggregatedResult) -> None:
        self.result = result

    @property
    def failed_hosts(self) -> dict[str, MultiResult]:
        """Hosts that failed to complete the task."""
        return {k: v for k, v in self.result.items() if v.failed}

    def __str__(self) -> str:
        text = "\n"
        for k, r in self.result.items():
            text += f"{'#' * 40}\n"
            if r.failed:
                text += f"# {k} (failed)\n"
            else:
                text += f"# {k} (succeeded)\n"
            text += f"{'#' * 40}\n"
            for sub_r in r:
                text += f"**** {sub_r.name}\n"
                text += f"{sub_r}\n"
        return text


class NornirSubTaskError(Exception):
    """Raised by nornir when a sub task managed by :meth:`nornir.core.Task.run` has failed."""

    def __init__(self, task: Task, result: Result) -> None:
        self.task = task
        self.result = result

    def __str__(self) -> str:
        return f"Subtask: {self.task} (failed)\n"


class TaskInterruptedError(BaseException):
    """Base of the errors that stop a host's task before it finishes.

    It subclasses :class:`BaseException`, like :class:`asyncio.CancelledError`, so that an
    ``except Exception`` block in a task does not stop a cancellation or a deadline.

    Arguments:
        host_name: Name of the host whose task was interrupted
        task_name: Name of the interrupted task
        started: ``False`` when the host was recorded before its task started

    """

    def __init__(self, host_name: str, task_name: str, started: bool = True) -> None:
        self.host_name = host_name
        self.task_name = task_name
        self.started = started
        super().__init__(self._message())

    def _message(self) -> str:
        return f"Task {self.task_name!r} on host {self.host_name!r} was interrupted."

    def _arguments(self) -> tuple[object, ...]:
        return (self.host_name, self.task_name, self.started)

    def __reduce__(self) -> tuple[type[TaskInterruptedError], tuple[object, ...]]:
        return (type(self), self._arguments())

    def fresh(self) -> TaskInterruptedError:
        """Return a new instance with the same fields, to raise without changing this one.

        Returns:
            The new instance, without a traceback.

        """
        return copy.copy(self)


class TaskCancelledError(TaskInterruptedError):
    """Recorded for a host whose run was cancelled before its task finished."""

    def _message(self) -> str:
        if self.started:
            return f"Task {self.task_name!r} on host {self.host_name!r} was cancelled."
        return (
            f"Task {self.task_name!r} on host {self.host_name!r} was cancelled before it started."
        )


class TaskTimeoutError(TaskInterruptedError):
    """Recorded for a host that passed its per-host deadline or the run deadline.

    Arguments:
        host_name: Name of the host whose task was interrupted
        task_name: Name of the interrupted task
        timeout: The deadline that passed, in seconds
        scope: ``"host"`` for the per-host deadline, ``"run"`` for the run deadline
        started: ``False`` when the task of the host had not begun when the deadline
            passed

    """

    def __init__(
        self,
        host_name: str,
        task_name: str,
        timeout: float,
        scope: Literal["host", "run"],
        started: bool = True,
    ) -> None:
        self.timeout = timeout
        self.scope = scope
        super().__init__(host_name, task_name, started)

    def _arguments(self) -> tuple[object, ...]:
        return (self.host_name, self.task_name, self.timeout, self.scope, self.started)

    def _message(self) -> str:
        subject = f"Task {self.task_name!r} on host {self.host_name!r}"
        if not self.started:
            deadline = "its per-host timeout" if self.scope == "host" else "the run timeout"
            return f"{subject} did not start before {deadline} of {self.timeout:g} seconds."
        if self.scope == "host":
            return f"{subject} exceeded its per-host timeout of {self.timeout:g} seconds."
        return f"{subject} exceeded the run timeout of {self.timeout:g} seconds."


class RunnerCapabilityError(Exception):
    """Raised when the configured runner does not support the requested entry point.

    Arguments:
        runner_name: Class name of the runner
        capability: The entry point that was requested: ``submit``, ``stream``,
            ``asubmit``, ``astream``, ``run_operation``, ``submit_operation``,
            ``arun_operation`` or ``asubmit_operation``
        background: ``True`` when the runner supports streaming but not background runs

    """

    def __init__(self, runner_name: str, capability: str, background: bool = False) -> None:
        self.runner_name = runner_name
        self.capability = capability
        self.background = background
        if background:
            live = "run_operation" if capability == "submit_operation" else "stream"
            message = (
                f"{runner_name} does not support background runs ({capability!r}) because it "
                f"runs every task on the caller's thread. Use {live!r} to consume the run "
                "live, or use ThreadedRunner."
            )
        elif capability in {"asubmit", "astream", "arun_operation", "asubmit_operation"}:
            message = (
                f"{runner_name} does not support {capability!r}. Implement "
                "AsyncStreamingRunner, or use arun()."
            )
        else:
            message = (
                f"{runner_name} does not support {capability!r}. Implement StreamingRunner, "
                "or use run()."
            )
        super().__init__(message)

    def __reduce__(self) -> tuple[type[RunnerCapabilityError], tuple[str, str, bool]]:
        return (type(self), (self.runner_name, self.capability, self.background))


def _rebuild_operation_error(
    cls: type[OperationError], args: tuple[Any, ...], state: dict[str, Any] | None = None
) -> OperationError:
    """Build an error of class ``cls`` with ``args`` and ``state``, without its constructor.

    Returns:
        The rebuilt error.

    """
    error = BaseException.__new__(cls)
    error.args = args
    if state is not None:
        # Older pickles pass the instance dictionary as a constructor argument.
        error.__dict__.update(state)
    return error


def _with_operation(error: OperationError, message: str) -> str:
    """Put the Operation, the host, the platform and the task before ``message``.

    Returns:
        ``message`` after the part of the context that is known.

    """
    if error.operation is None:
        return message
    subject = f"operation {error.operation!r}"
    if error.host_name is not None:
        subject += f" on host {error.host_name!r}"
    details = [
        f"{label} {value!r}"
        for label, value in (("platform", error.platform), ("task", error.task_name))
        if value is not None
    ]
    if details:
        subject += f" ({', '.join(details)})"
    return f"{subject}: {message}"


class OperationError(Exception):
    """Base class of the errors raised by Operations.

    Copy and pickle restore the instance dictionary and slots without calling the
    subclass constructor. The stored values must support the requested operation.

    Arguments:
        operation: Name of the Operation. A task that implements an Operation can give
            ``None``: Nornir sets the name of the Operation that runs when the task
            raises the error
        message: Text of the error

    Nornir also records where the error comes from, on every error that fails a host
    while an Operation runs. Each attribute is ``None`` until it is known, and a value
    the task gave is kept:

    - ``host_name``: name of the host in the inventory
    - ``platform``: platform the task was selected for
    - ``connection``: name of the connection the task was selected for
    - ``task_name``: module and qualified name of the task selected for the host

    """

    host_name: str | None = None
    platform: str | None = None
    connection: str | None = None
    task_name: str | None = None

    def __init__(self, operation: str | None, message: str) -> None:
        self.operation = operation
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        if sys.version_info >= (3, 11):
            state = self.__getstate__()
        else:
            # Python 3.10 has no default object.__getstate__. Read the descriptors
            # directly so private slots and slots inherited from a base are included.
            slots = {
                name: descriptor.__get__(self)
                for base in type(self).__mro__
                for name, descriptor in vars(base).items()
                if isinstance(descriptor, MemberDescriptorType) and hasattr(self, name)
            }
            state = (self.__dict__, slots)
        return (_rebuild_operation_error, (type(self), self.args), state)

    def __setstate__(
        self, state: dict[str, Any] | tuple[dict[str, Any] | None, dict[str, Any]] | None
    ) -> None:
        if isinstance(state, tuple):
            attributes, slots = state
            for name, value in slots.items():
                setattr(self, name, value)
        else:
            attributes = state
        if attributes is not None:
            self.__dict__.update(attributes)


class OperationUnsupportedInputError(OperationError):
    """Raised by a task that cannot do what an input field of its Operation asks.

    A task raises it instead of ignoring the field or changing its value, for example
    when a platform reverts a commit only after a multiple of 60 seconds. Only the host
    of the task fails, and the caller reads ``field`` to decide what to do.

    Arguments:
        field: Name of the input field
        reason: Why the task cannot do what the field asks
        operation: Name of the Operation; Nornir sets it when the task raises the error

    """

    def __init__(self, field: str, reason: str, *, operation: str | None = None) -> None:
        self.field = field
        self.reason = reason
        super().__init__(operation, f"cannot honor input {field!r}: {reason}")

    def __str__(self) -> str:
        return _with_operation(self, super().__str__())


class OperationDeviceRejectedError(OperationError):
    """Raised by a task when the device rejects the action of its Operation.

    A subclass names the rejected action in ``action``, for example
    ``action = "the commit"``.

    Arguments:
        device_output: What the device returned, when it is known
        operation: Name of the Operation; Nornir sets it when the task raises the error

    """

    action: ClassVar[str] = "the action"

    def __init__(self, device_output: str | None = None, *, operation: str | None = None) -> None:
        self.device_output = device_output
        message = f"the device rejected {self.action}"
        if device_output is not None:
            message += f"\n{device_output}"
        super().__init__(operation, message)

    def __str__(self) -> str:
        return _with_operation(self, super().__str__())


class OperationInputError(OperationError):
    """Raised when the input of an Operation cannot be built or validated.

    Raised by ``run_operation`` for a static ``params``, or for one host when ``params``
    is a callable; the host's result then carries it.
    """

    def __init__(self, operation: str, reason: str, host_name: str | None = None) -> None:
        self.reason = reason
        self.host_name = host_name
        where = f" on host {host_name!r}" if host_name is not None else ""
        super().__init__(operation, f"invalid input for operation {operation!r}{where}: {reason}")


class OperationOutputError(OperationError):
    """Raised for one host when its task returns a value of the wrong type."""

    task_name: str
    host_name: str

    def __init__(
        self,
        operation: str,
        task_name: str,
        returned_type: str,
        expected_type: str,
        host_name: str,
    ) -> None:
        self.task_name = task_name
        self.returned_type = returned_type
        self.expected_type = expected_type
        self.host_name = host_name
        super().__init__(
            operation,
            f"task {task_name!r} for operation {operation!r} on host {host_name!r} returned "
            f"{returned_type!r}, expected {expected_type!r}.",
        )


class OperationNotRegisteredError(OperationError):
    """Raised when no task is registered for an Operation, a platform and a connection.

    ``kind`` is the kind of task that was requested, ``sync`` or ``async``, or ``None``
    when a lookup accepts either. ``registered`` lists the available tasks in
    ``platform.connection (kind)`` format. For a host with no platform, ``platform`` is
    ``None`` and the message says so.
    """

    connection: str

    def __init__(
        self,
        operation: str,
        platform: str | None,
        connection: str,
        registered: tuple[str, ...] = (),
        host_name: str | None = None,
        kind: str | None = None,
    ) -> None:
        self.kind = kind
        self.platform = platform
        self.connection = connection
        self.registered = tuple(registered)
        self.host_name = host_name
        if platform is None:
            subject = f"host {host_name!r}" if host_name is not None else "the host"
            message = (
                f"{subject} has no platform, so no task can be selected for operation "
                f"{operation!r}."
            )
        else:
            known = ", ".join(self.registered) if self.registered else "none"
            where = f" (host {host_name!r})" if host_name is not None else ""
            message = (
                f"no {f'{kind} task' if kind else 'task'} registered for operation {operation!r} "
                f"on platform {platform!r} with connection {connection!r}{where}. "
                f"Registered for {operation!r}, sync or async: {known}."
            )
        super().__init__(operation, message)


class OperationAmbiguousRegistrationError(OperationError):
    """Raised when a lookup without a kind finds both a sync and an async task."""

    platform: str
    connection: str

    def __init__(self, operation: str, platform: str, connection: str) -> None:
        self.platform = platform
        self.connection = connection
        super().__init__(
            operation,
            f"both sync and async tasks are registered for operation {operation!r} "
            f"on platform {platform!r} with connection {connection!r}. "
            'Pass kind="sync" or kind="async" to select a task.',
        )


class OperationAlreadyRegisteredError(OperationError):
    """Raised when a registration conflicts with an existing one.

    Arguments:
        operation: Name of the Operation
        key: ``<operation>.<platform>.<connection>`` for a task, ``None`` for a contract
        existing: Source of the registration already in place
        new: Source of the rejected registration
        kind: ``sync`` or ``async`` for a task, ``None`` for a contract

    """

    def __init__(
        self, operation: str, key: str | None, existing: str, new: str, kind: str | None = None
    ) -> None:
        self.kind = kind
        self.key = key
        self.existing = existing
        self.new = new
        if key is None:
            message = (
                f"operation name {operation!r} is already defined by {existing}; "
                f"cannot define {new}."
            )
        else:
            task = f"{kind} task" if kind else "task"
            message = (
                f"cannot register {new} as the {task} for {key}: {existing} already "
                f"registered it. Pass replace=True with the {task} to use instead."
            )
        super().__init__(operation, message)


class OperationConnectionNotSetError(OperationError):
    """Raised when an Operation is run with no connection given or configured."""

    def __init__(self, operation: str) -> None:
        super().__init__(
            operation,
            f"no connection for operation {operation!r}: pass connection= or set "
            "core.operation_connection.",
        )


class OperationEntryPointError(OperationError):
    """Raised when an installed distribution declares an invalid Operation entry point.

    The entry point has an invalid name or value, or its module cannot be imported. The
    error is raised when the Operation it names is looked up, not when the entry points
    are loaded.

    Arguments:
        operation: Name of the Operation the entry point names
        distribution: Name of the distribution that declares the entry point
        entry_point: Name of the entry point
        reason: What is wrong with the entry point

    """

    def __init__(self, operation: str, distribution: str, entry_point: str, reason: str) -> None:
        self.distribution = distribution
        self.entry_point = entry_point
        self.reason = reason
        super().__init__(
            operation,
            f"distribution {distribution!r} declares entry point {entry_point!r}: {reason}",
        )


class OperationContractNotFoundError(OperationError):
    """Raised when an Operation is run by a name that no Operation class defines."""

    def __init__(self, operation: str, registered: tuple[str, ...] = ()) -> None:
        self.registered = tuple(registered)
        known = ", ".join(self.registered) if self.registered else "none"
        super().__init__(
            operation,
            f"no Operation named {operation!r} is defined. Known Operations: {known}.",
        )


class NornirNoValidInventoryError(Exception):
    """Raised when :meth:`nornir.plugins.inventory.parse` cannot load a valid inventory."""


class ConflictingConfigurationWarning(UserWarning):
    pass
