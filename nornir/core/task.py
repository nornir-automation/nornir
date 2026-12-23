from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import sys
import traceback
from collections.abc import AsyncGenerator, Generator
from typing import TYPE_CHECKING, Any, Generic, TypeAlias, cast, overload

from nornir.core.exceptions import (
    AsyncTaskOnSyncRunError,
    NornirExecutionError,
    NornirSubTaskError,
    SyncTaskOnAsyncRunError,
    TaskInterruptedError,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Coroutine, Iterator, Mapping

    # The default lets a bare ``Result`` mean ``Result[Any]`` for the type checker. It is
    # declared only here, so ``typing_extensions`` is never imported at runtime.
    from typing_extensions import TypeVar

    from nornir.core import Nornir
    from nornir.core.inventory import Host
    from nornir.core.operations import Operation
    from nornir.core.processor import Processors
    from nornir.core.run import _HostState

    T = TypeVar("T", default=Any)
else:
    from typing import TypeVar

    T = TypeVar("T")

_ResultT = TypeVar("_ResultT")
_InT = TypeVar("_InT")
_OutT = TypeVar("_OutT")

logger = logging.getLogger(__name__)
DEFAULT_SEVERITY_LEVEL = logging.INFO


def _raise_unresolved(error: BaseException | None) -> None:
    """Raise the error kept while the task was selected, if any.

    Raises:
        BaseException: the kept error

    """
    if error is not None:
        raise error


def _cancellation_requested() -> bool:
    """Return whether the running asyncio task is being cancelled.

    A ``CancelledError`` can also be raised by a task's own code, for example when it
    cancels a helper it started and awaits it. From Python 3.11 ``Task.cancelling()``
    tells the two apart. Python 3.10 cannot, so every ``CancelledError`` counts as a
    cancellation there and the runner makes the distinction per host instead.

    Returns:
        ``True`` when the current asyncio task has a pending cancellation request.

    """
    if sys.version_info < (3, 11):
        return True
    current = asyncio.current_task()
    return current is None or current.cancelling() > 0


def _is_async_task(task: Callable[..., Any]) -> bool:
    """Return whether a task callable is asynchronous: a coroutine or an async generator.

    Returns:
        Whether the callable is implemented asynchronously.

    """
    while isinstance(task, functools.partial):
        task = task.func
    call = type(task).__call__
    return any(
        check(candidate)
        for check in (inspect.iscoroutinefunction, inspect.isasyncgenfunction)
        for candidate in (task, call)
    )


def _uncancel_current_task() -> None:
    """Clear the cancellation request that the runner turned into a recorded interruption."""
    current = asyncio.current_task()
    uncancel = getattr(current, "uncancel", None)  # asyncio.Task.uncancel exists from 3.11
    if callable(uncancel):
        uncancel()


def _get_task_name(task: Callable[..., Any], name: str | None = None) -> str:
    """Return a safe name for task mismatch diagnostics.

    Returns:
        The explicit name, callable name, or callable type name.

    """
    if name is not None:
        return name
    try:
        task_name = getattr(task, "__name__", None)
    except Exception:
        task_name = None
    return task_name if isinstance(task_name, str) else type(task).__name__


class Task:
    """Wrapper around a function that has to be run against multiple devices.

    You won't probably have to deal with this class yourself as
    :meth:`nornir.core.Nornir.run` will create it automatically.

    Arguments:
        task (callable): function or callable we will be calling
        name (``string``): name of task, defaults to ``task.__name__``
        severity_level (logging.LEVEL): Severity level associated to the task
        **kwargs: Parameters that will be passed to the ``task``

    Attributes:
        task (callable): function or callable we will be calling
        name (``string``): name of task, defaults to ``task.__name__``
        params: Parameters that will be passed to the ``task``.
        self.results (:obj:`nornir.core.task.MultiResult`): Intermediate results
        host (:obj:`nornir.core.inventory.Host`): Host we are operating with. Populated right
          before calling the ``task``
        nornir(:obj:`nornir.core.Nornir`): Populated right before calling
          the ``task``
        severity_level (logging.LEVEL): Severity level associated to the task

    """

    def __init__(
        self,
        task: Callable[..., Any],
        nornir: Nornir,
        global_dry_run: bool,
        processors: Processors,
        name: str | None = None,
        severity_level: int = DEFAULT_SEVERITY_LEVEL,
        parent_task: Task | None = None,
        **kwargs: str,
    ) -> None:
        self.task = task
        self.nornir = nornir
        self.name = name or task.__name__
        self.global_dry_run = global_dry_run
        self.parent_task = parent_task
        self.params = kwargs
        self.results = MultiResult(self.name)
        self.severity_level = severity_level
        self.processors = processors
        self._host_state: _HostState | None = None

    def copy(self) -> Task:
        """Return a copy of this task with no host and no results yet.

        :py:meth:`start` records the host it ran against and the results it produced on
        the task object itself, so the runners hand each host its own copy rather than
        sharing one task across hosts.

        Returns:
            :obj:`Task`: A task with the same callable, parameters, processors and
            severity level as ``self``.

        """
        return Task(
            self.task,
            self.nornir,
            self.global_dry_run,
            self.processors,
            self.name,
            self.severity_level,
            self.parent_task,
            **self.params,
        )

    def __repr__(self) -> str:
        return self.name

    def checkpoint(self) -> None:
        """Stop the task here if its run was cancelled or a deadline has passed.

        Raises :class:`~nornir.core.exceptions.TaskCancelledError` or
        :class:`~nornir.core.exceptions.TaskTimeoutError`, which subclass
        :class:`BaseException` so that ``except Exception`` does not catch them. The
        error is raised once per host: later checkpoints, such as the subtasks of a
        cleanup in a ``finally`` block, run normally, and the host's result still
        records the interruption. Outside a run started with a streaming runner, it does
        nothing.

        Every ``yield`` of a progress-reporting task, the start of every subtask and the
        return of every subtask are checkpoints too.
        """
        if self._host_state is not None:
            self._host_state.check()

    def _recorded_before_begin(self) -> MultiResult | None:
        """Return the host's results if the runner recorded it before this task began.

        A deadline can pass after the runner starts a host and before its task begins.
        The host is then recorded as not started, and its task must not run.

        Returns:
            The recorded results, or ``None`` if the task may run.

        """
        state = self._host_state
        if self.parent_task is None and state is not None and not state.begin():
            return state.results
        return None

    def _begin(self, host: Host) -> None:
        self.host = host
        if self.parent_task is not None:
            self.checkpoint()
            self.processors.subtask_instance_started(self, host)
        else:
            self.processors.task_instance_started(self, host)

    def _prepare_exception(self, exception: BaseException) -> BaseException:
        """Prepare the exception before formatting its traceback.

        Returns:
            The exception to record.

        """
        return exception

    def _result_from_exception(self, exception: BaseException) -> Result:
        exception = self._prepare_exception(exception)
        traceback_text = "".join(traceback.format_exception(exception))
        logger.error("Host %r: task %r failed", self.host.name, self.name, exc_info=exception)
        result = str(exception) if isinstance(exception, NornirSubTaskError) else traceback_text
        return Result(self.host, exception=exception, result=result, failed=True)

    def _result_from_interruption(self, interruption: TaskInterruptedError) -> Result:
        logger.info("Host %r: task %r interrupted: %s", self.host.name, self.name, interruption)
        return Result(self.host, exception=interruption, result=str(interruption), failed=True)

    def _resolve_call(self, host: Host, asynchronous: bool) -> None:
        """Prepare ``self.task`` and ``self.params`` before the host's task begins.

        Called before ``task_instance_started``, so processors receive the task that runs.
        An exception raised here is kept and raised inside the ``try`` that calls the
        task, so it becomes the host's failed result. A plain task needs nothing.

        Arguments:
            host: The host the task runs for
            asynchronous: Whether the task is about to run on the asynchronous path

        """

    async def _aresolve_call(self, host: Host) -> None:
        """Prepare ``self.task`` and ``self.params`` on the asynchronous path.

        As :meth:`_resolve_call`, which it calls by default; it may await.
        """
        self._resolve_call(host, asynchronous=True)

    def _resolve(self, host: Host) -> Exception | None:
        """Run :meth:`_resolve_call` for ``host``.

        Returns:
            The exception it raised, to raise when the task begins, or ``None``.

        """
        self.host = host
        try:
            self._resolve_call(host, asynchronous=False)
        except Exception as e:
            return e
        return None

    async def _aresolve(self, host: Host) -> BaseException | None:
        """Run :meth:`_aresolve_call` for ``host``.

        Returns:
            The exception it raised, to raise when the task begins, or ``None``.

        Raises:
            asyncio.CancelledError: the host was cancelled while its input was built

        """
        self.host = host
        try:
            await self._aresolve_call(host)
        except asyncio.CancelledError as e:
            if _cancellation_requested():
                raise
            return e
        except Exception as e:
            return e
        return None

    def _check_result(self, result: Result) -> Result:
        """Return the top-level result of the host, checked; a plain task keeps it as is.

        Returns:
            The result to record.

        """
        return result

    def _to_result(self, host: Host, value: Any) -> Result:
        result = value if isinstance(value, Result) else Result(host=host, result=value)
        return self._check_result(result) if self.parent_task is None else result

    def _finish(self, host: Host, result: Result) -> MultiResult:
        state = self._host_state if self.parent_task is None else None
        if state is not None:
            claimed, interruption = state.claim()
            if not claimed:
                logger.debug(
                    "Host %r: dropping the result of task %r, already recorded",
                    host.name,
                    self.name,
                )
                return cast("MultiResult", state.results)
            if interruption is not None and not isinstance(result.exception, TaskInterruptedError):
                result = self._result_from_interruption(interruption)
        result.name = self.name

        if result.severity_level == DEFAULT_SEVERITY_LEVEL:
            if result.failed:
                result.severity_level = logging.ERROR
            else:
                result.severity_level = self.severity_level

        self.results.insert(0, result)
        if self.parent_task is not None:
            # A host recorded by the runner (deadline) gets no further event from its thread.
            if self._host_state is None or not self._host_state.is_recorded():
                self.processors.subtask_instance_completed(self, host, self.results)
        else:
            self.processors.task_instance_completed(self, host, self.results)
            if state is not None:
                state.published(self.results)
        return self.results

    def start(self, host: Host) -> MultiResult:
        """Run the task for the given host.

        A task that is a generator (a ``def`` with ``yield``) reports each yielded value
        as a :class:`PartialResult`; its ``return`` value is its final result.

        Arguments:
            host (:obj:`nornir.core.inventory.Host`): Host we are operating with. Populated right
              before calling the ``task``

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the task and its subtasks

        """
        steps = self._start_steps(host)
        while True:
            try:
                next(steps)
            except StopIteration as stop:
                return cast("MultiResult", stop.value)

    def _start_steps(self, host: Host) -> Generator[None, None, MultiResult]:
        """Run the task, yielding after each partial result of a top-level generator task.

        Returns:
            The results of the task and its subtasks, as the value of the generator.

        Raises:
            TaskInterruptedError: a subtask was interrupted; the parent receives it

        """
        unresolved = self._resolve(host)
        if (recorded := self._recorded_before_begin()) is not None:
            return recorded
        self._begin(host)
        try:
            logger.debug("Host %r: running task %r", self.host.name, self.name)
            _raise_unresolved(unresolved)
            r = self.task(self, **self.params)
            if inspect.isgenerator(r):
                r = yield from self._drive(cast("Generator[Any, None, Any]", r))
        except TaskInterruptedError as e:
            r = self._result_from_interruption(e)
            if self.parent_task is not None:
                self._finish(host, r)
                raise
        except Exception as e:
            r = self._result_from_exception(e)
        else:
            r = self._to_result(host, r)
        return self._finish(host, r)  # noqa: B901 - read through yield from by start()

    def _report(self, value: Any) -> None:
        partial = value if isinstance(value, PartialResult) else PartialResult(self.host, value)
        partial.name = self.name
        if self._host_state is not None and self._host_state.is_recorded():
            return
        self.processors.task_instance_progress(self, self.host, partial)
        if self._host_state is not None:
            self._host_state.publish(partial)

    def _drive(self, generator: Generator[Any, None, Any]) -> Generator[None, None, Any]:
        """Drive a generator task; each ``yield`` is a checkpoint.

        A yielded :class:`Result` ends the task with that result.

        Returns:
            The generator's return value, or the yielded :class:`Result`.

        """
        interruption: TaskInterruptedError | None = None
        while True:
            try:
                value = next(generator) if interruption is None else generator.throw(interruption)
            except StopIteration as stop:
                return stop.value
            interruption = None
            if isinstance(value, Result):
                generator.close()
                return value  # noqa: B901 - the task's result, read through yield from
            self._report(value)
            if self.parent_task is None:
                yield
            if self._host_state is not None:
                interruption = self._host_state.pending_interruption()

    async def _adrive(self, generator: AsyncGenerator[Any, None]) -> Any:
        """Drive an async generator task; each ``yield`` is a checkpoint.

        An async generator cannot ``return`` a value, so a yielded :class:`Result` ends
        the task with that result.

        Returns:
            The yielded :class:`Result`, or ``None``.

        """
        interruption: TaskInterruptedError | None = None
        try:
            while True:
                try:
                    if interruption is None:
                        value = await generator.__anext__()
                    else:
                        value = await generator.athrow(interruption)
                except StopAsyncIteration:
                    return None
                interruption = None
                if isinstance(value, Result):
                    return value
                self._report(value)
                if self._host_state is not None:
                    interruption = self._host_state.pending_interruption()
        finally:
            await generator.aclose()

    async def astart(self, host: Host) -> MultiResult:
        """Run the asynchronous task for the given host.

        Arguments:
            host (:obj:`nornir.core.inventory.Host`): Host we are operating with. Populated right
              before calling the ``task``

        An async generator task (``async def`` with ``yield``) reports each yielded value
        as a :class:`PartialResult` and ends by yielding its final :class:`Result`.

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the task and its subtasks

        Raises:
            asyncio.CancelledError: the awaiting coroutine was cancelled from outside the
                run; nothing is recorded
            TaskInterruptedError: a subtask was interrupted; the parent receives it

        """
        unresolved = await self._aresolve(host)
        if (recorded := self._recorded_before_begin()) is not None:
            return recorded
        self._begin(host)
        try:
            _raise_unresolved(unresolved)
            r = await self._acall()
        except TaskInterruptedError as e:
            r = self._result_from_interruption(e)
            if self.parent_task is not None:
                self._finish(host, r)
                raise
        except asyncio.CancelledError as e:
            state = self._host_state
            interruption = state.pending_interruption() if state is not None else None
            if interruption is not None:
                _uncancel_current_task()
                r = self._result_from_interruption(interruption)
                if self.parent_task is not None:
                    self._finish(host, r)
                    raise interruption from None
            elif _cancellation_requested():
                # A genuine cancellation propagates without a result.
                raise
            else:
                # A CancelledError the task raised itself, while nothing cancelled it,
                # fails only this host.
                r = self._result_from_exception(e)
        except Exception as e:
            r = self._result_from_exception(e)
        else:
            r = self._to_result(host, r)
        return self._finish(host, r)

    async def _acall(self) -> Any:
        logger.debug("Host %r: running task %r", self.host.name, self.name)
        call = self.task(self, **self.params)
        if inspect.isasyncgen(call):
            return await self._adrive(cast("AsyncGenerator[Any, None]", call))
        return await call

    def _record_unrequested_cancellation(
        self, host: Host, error: asyncio.CancelledError
    ) -> MultiResult:
        """Record a ``CancelledError`` nobody requested as this host's failed result.

        Used by the asyncio runner for a host it did not cancel, which on Python 3.10
        is the only way to tell a task's own ``CancelledError`` from a cancellation.
        The start event was already emitted by :py:meth:`astart`.

        Returns:
            :obj:`nornir.core.task.MultiResult`: The failed results for the host.

        """
        return self._finish(host, self._result_from_exception(error))

    def _create_subtask(self, task: Callable[..., Any], kwargs: dict[str, Any]) -> Task:
        if "severity_level" not in kwargs:
            kwargs["severity_level"] = self.severity_level
        subtask = Task(
            task,
            self.nornir,
            global_dry_run=self.global_dry_run,
            processors=self.processors,
            parent_task=self,
            **kwargs,
        )
        subtask._host_state = self._host_state
        return subtask

    def _append_subtask_results(self, result: MultiResult) -> None:
        if result:
            self.results.append(result[0] if len(result) == 1 else cast("Result", result))

    def _record_subtask_result(self, task: Task, result: MultiResult) -> MultiResult:
        # Record first: a subtask that finished made its change, even if the host was
        # interrupted meanwhile.
        self._append_subtask_results(result)
        self.checkpoint()
        if result.failed:
            # Without this we will keep running the grouped task
            raise NornirSubTaskError(task=task, result=result)
        return result

    @overload
    def run(
        self, task: Callable[..., Generator[PartialResult, Any, Result[_ResultT]]], **kwargs: Any
    ) -> MultiResult[_ResultT]: ...
    @overload
    def run(self, task: Callable[..., Iterator[Any]], **kwargs: Any) -> MultiResult[Any]: ...
    @overload
    def run(
        self, task: Callable[..., Result[_ResultT]], **kwargs: Any
    ) -> MultiResult[_ResultT]: ...
    @overload
    def run(
        self, task: Callable[..., Result[_ResultT] | None], **kwargs: Any
    ) -> MultiResult[_ResultT | None]: ...
    @overload
    def run(self, task: Callable[..., _ResultT], **kwargs: Any) -> MultiResult[_ResultT]: ...
    def run(self, task: Callable[..., Any], **kwargs: Any) -> MultiResult:
        """Call a task from within a task.

        For instance::

            def grouped_tasks(task):
                task.run(my_first_task)
                task.run(my_second_task)

            nornir.run(grouped_tasks)

        This method will ensure the subtask is run only for the host in the current thread.

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the subtask and its own subtasks

        Raises:
            Exception: the ``host`` attribute has not been set, which happens when calling
                this from outside a nested task
            nornir.core.exceptions.AsyncTaskOnSyncRunError: the subtask is asynchronous
            nornir.core.exceptions.NornirSubTaskError: the subtask failed
            nornir.core.exceptions.TaskInterruptedError: the host's run was cancelled or
                passed a deadline while the subtask ran

        """
        if not self.host:
            msg = (
                "You have to call this after setting host and nornir attributes. ",
                "You probably called this from outside a nested task",
            )
            raise Exception(msg)

        if _is_async_task(task):
            raise AsyncTaskOnSyncRunError(_get_task_name(task, kwargs.get("name")))

        run_task = self._create_subtask(task, kwargs)
        try:
            r = run_task.start(self.host)
        except TaskInterruptedError:
            self._append_subtask_results(run_task.results)
            raise
        return self._record_subtask_result(run_task, r)

    @overload
    async def arun(
        self,
        task: Callable[..., AsyncGenerator[PartialResult | Result[_ResultT], Any]],
        **kwargs: Any,
    ) -> MultiResult[_ResultT]: ...
    @overload
    async def arun(
        self, task: Callable[..., AsyncIterator[Any]], **kwargs: Any
    ) -> MultiResult[Any]: ...
    @overload
    async def arun(
        self, task: Callable[..., Coroutine[Any, Any, Result[_ResultT]]], **kwargs: Any
    ) -> MultiResult[_ResultT]: ...
    @overload
    async def arun(
        self, task: Callable[..., Coroutine[Any, Any, Result[_ResultT] | None]], **kwargs: Any
    ) -> MultiResult[_ResultT | None]: ...
    @overload
    async def arun(
        self, task: Callable[..., Coroutine[Any, Any, _ResultT]], **kwargs: Any
    ) -> MultiResult[_ResultT]: ...
    async def arun(
        self,
        task: Callable[..., Coroutine[Any, Any, Any] | AsyncIterator[Any]],
        **kwargs: Any,
    ) -> MultiResult:
        """Call an asynchronous task from within an asynchronous task.

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the subtask and its own subtasks

        Raises:
            Exception: the ``host`` attribute has not been set, which happens when calling
                this from outside a nested task
            nornir.core.exceptions.SyncTaskOnAsyncRunError: the subtask is synchronous
            nornir.core.exceptions.NornirSubTaskError: the subtask failed
            nornir.core.exceptions.TaskInterruptedError: the host's run was cancelled or
                passed a deadline while the subtask ran

        """
        if not self.host:
            msg = (
                "You have to call this after setting host and nornir attributes. ",
                "You probably called this from outside a nested task",
            )
            raise Exception(msg)

        if not _is_async_task(task):
            raise SyncTaskOnAsyncRunError(_get_task_name(task, kwargs.get("name")))

        run_task = self._create_subtask(task, kwargs)
        try:
            r = await run_task.astart(self.host)
        except TaskInterruptedError:
            self._append_subtask_results(run_task.results)
            raise
        return self._record_subtask_result(run_task, r)

    @overload
    def run_operation(
        self,
        operation: type[Operation[_InT, _OutT]],
        params: _InT | Mapping[str, Any] | None = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult[_OutT]: ...
    @overload
    def run_operation(
        self,
        operation: str,
        params: Any = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult[Any]: ...
    def run_operation(
        self,
        operation: type[Operation[Any, Any]] | str,
        params: Any = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult:
        """Run an Operation from within a task, for the host of this task.

        The host runs the synchronous task registered for the Operation, the platform of
        the connection and the connection, as with :meth:`nornir.core.Nornir.run_operation`.
        For instance, one task can implement a full configuration change for every
        platform from the Operations of its steps::

            def configure(task: Task, params: ConfigureInput) -> ConfigureOutput:
                task.run_operation(LoadConfig, LoadConfigInput(config=params.config))
                diff = task.run_operation(DiffConfig).result
                ...

        Arguments:
            operation: The Operation class, which types the result, or its name
            params: The input: an instance of the input model, a mapping of its fields,
                or ``None`` for the model's defaults
            connection: Name of the connection. Defaults to the connection of the
                Operation this task runs for, then to ``core.operation_connection``
            name: Name of the subtask, defaults to the name of the Operation
            severity_level: Severity level of the subtask, defaults to the one of this task

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the subtask and its own
            subtasks; the first one holds an instance of the output model

        Raises:
            Exception: the ``host`` attribute has not been set, which happens when calling
                this from outside a nested task
            nornir.core.exceptions.OperationContractNotFoundError: no Operation has the
                given name
            nornir.core.exceptions.OperationConnectionNotSetError: no connection is given,
                inherited or configured
            nornir.core.exceptions.OperationInputError: the input is invalid
            nornir.core.exceptions.NornirSubTaskError: the subtask failed, for example
                because no task is registered for the platform of the host, only an
                asynchronous task is registered, or it returned another type than the
                output model
            nornir.core.exceptions.TaskInterruptedError: the host's run was cancelled or
                passed a deadline while the subtask ran

        """
        run_task = self._create_operation_subtask(
            operation, params, connection, name, severity_level
        )
        try:
            r = run_task.start(self.host)
        except TaskInterruptedError:
            self._append_subtask_results(run_task.results)
            raise
        return self._record_subtask_result(run_task, r)

    @overload
    async def arun_operation(
        self,
        operation: type[Operation[_InT, _OutT]],
        params: _InT | Mapping[str, Any] | None = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult[_OutT]: ...
    @overload
    async def arun_operation(
        self,
        operation: str,
        params: Any = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult[Any]: ...
    async def arun_operation(
        self,
        operation: type[Operation[Any, Any]] | str,
        params: Any = None,
        *,
        connection: str | None = None,
        name: str | None = None,
        severity_level: int | None = None,
    ) -> MultiResult:
        """Run an Operation from within an asynchronous task, for the host of this task.

        The arguments are those of :meth:`run_operation`; the host runs the asynchronous
        task registered for it.

        Returns:
            :obj:`nornir.core.task.MultiResult`: Results of the subtask and its own
            subtasks; the first one holds an instance of the output model

        Raises:
            Exception: the ``host`` attribute has not been set, which happens when calling
                this from outside a nested task
            nornir.core.exceptions.OperationContractNotFoundError: no Operation has the
                given name
            nornir.core.exceptions.OperationConnectionNotSetError: no connection is given,
                inherited or configured
            nornir.core.exceptions.OperationInputError: the input is invalid
            nornir.core.exceptions.NornirSubTaskError: the subtask failed, for example
                because no task is registered for the platform of the host, only a
                synchronous task is registered, or it returned another type than the
                output model
            nornir.core.exceptions.TaskInterruptedError: the host's run was cancelled or
                passed a deadline while the subtask ran

        """
        run_task = self._create_operation_subtask(
            operation, params, connection, name, severity_level
        )
        try:
            r = await run_task.astart(self.host)
        except TaskInterruptedError:
            self._append_subtask_results(run_task.results)
            raise
        return self._record_subtask_result(run_task, r)

    def _create_operation_subtask(
        self,
        operation: type[Operation[Any, Any]] | str,
        params: Any,
        connection: str | None,
        name: str | None,
        severity_level: int | None,
    ) -> Task:
        # Imported here: nornir.core.operations imports this module.
        from nornir.core.operations import _operation_subtask  # noqa: PLC0415

        if not getattr(self, "host", None):
            msg = (
                "You have to call this after setting host and nornir attributes. ",
                "You probably called this from outside a nested task",
            )
            raise Exception(msg)
        return _operation_subtask(self, operation, params, connection, name, severity_level)

    def is_dry_run(self, override: bool | None = None) -> bool:
        """Return whether the current task is a dry run or not.

        Returns:
            ``True`` if the task is a dry run, ``False`` otherwise.

        """
        return override if override is not None else self.global_dry_run


class PartialResult:
    """Intermediate result reported by a task while it runs.

    A task reports one by yielding it. It reaches the run's stream and handle, and the
    processors that define ``task_instance_progress``. It is never stored in the host's
    :class:`MultiResult` and never marks a host as failed.

    Arguments:
        host: The host the task runs for
        result: Any value: a message, a dict
        progress: ``None``, or a fraction between 0 and 1

    Attributes:
        name: Name of the task that yielded it, set when it is reported

    Raises:
        ValueError: ``progress`` is not ``None`` or a number between 0 and 1

    """

    def __init__(self, host: Host, result: Any = None, progress: float | None = None) -> None:
        if progress is not None and (isinstance(progress, bool) or not 0 <= progress <= 1):
            msg = f"progress must be None or a number between 0 and 1, got {progress!r}"
            raise ValueError(msg)
        self.host = host
        self.result = result
        self.progress = progress
        self.name: str | None = None

    def __repr__(self) -> str:
        return f'{self.__class__.__name__}: "{self.name}" {self.result!r}'


class Result(Generic[T]):
    """Result of running individual tasks.

    ``Result[T]`` types ``result`` as ``T`` for the type checker; a bare ``Result`` means
    ``Result[Any]``. The type parameter has no effect at runtime.

    Arguments:
        changed (bool): ``True`` if the task is changing the system
        diff (obj): Diff between state of the system before/after running this task
        result (obj): Result of the task execution, see task's documentation for details
        host (:obj:`nornir.core.inventory.Host`): Reference to the host that lead to this result
        failed (bool): Whether the execution failed or not
        severity_level (logging.LEVEL): Severity level associated to the result of the excecution
        exception (Exception): uncaught exception thrown during the exection of the task (if any)

    Attributes:
        changed (bool): ``True`` if the task is changing the system
        diff (obj): Diff between state of the system before/after running this task
        result (obj): Result of the task execution, see task's documentation for details
        host (:obj:`nornir.core.inventory.Host`): Reference to the host that lead ot this result
        failed (bool): Whether the execution failed or not
        severity_level (logging.LEVEL): Severity level associated to the result of the excecution
        exception (Exception): uncaught exception thrown during the exection of the task (if any)

    """

    def __init__(
        self,
        host: Host | None,
        result: Any = None,
        changed: bool = False,
        diff: str = "",
        failed: bool = False,
        exception: BaseException | None = None,
        severity_level: int = DEFAULT_SEVERITY_LEVEL,
        **kwargs: Any,
    ) -> None:
        self.result: T = result
        self.host = host
        self.changed = changed
        self.diff = diff
        self.failed = failed
        self.exception = exception
        self.name: str | None = None
        self.severity_level = severity_level

        self.stdout: str | None = None
        self.stderr: str | None = None

        for k, v in kwargs.items():
            setattr(self, k, v)

    def __repr__(self) -> str:
        return f'{self.__class__.__name__}: "{self.name}"'

    def __str__(self) -> str:
        if self.exception:
            return str(self.exception)

        return str(self.result)


ResultWithProgress: TypeAlias = Generator[PartialResult, None, Result[T]]
"""Return annotation of a task that reports progress and returns a ``Result[T]``.

The task yields :class:`PartialResult` objects while it runs and returns its final
:class:`Result`, which gives the type of the run's results::

    def upgrade(task: Task, image: str) -> ResultWithProgress[str]:
        yield PartialResult(host=task.host, result="copying", progress=0.5)
        return Result(host=task.host, result=f"running {image}")

``nr.run(task=upgrade)`` is then an ``AggregatedResult[str]``. A bare
``ResultWithProgress`` means ``ResultWithProgress[Any]``. It is a type alias of
:class:`collections.abc.Generator`, for return annotations only.
"""

AsyncResultWithProgress: TypeAlias = AsyncGenerator[PartialResult | Result[T], None]
"""Return annotation of an ``async def`` task that reports progress, ending with a ``Result[T]``.

An async generator cannot return a value, so the task yields its final :class:`Result`
after its :class:`PartialResult` objects::

    async def upgrade(task: Task, image: str) -> AsyncResultWithProgress[str]:
        yield PartialResult(host=task.host, result="copying", progress=0.5)
        yield Result(host=task.host, result=f"running {image}")

``await nr.arun(task=upgrade)`` is then an ``AggregatedResult[str]``. Type checkers do
not check that the task yields a :class:`Result`: a task that ends without one records
``None`` as its result. A bare ``AsyncResultWithProgress`` means
``AsyncResultWithProgress[Any]``. It is a type alias of
:class:`collections.abc.AsyncGenerator`, for return annotations only.
"""


class MultiResult(list[Result], Generic[T]):
    """List-like object with the results of all the subtasks for a particular device/task.

    The first element is the result of the task itself, the others the results of its
    subtasks. ``MultiResult[T]`` types ``result``, read from the first element, as ``T``
    for the type checker; the elements stay ``Result[Any]``, as subtasks return other
    types. A bare ``MultiResult`` means ``MultiResult[Any]``. The type parameter has no
    effect at runtime.

    When the task failed, ``result`` holds the error text instead of a ``T``, so the type
    is only right once ``failed`` is ``False``.
    """

    if TYPE_CHECKING:
        # Read through __getattr__ at runtime; declared here so that it has a type. Read-only,
        # because assigning it would not change the first element, which the processors read.
        @property
        def result(self) -> T:
            """Result of the task itself, read from the first element."""
            ...

    def __init__(self, name: str) -> None:
        self.name = name

    def __getattr__(self, name: str) -> Any:

        # without this pickling breaks
        if name in ["__getstate__", "__setstate__"]:
            return super().__getattribute__(name)

        return getattr(self[0], name)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}: {super().__repr__()}"

    @property
    def failed(self) -> bool:
        """If ``True`` at least a task failed."""
        return any(h.failed for h in self)

    @property
    def changed(self) -> bool:
        """If ``True`` at least a task changed the system."""
        return any(h.changed for h in self)

    def raise_on_error(self) -> None:
        """Raise an exception if at least a task failed.

        Raises:
            nornir.core.exceptions.NornirExecutionError: When at least a task failed

        """
        if self.failed:
            raise NornirExecutionError(self)


class AggregatedResult(dict[str, MultiResult[T]], Generic[T]):
    """Dict-like object that aggregates the results for all devices.

    You can access each individual result by doing ``my_aggr_result["hostname_of_device"]``.

    ``AggregatedResult[T]`` holds ``MultiResult[T]`` values, so
    ``my_aggr_result["hostname_of_device"].result`` is a ``T`` for the type checker. A
    bare ``AggregatedResult`` means ``AggregatedResult[Any]``. The type parameter has no
    effect at runtime.
    """

    def __init__(self, name: str, **kwargs: MultiResult[T]) -> None:
        self.name = name
        super().__init__(**kwargs)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__} ({self.name}): {super().__repr__()}"

    @property
    def failed(self) -> bool:
        """If ``True`` at least a host failed."""
        return any(h.failed for h in self.values())

    @property
    def failed_hosts(self) -> dict[str, MultiResult]:
        """Hosts that failed during the execution of the task.

        The values are bare ``MultiResult`` objects, because the ``result`` of a failed
        task holds the error text, not the type of the task's result.
        """
        return {h: r for h, r in self.items() if r.failed}

    @property
    def changed(self) -> bool:
        """If ``True`` at least a host changed the system."""
        return any([h.changed for h in self.values()])

    def raise_on_error(self) -> None:
        """Raise an exception if at least a task failed.

        Raises:
            nornir.core.exceptions.NornirExecutionError: When at least a task failed

        """
        if self.failed:
            raise NornirExecutionError(self)
