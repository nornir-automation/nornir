"""Operations: actions defined once with a typed input and output, implemented per platform.

An Operation is a contract: a subclass of :class:`Operation` with a ``name``, an input
model and an output model. Implementations are plain tasks, registered for one
``(operation, platform, connection, kind)`` key with :meth:`OperationRegistry.register` or
through the ``nornir.plugins.operation_tasks`` entry-point group. Run an Operation with
:meth:`nornir.core.Nornir.run_operation`; each host runs the task registered for the
platform of the connection and the kind of the run, and returns a result typed with the
output model.

.. rubric:: Design notes

- The task of each host is selected by a private subclass of
  :class:`~nornir.core.task.Task`, not by a dispatcher function passed as the task. The
  selected task is called from the same line of ``Task`` as any other task, so a
  traceback or a debugger shows no extra frame, and processors receive the selected
  task. Deadlines, cancellation, partial results and processors use the code path of
  every other run.
- The task is selected when the host starts, not before the run. A host whose
  selection fails is then recorded as any failed host, and needs no second recording
  path.
- The kind of the run, synchronous or asynchronous, selects the task of each host. A
  host that has only a task of the other kind fails when it starts. Raising before the
  run was rejected: the other hosts can still run.
- One input given for the whole run is built once and shared by every host. It is not
  copied for each host, because a model is not required to support copying.
- The output is checked with ``isinstance()``. Validating it again with
  ``model_validate`` was rejected: it would convert a value of the wrong type and hide a
  mistake in the task.
- :class:`OperationRegistry` is its own class, not a
  :class:`~nornir.core.plugins.register.PluginRegister`: the key is
  ``(operation, platform, connection, kind)``, each registration records where it came from,
  and ``PluginRegister`` has no ``replace`` rule.
- The entry points are loaded the first time the registry is read, not in
  ``InitNornir``. Loading imports every installed implementation module, so a package
  that cannot be imported would otherwise break programs that never run an Operation.
  For the same reason an error is recorded for its Operation name or for its key, and is
  raised only when that name or key is looked up.
- There are two fixed entry-point groups. One group for each Operation was rejected,
  because ``importlib.metadata`` cannot list the groups that share a prefix, and
  :meth:`OperationRegistry.operations` must list every Operation.
- An Operation is run with its own methods, such as ``submit_operation``, and not with
  a ``background=True`` argument, so that each method has one return type.
- The default connection is the ``core.operation_connection`` setting. A new
  ``operations`` section in the configuration was rejected, because it would add a
  keyword argument to ``InitNornir``.
"""

from __future__ import annotations

import copy
import difflib
import importlib.metadata
import inspect
import logging
import re
import sys
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    Literal,
    Protocol,
    TypeAlias,
    TypeVar,
    get_args,
    get_origin,
)

from nornir.core.exceptions import (
    AsyncTaskOnSyncRunError,
    OperationAlreadyRegisteredError,
    OperationAmbiguousRegistrationError,
    OperationConnectionNotSetError,
    OperationContractNotFoundError,
    OperationEntryPointError,
    OperationError,
    OperationInputError,
    OperationNotRegisteredError,
    OperationOutputError,
    SyncTaskOnAsyncRunError,
)
from nornir.core.task import (
    DEFAULT_SEVERITY_LEVEL,
    PartialResult,
    Result,
    Task,
    _get_task_name,
    _is_async_task,
)

if TYPE_CHECKING:
    from nornir.core import Nornir
    from nornir.core.inventory import Host
    from nornir.core.processor import Processors

logger = logging.getLogger(__name__)

InT = TypeVar("InT")
OutT = TypeVar("OutT")
_InT_contra = TypeVar("_InT_contra", contravariant=True)
_OutT_co = TypeVar("_OutT_co", covariant=True)

_TaskOutput: TypeAlias = (
    OutT
    | Result[OutT]
    | Awaitable[OutT | Result[OutT]]
    | Generator[PartialResult, None, OutT | Result[OutT]]
    | AsyncGenerator[PartialResult | Result[OutT], None]
)


class _OperationTaskCallable(Protocol[_InT_contra, _OutT_co]):
    """A task that implements an Operation, for the type checker.

    The task receives the input model as ``params`` and returns the output model, a
    ``Result`` that holds it, or the asynchronous or progress-reporting form of either.
    """

    def __call__(self, task: Task, /, params: _InT_contra) -> _TaskOutput[_OutT_co]: ...


OPERATIONS_GROUP = "nornir.plugins.operations"
"""Entry-point group of Operation classes; the entry-point name is the Operation name."""

OPERATION_TASKS_GROUP = "nornir.plugins.operation_tasks"
"""Entry-point group of implementations, named ``<operation>.<platform>.<connection>[.<kind>]``."""


class Operation(Generic[InT, OutT]):
    """A contract with a typed input and a typed output, and no vendor logic.

    Subclass it with the two model classes as type arguments and set ``name``::

        @dataclass
        class GetConfigInput:
            retrieve: str = "running"

        @dataclass
        class GetConfigOutput:
            config: str

        class GetConfig(Operation[GetConfigInput, GetConfigOutput]):
            name = "get_config"

    ``input_model`` and ``output_model`` are set from the type arguments, and the class is
    registered under ``name`` when it is defined. A subclass without its own ``name`` is a
    base for other Operations and is not registered; it may keep type variables, which
    its subclasses replace with the models::

        class NapalmOperation(Operation[InT, OutT]):
            pass

        class GetNapalmConfig(NapalmOperation[GetConfigInput, GetConfigOutput]):
            name = "get_napalm_config"

    Two different classes with the same ``name`` can both be defined. The conflict is
    raised when the name is looked up, for example when the Operation is run. A class
    with the same module and qualified name as the one registered replaces it, so a
    notebook cell or a reloaded module can define the Operation again.

    Raises:
        TypeError: a type argument is neither a class nor a type variable, a model cannot
            be checked with ``isinstance()``, or a class with a ``name`` has no models

    """

    name: ClassVar[str]
    input_model: ClassVar[type[Any]]
    output_model: ClassVar[type[Any]]
    # The type arguments, after the type variables of the bases are replaced.
    _type_args: ClassVar[tuple[Any, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for base in cls.__dict__.get("__orig_bases__", ()):
            origin = get_origin(base)
            if isinstance(origin, type) and issubclass(origin, Operation):
                parameters = getattr(origin, "__parameters__", ())
                replace = dict(zip(parameters, get_args(base), strict=True))
                inherited = origin._type_args or parameters
                cls._type_args = tuple(replace.get(arg, arg) for arg in inherited)
        models = cls._type_args or getattr(Operation, "__parameters__", ())
        if all(isinstance(model, type) for model in models):
            for model in models:
                _check_model(cls, model)
            cls.input_model, cls.output_model = models
        elif not all(isinstance(model, type | TypeVar) for model in models):
            msg = (
                f"{cls.__qualname__}: the type arguments of Operation must be classes, "
                f"got {models!r}"
            )
            raise TypeError(msg)
        if "name" not in cls.__dict__:
            return
        if not all(isinstance(model, type) for model in models):
            msg = (
                f"{cls.__qualname__}: give the input and output models as type arguments, "
                "for example Operation[MyInput, MyOutput]"
            )
            raise TypeError(msg)
        OperationRegistry._register_contract(cls)

    @classmethod
    def register(
        cls: type[Operation[InT, OutT]],
        *,
        platform: str,
        connection: str,
        task: _OperationTaskCallable[InT, OutT],
        replace: bool = False,
    ) -> Registration:
        """Register ``task`` as the implementation of this Operation for a platform.

        This is :meth:`OperationRegistry.register` with the name of this Operation. A
        type checker also compares the task with the models: the task must accept the
        input model as ``params`` and return the output model or a ``Result`` that holds
        it::

            def eos_get_config(task: Task, params: GetConfigInput) -> GetConfigOutput: ...

            GetConfig.register(platform="eos", connection="napalm", task=eos_get_config)

        Arguments:
            platform: Platform of the hosts: the ``platform`` of the connection in the
                inventory, or the host's ``platform``
            connection: Name of the connection the task uses
            task: The task, or its ``async def`` form
            replace: Override the task or package failure for the inferred kind. Also
                clear failures recorded before the kind of an unsuffixed entry point
                could be determined.

        Returns:
            The registration.

        Raises:
            TypeError: the class sets no ``name``, so it is a base for other Operations
            ValueError: ``platform`` or ``connection`` is empty or ``None``
            nornir.core.exceptions.OperationAlreadyRegisteredError: a different task is
                registered for the key and ``replace`` is false

        """
        if "name" not in cls.__dict__:
            msg = (
                f"{cls.__qualname__} sets no name, so no task can be registered for it; "
                "register the task for an Operation class that sets 'name'"
            )
            raise TypeError(msg)
        return OperationRegistry.register(
            operation=cls.name,
            platform=platform,
            connection=connection,
            task=task,
            replace=replace,
        )


def _check_model(operation: type[Operation[Any, Any]], model: type[Any]) -> None:
    """Reject a model that ``isinstance()`` cannot check, such as a ``TypedDict``.

    Raises:
        TypeError: ``isinstance()`` raises for the model

    """
    try:
        isinstance(None, model)
    except TypeError as e:
        msg = (
            f"{operation.__qualname__}: {model.__qualname__} cannot be a model of an "
            f"Operation because isinstance() rejects it ({e}). Use a class such as a "
            "dataclass or a pydantic model."
        )
        raise TypeError(msg) from e


@dataclass(frozen=True)
class RegistrationSource:
    """Where a registration came from.

    Arguments:
        kind: ``entry_point`` for a registration declared by an installed distribution,
            ``call`` for :meth:`OperationRegistry.register` or an Operation class definition
        module: Module of the task or of the Operation class
        qualname: Qualified name of the task or of the Operation class
        distribution: Name of the distribution, for an entry point
        entry_point: Name of the entry point, for an entry point

    """

    kind: Literal["entry_point", "call"]
    module: str
    qualname: str
    distribution: str | None = None
    entry_point: str | None = None

    def __str__(self) -> str:
        if self.kind == "entry_point":
            return f"distribution {self.distribution!r} (entry point {self.entry_point!r})"
        return f"{self.module}.{self.qualname}"


class OperationKind(str, Enum):
    """The execution mode of a registered Operation task."""

    SYNC = "sync"
    ASYNC = "async"

    def __str__(self) -> str:
        return self.value

    def __format__(self, format_spec: str) -> str:
        return format(self.value, format_spec)


def _normalize_kind(kind: OperationKind | str | None) -> OperationKind | None:
    return None if kind is None else OperationKind(kind)


def _task_kind(task: Callable[..., Any]) -> OperationKind:
    return OperationKind.ASYNC if _is_async_task(task) else OperationKind.SYNC


_TaskKey: TypeAlias = tuple[str, str, str]
_RegistrationKey: TypeAlias = tuple[str, str, str, OperationKind]


@dataclass(frozen=True)
class Registration:
    """One task registered for one ``(operation, platform, connection, kind)`` key.

    Arguments:
        operation: Name of the Operation
        platform: Platform of the hosts the task runs for: the ``platform`` of the
            connection in the inventory, or the host's ``platform``
        connection: Name of the connection the task uses
        task: The task
        kind: ``sync`` or ``async``: the runners the task can run on
        source: Where the registration came from

    """

    operation: str
    platform: str
    connection: str
    task: Callable[..., Any]
    kind: OperationKind
    source: RegistrationSource


@dataclass(frozen=True)
class _RegistrationState:
    registration: Registration | None
    failure: OperationError | None

    def resolve(self) -> Registration | None:
        if self.failure is not None:
            error = _copy_error(self.failure)
            raise error
        return self.registration


@dataclass(frozen=True)
class _RecordedFailure:
    error: OperationError
    unknown_kind: bool = False


@dataclass(frozen=True)
class OperationInfo:
    """One known Operation, as listed by :meth:`OperationRegistry.operations`.

    Arguments:
        name: Name of the Operation
        operation: The Operation class, or ``None`` when tasks are registered for the name
            but no class defines it
        input_model: The input model, or ``None`` without a class
        output_model: The output model, or ``None`` without a class
        implementations: The registered tasks, sorted by platform, connection and kind

    """

    name: str
    operation: type[Operation[Any, Any]] | None
    input_model: type[Any] | None
    output_model: type[Any] | None
    implementations: tuple[Registration, ...]


def _copy_error(error: OperationError) -> OperationError:
    """Return a new instance of a recorded error, so each caller raises its own.

    Returns:
        The copy, with the same cause.

    """
    duplicate = copy.copy(error)
    duplicate.__cause__ = error.__cause__
    return duplicate


def _copy_exception(exception: BaseException) -> BaseException:
    """Copy an exception for a host result, retaining its original traceback.

    Returns:
        A copy with the original arguments and exception chain.

    """
    error = copy.copy(exception)
    if error is not exception:
        error.args = exception.args
        error.__traceback__ = exception.__traceback__
        error.__cause__ = exception.__cause__
        error.__context__ = exception.__context__
        error.__suppress_context__ = exception.__suppress_context__
    return error


def _source_of(obj: Any) -> RegistrationSource:
    return RegistrationSource(
        kind="call",
        module=getattr(obj, "__module__", None) or "<unknown>",
        qualname=getattr(obj, "__qualname__", None) or type(obj).__qualname__,
    )


class OperationRegistry:
    """The Operations and their implementations known to the process.

    Entry points of installed distributions are loaded the first time the registry is
    read, not when Nornir is initialized. A problem is recorded and raised when it is
    looked up, so a broken package affects only what it provides:

    - an implementation that cannot be loaded is recorded for the affected keys, scoped
      by platform, connection and execution kind;
    - a contract that cannot be loaded, an implementation with a malformed name, or two
      classes with the same name is recorded for the Operation name.

    ``register(replace=True)`` and ``deregister()`` protect the affected keys from entry
    points without loading them. Discovery skips a legacy entry point before import
    when both kinds are protected. Every method is safe to call from any thread.
    """

    _contracts: ClassVar[dict[str, type[Operation[Any, Any]]]] = {}
    _registrations: ClassVar[dict[_RegistrationKey, Registration]] = {}
    # Failures in discovery order, scoped to an Operation name or an implementation key.
    _failures: ClassVar[dict[str | _RegistrationKey, list[_RecordedFailure]]] = {}
    # Keys set by register(replace=True) or deregister(): the entry points skip them.
    _overridden: ClassVar[set[_RegistrationKey]] = set()
    # Replacements also suppress failures from entry points whose kind could not be determined.
    _replaced: ClassVar[set[_TaskKey]] = set()
    _loaded: ClassVar[bool] = False
    # The thread that imports the entry points, so a lookup made by an imported module
    # does not import them a second time.
    _loading_thread: ClassVar[int | None] = None
    # Protects the dictionaries above. Never held while a module is imported: importing a
    # module that defines an Operation class takes it, and another thread may hold the
    # import lock of that module.
    _lock: ClassVar[threading.RLock] = threading.RLock()
    # Held while the entry points are imported, so that they are imported once.
    _load_lock: ClassVar[threading.RLock] = threading.RLock()

    @classmethod
    def register(
        cls,
        *,
        operation: str,
        platform: str,
        connection: str,
        task: Callable[..., Any],
        replace: bool = False,
    ) -> Registration:
        """Register ``task`` as the implementation of ``operation`` for a platform.

        The task's execution kind is inferred from the callable. Registering an equal
        task for the same key returns the existing registration. The Operation class
        does not have to be defined yet. The entry points are not loaded, so a module
        can call this while it is imported. With ``replace``, the key is protected even
        if the registration is reused, and recorded failures for that key are cleared.
        If an unsuffixed entry point failed before its kind could be determined, its
        failure is cleared for both kinds. Discovery can still load a task of the other kind.

        Arguments:
            operation: Name of the Operation
            platform: Platform of the hosts: the ``platform`` of the connection in the
                inventory, or the host's ``platform``
            connection: Name of the connection the task uses
            task: The task: ``def task(task: Task, params: In) -> Out | Result[Out]``, or
                its ``async def`` form
            replace: Override the task or package failure for the inferred kind, and
                clear failures from entry points whose kind could not be determined

        Returns:
            The registration.

        Raises:
            ValueError: ``operation``, ``platform`` or ``connection`` is empty or ``None``
            nornir.core.exceptions.OperationAlreadyRegisteredError: a different task is
                registered for the key and ``replace`` is false. A conflict with an entry
                point that is loaded later is raised when the key is looked up.

        """
        for field, value in (
            ("operation", operation),
            ("platform", platform),
            ("connection", connection),
        ):
            if not value or not isinstance(value, str):
                msg = f"{field} must be a non-empty string, got {value!r}"
                raise ValueError(msg)
        kind = _task_kind(task)
        key = (operation, platform, connection, kind)
        registration = Registration(operation, platform, connection, task, kind, _source_of(task))
        with cls._lock:
            stored = cls._store_registration(key, registration, replace)
            if replace:
                cls._overridden.add(key)
                cls._failures.pop(key, None)
                scope = key[:3]
                cls._replaced.add(scope)
                other_kind = (
                    OperationKind.ASYNC if kind is OperationKind.SYNC else OperationKind.SYNC
                )
                other_key = (*scope, other_kind)
                if other_key in cls._failures:
                    failures = [
                        failure for failure in cls._failures[other_key] if not failure.unknown_kind
                    ]
                    if failures:
                        cls._failures[other_key] = failures
                    else:
                        del cls._failures[other_key]
            return stored

    @classmethod
    def _store_registration(
        cls, key: _RegistrationKey, registration: Registration, replace: bool = False
    ) -> Registration:
        # Called with the state lock held. Bound method accesses produce equal objects.
        existing = cls._registrations.get(key)
        if existing is not None:
            if existing.task == registration.task:
                return existing
            if not replace:
                raise OperationAlreadyRegisteredError(
                    key[0],
                    ".".join(key[:3]),
                    str(existing.source),
                    str(registration.source),
                    key[3].value,
                )
        cls._registrations[key] = registration
        return registration

    @classmethod
    def deregister(
        cls,
        *,
        operation: str,
        platform: str,
        connection: str,
        kind: OperationKind | str | None = None,
    ) -> None:
        """Remove a registration of the given kind, or both when no kind is given.

        This clears failures and suppresses package declarations for the affected keys,
        even when the entry points are loaded later. Repeated removal is harmless.

        Raises:
            ValueError: ``kind`` is neither ``"sync"`` nor ``"async"``

        """
        selected_kind = _normalize_kind(kind)
        kinds = OperationKind if selected_kind is None else (selected_kind,)
        with cls._lock:
            for removed_kind in kinds:
                key = (operation, platform, connection, removed_kind)
                cls._registrations.pop(key, None)
                cls._failures.pop(key, None)
                cls._overridden.add(key)

    @classmethod
    def get(
        cls,
        operation: str,
        platform: str,
        connection: str,
        *,
        kind: OperationKind | str | None = None,
    ) -> Registration:
        """Return the requested kind of task, or the sole task when no kind is given.

        A lookup without a kind checks only the registered kind's failure when exactly
        one kind is registered. It checks both kinds when both or neither is registered.

        Returns:
            The registration.

        Raises:
            ValueError: ``kind`` is neither ``"sync"`` nor ``"async"``
            nornir.core.exceptions.OperationError: a problem is recorded for the
                Operation name or an applicable kind
            nornir.core.exceptions.OperationAmbiguousRegistrationError: both kinds are
                registered without recorded failures and ``kind`` was omitted or set
                to ``None``
            nornir.core.exceptions.OperationNotRegisteredError: no task is registered for
                the requested kind, or neither kind is registered when no kind is given

        """
        selected_kind = _normalize_kind(kind)
        sync, async_ = cls._snapshot(operation, platform, connection)
        if selected_kind is None:
            if sync.registration is not None and async_.registration is None:
                selected_kind = OperationKind.SYNC
            elif async_.registration is not None and sync.registration is None:
                selected_kind = OperationKind.ASYNC
        if selected_kind is None:
            failure = sync.failure or async_.failure
            if failure is not None:
                error = _copy_error(failure)
                raise error
            if sync.registration is not None and async_.registration is not None:
                raise OperationAmbiguousRegistrationError(operation, platform, connection)
            registration = None
        else:
            selected = sync if selected_kind is OperationKind.SYNC else async_
            registration = selected.resolve()
        if registration is None:
            raise OperationNotRegisteredError(
                operation,
                platform,
                connection,
                cls._keys_of(operation),
                kind=None if selected_kind is None else selected_kind.value,
            )
        return registration

    @classmethod
    def _snapshot(
        cls, operation: str, platform: str, connection: str
    ) -> tuple[_RegistrationState, _RegistrationState]:
        """Read the sync and async states together after checking shared failures.

        Returns:
            The sync state followed by the async state.

        """
        cls._check(operation)
        with cls._lock:
            return (
                cls._state((operation, platform, connection, OperationKind.SYNC)),
                cls._state((operation, platform, connection, OperationKind.ASYNC)),
            )

    @classmethod
    def _state(cls, key: _RegistrationKey) -> _RegistrationState:
        # Called with the state lock held.
        failures = cls._failures.get(key)
        return _RegistrationState(
            cls._registrations.get(key), failures[0].error if failures else None
        )

    @classmethod
    def contract(cls, name: str) -> type[Operation[Any, Any]]:
        """Return the Operation class defined under ``name``.

        Returns:
            The Operation class.

        Raises:
            nornir.core.exceptions.OperationError: a problem is recorded for ``name``,
                such as two classes that define it
            nornir.core.exceptions.OperationContractNotFoundError: no class defines
                ``name``

        """
        cls._check(name)
        with cls._lock:
            operation = cls._contracts.get(name)
            if operation is None:
                raise OperationContractNotFoundError(name, tuple(sorted(cls._contracts)))
            return operation

    @classmethod
    def operations(cls) -> list[OperationInfo]:
        """List every known Operation, with its models and its implementations.

        An Operation is known once its class is defined, or once a task is registered for
        its name. No task is called.

        Returns:
            One entry per Operation name, sorted by name.

        Raises:
            nornir.core.exceptions.OperationError: a problem is recorded for an Operation,
                as :meth:`load` raises

        """
        cls.load()
        with cls._lock:
            names = set(cls._contracts) | {key[0] for key in cls._registrations}
            registrations = sorted(cls._registrations.items())
            infos = []
            for name in sorted(names):
                operation = cls._contracts.get(name)
                implementations = tuple(
                    registration for key, registration in registrations if key[0] == name
                )
                infos.append(
                    OperationInfo(
                        name=name,
                        operation=operation,
                        input_model=operation.input_model if operation else None,
                        output_model=operation.output_model if operation else None,
                        implementations=implementations,
                    )
                )
            return infos

    @classmethod
    def load(cls) -> None:
        """Load the Operations and implementations declared by installed distributions.

        Reads the ``nornir.plugins.operations`` and ``nornir.plugins.operation_tasks``
        entry-point groups once per process. An entry point that cannot be loaded does not
        stop the others: its error is recorded for its key or its Operation name.
        Operation-name errors are reported before task errors.

        Raises:
            nornir.core.exceptions.OperationEntryPointError: an entry point is malformed
                or cannot be imported; the error names the distribution
            nornir.core.exceptions.OperationAlreadyRegisteredError: two registrations
                conflict

        """
        cls._load_entry_points()
        with cls._lock:
            failures = next(
                (recorded for scope, recorded in cls._failures.items() if isinstance(scope, str)),
                None,
            )
            if failures is None:
                failures = next(iter(cls._failures.values()), None)
        if failures:
            failure = _copy_error(failures[0].error)
            raise failure

    @classmethod
    def _check(cls, name: str) -> None:
        """Load the entry points, then raise the first problem recorded for ``name``.

        Raises:
            nornir.core.exceptions.OperationError: a problem is recorded for ``name``

        """
        cls._load_entry_points()
        with cls._lock:
            failures = cls._failures.get(name)
        if failures:
            failure = _copy_error(failures[0].error)
            raise failure

    @classmethod
    def _record_failure(cls, operation: str, failure: OperationError) -> None:
        """Record a shared failure for an Operation name."""
        with cls._lock:
            cls._failures.setdefault(operation, []).append(_RecordedFailure(failure))

    @classmethod
    def _load_entry_points(cls) -> None:
        if cls._loaded or cls._loading_thread == threading.get_ident():
            return
        with cls._load_lock:
            if cls._loaded:
                return
            cls._loading_thread = threading.get_ident()
            try:
                for entry_point in importlib.metadata.entry_points(group=OPERATIONS_GROUP):
                    cls._try_load_contract(entry_point)
                for entry_point in importlib.metadata.entry_points(group=OPERATION_TASKS_GROUP):
                    cls._load_task_entry_point(entry_point)
                cls._loaded = True
            finally:
                cls._loading_thread = None

    @classmethod
    def _load_task_entry_point(cls, entry_point: importlib.metadata.EntryPoint) -> None:
        match entry_point.name.split("."):
            case [operation, platform, connection] if operation and platform and connection:
                cls._discover_task(entry_point, operation, platform, connection, None)
                return
            case [
                operation,
                platform,
                connection,
                ("sync" | "async") as kind,
            ] if operation and platform and connection:
                cls._discover_task(
                    entry_point, operation, platform, connection, OperationKind(kind)
                )
                return

        operation = entry_point.name.partition(".")[0]
        cls._record_failure(
            operation,
            OperationEntryPointError(
                operation,
                cls._distribution(entry_point),
                entry_point.name,
                f"in {OPERATION_TASKS_GROUP!r}, the name must be "
                "'<operation>.<platform>.<connection>' or "
                "'<operation>.<platform>.<connection>.<kind>' (kind: 'sync' or 'async').",
            ),
        )

    @classmethod
    def _discover_task(
        cls,
        entry_point: importlib.metadata.EntryPoint,
        operation: str,
        platform: str,
        connection: str,
        declared_kind: OperationKind | None,
    ) -> None:
        kinds = OperationKind if declared_kind is None else (declared_kind,)
        keys = tuple((operation, platform, connection, kind) for kind in kinds)
        with cls._lock:
            if all(key in cls._overridden for key in keys):
                return

        try:
            registration = cls._load_task(entry_point, operation, platform, connection)
        except Exception as e:  # noqa: BLE001 - any import error is recorded
            cls._record_task_failure(
                keys,
                cls._import_error(operation, entry_point, e),
                unknown_kind=declared_kind is None,
            )
            return
        if declared_kind is not None and registration.kind is not declared_kind:
            cls._record_task_failure(
                keys,
                OperationEntryPointError(
                    operation,
                    cls._distribution(entry_point),
                    entry_point.name,
                    f"declares kind {declared_kind.value!r} but loads a {registration.kind} task.",
                ),
            )
            return

        key = (operation, platform, connection, registration.kind)
        try:
            with cls._lock:
                if key not in cls._overridden:
                    cls._store_registration(key, registration)
        except OperationError as e:
            cls._record_task_failure((key,), e)
        except Exception as e:  # noqa: BLE001 - callable equality can raise during publication
            cls._record_task_failure((key,), cls._import_error(operation, entry_point, e))

    @classmethod
    def _record_task_failure(
        cls,
        keys: tuple[_RegistrationKey, ...],
        failure: OperationError,
        *,
        unknown_kind: bool = False,
    ) -> None:
        with cls._lock:
            if unknown_kind and keys[0][:3] in cls._replaced:
                return
            recorded = _RecordedFailure(failure, unknown_kind)
            for key in keys:
                if key not in cls._overridden:
                    cls._failures.setdefault(key, []).append(recorded)

    @classmethod
    def _try_load_contract(cls, entry_point: importlib.metadata.EntryPoint) -> None:
        try:
            cls._load_contract(entry_point)
        except OperationError as e:
            cls._record_failure(entry_point.name, e)
        except Exception as e:  # noqa: BLE001 - any import error is recorded, not raised
            cls._record_failure(
                entry_point.name, cls._import_error(entry_point.name, entry_point, e)
            )

    @classmethod
    def _import_error(
        cls, operation: str, entry_point: importlib.metadata.EntryPoint, cause: Exception
    ) -> OperationEntryPointError:
        error = OperationEntryPointError(
            operation,
            cls._distribution(entry_point),
            entry_point.name,
            f"cannot load {entry_point.value!r}: {type(cause).__name__}: {cause}",
        )
        error.__cause__ = cause
        return error

    @staticmethod
    def _distribution(entry_point: importlib.metadata.EntryPoint) -> str:
        return entry_point.dist.name if entry_point.dist is not None else "<unknown>"

    @classmethod
    def _load_contract(cls, entry_point: importlib.metadata.EntryPoint) -> None:
        operation = entry_point.load()
        if not (
            isinstance(operation, type)
            and issubclass(operation, Operation)
            and operation.__dict__.get("name") == entry_point.name
        ):
            raise OperationEntryPointError(
                entry_point.name,
                cls._distribution(entry_point),
                entry_point.name,
                f"in {OPERATIONS_GROUP!r}, the value must be an Operation class whose name "
                f"is {entry_point.name!r}.",
            )

    @classmethod
    def _load_task(
        cls,
        entry_point: importlib.metadata.EntryPoint,
        operation: str,
        platform: str,
        connection: str,
    ) -> Registration:
        task = entry_point.load()
        if not callable(task):
            msg = f"{entry_point.value!r} must resolve to a callable task"
            raise TypeError(msg)
        source = RegistrationSource(
            kind="entry_point",
            module=getattr(task, "__module__", None) or entry_point.module,
            qualname=getattr(task, "__qualname__", None) or entry_point.attr,
            distribution=cls._distribution(entry_point),
            entry_point=entry_point.name,
        )
        return Registration(operation, platform, connection, task, _task_kind(task), source)

    @classmethod
    def _register_contract(cls, operation: type[Operation[Any, Any]]) -> None:
        """Register an Operation class; a conflict is recorded, not raised.

        Raising here would make a program that imports two packages defining the same
        name fail at import, even if it never runs an Operation.
        """
        name = operation.name
        with cls._lock:
            existing = cls._contracts.get(name)
            # The same definition executed again (a notebook cell, a reloaded module)
            # replaces the class it defined before.
            if existing is not None and (existing.__module__, existing.__qualname__) != (
                operation.__module__,
                operation.__qualname__,
            ):
                cls._record_failure(
                    name,
                    OperationAlreadyRegisteredError(
                        name, None, str(_source_of(existing)), str(_source_of(operation))
                    ),
                )
                return
            cls._contracts[name] = operation

    @classmethod
    def _keys_of(cls, operation: str) -> tuple[str, ...]:
        with cls._lock:
            return tuple(
                sorted(
                    {
                        f"{platform}.{connection} ({kind})"
                        for name, platform, connection, kind in cls._registrations
                        if name == operation
                    }
                )
            )

    @classmethod
    def _reset(cls) -> None:
        """Forget every registration and mark the entry points as not loaded; for tests."""
        with cls._lock:
            cls._contracts.clear()
            cls._registrations.clear()
            cls._failures.clear()
            cls._overridden.clear()
            cls._replaced.clear()
            cls._loaded = False


_UNEXPECTED_KEYWORD = re.compile(r"unexpected keyword argument '(?P<name>[^']+)'")


def _describe_input_error(model: type[Any], error: Exception) -> str:
    match = _UNEXPECTED_KEYWORD.search(str(error)) if isinstance(error, TypeError) else None
    if match is None:
        return f"{type(error).__name__}: {error}"
    field = match["name"]
    reason = f"unexpected field {field!r}"
    try:
        fields = list(inspect.signature(model).parameters)
    except (TypeError, ValueError):
        fields = []
    close = difflib.get_close_matches(field, fields, n=1)
    if close:
        reason += f" (did you mean {close[0]!r}?)"
    return reason


def _build_input(
    operation: str,
    model: type[Any],
    value: Any,
    host_name: str | None = None,
    *,
    accepts_callable: bool = False,
) -> Any:
    """Build the input of an Operation from what the caller passed.

    ``None`` builds the model with no argument, an instance of the model is used as it
    is, and anything else goes to the model's ``model_validate`` when it has one, or is
    passed as keyword arguments when it is a mapping.

    Arguments:
        operation: Name of the Operation
        model: The input model
        value: What the caller passed
        host_name: Name of the host the input is built for, if it is built for one host
        accepts_callable: Whether the caller could have passed a callable that receives
            the host instead; the error for a value of the wrong type then says so

    Returns:
        An instance of ``model``.

    Raises:
        nornir.core.exceptions.OperationInputError: the input cannot be built

    """
    if isinstance(value, model):
        return value
    validate = getattr(model, "model_validate", None)
    if value is not None and not callable(validate) and not isinstance(value, Mapping):
        expected = (
            f"{model.__name__}, a mapping of its fields, or a callable that receives the host"
            if accepts_callable
            else f"{model.__name__} or a mapping of its fields"
        )
        raise OperationInputError(
            operation, f"expected {expected}, got {type(value).__name__!r}", host_name
        )
    try:
        if value is None:
            return model()
        if callable(validate):
            return validate(value)
        return model(**value)
    except Exception as e:
        raise OperationInputError(operation, _describe_input_error(model, e), host_name) from e


def _is_per_host(params: Any, model: type[Any]) -> bool:
    return (
        callable(params)
        and not isinstance(params, type | Mapping)
        and not isinstance(params, model)
    )


def _resolve_contract(operation: type[Operation[Any, Any]] | str) -> type[Operation[Any, Any]]:
    """Return the Operation class for a class or a name, after the registry is checked.

    Returns:
        The Operation class.

    Raises:
        nornir.core.exceptions.OperationError: a problem is recorded for the Operation
        nornir.core.exceptions.OperationContractNotFoundError: no class defines the name

    """
    if isinstance(operation, str):
        return OperationRegistry.contract(operation)
    OperationRegistry._check(operation.name)
    return operation


def _operation_subtask(
    parent: Task,
    operation: type[Operation[Any, Any]] | str,
    params: Any,
    connection: str | None,
    name: str | None,
    severity_level: int | None,
) -> _OperationTask:
    """Build the subtask that runs an Operation for the host of ``parent``.

    The connection is the one given, then the one of the nearest Operation that
    ``parent`` runs for, then ``core.operation_connection``.

    Returns:
        The subtask; it selects the implementation when it starts.

    Raises:
        nornir.core.exceptions.OperationContractNotFoundError: no class defines the name
        nornir.core.exceptions.OperationConnectionNotSetError: no connection is found
        nornir.core.exceptions.OperationInputError: the input is invalid

    """
    contract = _resolve_contract(operation)
    ancestor: Task | None = parent
    while connection is None and ancestor is not None:
        if isinstance(ancestor, _OperationTask):
            connection = ancestor.connection
        ancestor = ancestor.parent_task
    connection = connection or parent.nornir.config.core.operation_connection
    if not connection:
        raise OperationConnectionNotSetError(contract.name)
    value = _build_input(contract.name, contract.input_model, params, parent.host.name)
    subtask = _OperationTask(
        contract,
        connection,
        value,
        per_host=False,
        nornir=parent.nornir,
        global_dry_run=parent.global_dry_run,
        processors=parent.processors,
        name=name,
        severity_level=parent.severity_level if severity_level is None else severity_level,
        parent_task=parent,
    )
    subtask._host_state = parent._host_state
    return subtask


def _not_resolved(_task: Task, **_kwargs: Any) -> None:
    """Stand in for the task of an Operation until each host selects its own.

    Raises:
        RuntimeError: always; the runners never call it

    """
    msg = "the task of an Operation is selected when the host starts"
    raise RuntimeError(msg)


class _OperationTask(Task):
    """A task that selects its implementation when each host starts.

    The selected task is called from the same line of :class:`Task` as any other task,
    so tracebacks and debuggers show no extra frame.
    """

    def __init__(
        self,
        operation: type[Operation[Any, Any]],
        connection: str,
        params: Any,
        per_host: bool,
        nornir: Nornir,
        global_dry_run: bool,
        processors: Processors,
        name: str | None = None,
        severity_level: int = DEFAULT_SEVERITY_LEVEL,
        parent_task: Task | None = None,
    ) -> None:
        super().__init__(
            _not_resolved,
            nornir,
            global_dry_run,
            processors,
            name=name or operation.name,
            severity_level=severity_level,
            parent_task=parent_task,
        )
        self.operation = operation
        self.connection = connection
        self.params_source = params
        self.per_host = per_host
        self._platform: str | None = None
        self._selected_task_name: str | None = None

    def copy(self) -> _OperationTask:
        """Return a copy of this task with no host, no results and no selected task.

        Returns:
            A task for the same Operation, connection and input.

        """
        return _OperationTask(
            self.operation,
            self.connection,
            self.params_source,
            self.per_host,
            self.nornir,
            self.global_dry_run,
            self.processors,
            self.name,
            self.severity_level,
            self.parent_task,
        )

    def _prepare_exception(self, exception: BaseException) -> BaseException:
        """Attach Operation context when the exception can be copied.

        Returns:
            The exception to record for this host.

        """
        task_name = self._selected_task_name
        if not isinstance(exception, OperationError) and (
            sys.version_info < (3, 11) or task_name is None
        ):
            return exception
        try:
            error = _copy_exception(exception)
            if error is not exception:
                self._add_exception_context(error, task_name)
        except Exception:  # noqa: BLE001 - custom exception classes can fail during copying
            return exception
        else:
            return error

    def _add_exception_context(self, error: BaseException, task_name: str | None) -> None:
        if isinstance(error, OperationError):
            self._set_context(error, task_name)
        if sys.version_info >= (3, 11) and task_name is not None:
            note = (
                f"Operation {self.operation.name!r} on host {self.host.name!r}: task "
                f"{task_name!r} was selected (platform {self._platform!r}, "
                f"connection {self.connection!r})."
            )
            notes = getattr(error, "__notes__", None)
            error.__notes__ = list(notes) if isinstance(notes, (list, tuple)) else []
            if note not in error.__notes__:
                BaseException.add_note(error, note)

    def _set_context(self, error: OperationError, task_name: str | None) -> None:
        if error.operation is None:
            error.operation = self.operation.name
        context = {
            "host_name": self.host.name,
            "platform": self._platform,
            "connection": self.connection,
            "task_name": task_name,
        }
        for attribute, value in context.items():
            if getattr(error, attribute) is None:
                setattr(error, attribute, value)

    def _to_result(self, host: Host, value: Any) -> Result:
        # Also checked when the Operation runs as a subtask, unlike a plain task.
        result = value if isinstance(value, Result) else Result(host=host, result=value)
        return self._check_result(result)

    def _resolve_call(self, host: Host, asynchronous: bool) -> None:
        self._select(host, asynchronous)
        value = self.params_source
        if self.per_host:
            value = self._call_params(host)
            if inspect.isawaitable(value):
                if inspect.iscoroutine(value):
                    value.close()
                raise OperationInputError(
                    self.operation.name,
                    "the params callable is asynchronous; run the Operation with "
                    "'arun_operation' or 'asubmit_operation', or give a synchronous callable",
                    host.name,
                )
        self._set_input(host, value)

    async def _aresolve_call(self, host: Host) -> None:
        self._select(host, asynchronous=True)
        value = self.params_source
        if self.per_host:
            value = self._call_params(host)
            if inspect.isawaitable(value):
                try:
                    value = await value
                except Exception as e:
                    raise self._params_error(host, e) from e
        self._set_input(host, value)

    def _select(self, host: Host, asynchronous: bool) -> None:
        """Set ``self.task`` to the task registered for the platform of the connection.

        The platform is the one of the connection, ``connection_options.<connection>.
        platform`` in the inventory, or the host's ``platform`` when the connection sets
        none.

        Raises:
            nornir.core.exceptions.OperationError: a problem is recorded for the
                Operation name or the requested kind
            nornir.core.exceptions.OperationNotRegisteredError: no task is registered
            nornir.core.exceptions.SyncTaskOnAsyncRunError: only a synchronous task is
                registered on an asynchronous run
            nornir.core.exceptions.AsyncTaskOnSyncRunError: only an asynchronous task is
                registered on a synchronous run

        """
        operation = self.operation.name
        platform = host.get_connection_parameters(self.connection).platform
        self._platform = platform
        kind = OperationKind.ASYNC if asynchronous else OperationKind.SYNC
        if platform is None:
            raise OperationNotRegisteredError(
                operation, None, self.connection, host_name=host.name, kind=kind.value
            )
        sync, async_ = OperationRegistry._snapshot(operation, platform, self.connection)
        selected, opposite = (async_, sync) if asynchronous else (sync, async_)
        registration = selected.resolve()
        if registration is not None:
            self.task = registration.task
            self._selected_task_name = str(_source_of(self.task))
            return
        if opposite.registration is None or opposite.failure is not None:
            raise OperationNotRegisteredError(
                operation,
                platform,
                self.connection,
                OperationRegistry._keys_of(operation),
                host.name,
                kind.value,
            )
        task = opposite.registration.task
        self._selected_task_name = str(_source_of(task))
        task_name = _get_task_name(task)
        if asynchronous:
            raise SyncTaskOnAsyncRunError(task_name, operation, host.name)
        raise AsyncTaskOnSyncRunError(task_name, operation, host.name)

    def _call_params(self, host: Host) -> Any:
        try:
            return self.params_source(host)
        except Exception as e:
            raise self._params_error(host, e) from e

    def _params_error(self, host: Host, error: Exception) -> OperationInputError:
        return OperationInputError(
            self.operation.name, f"the params callable raised {error!r}", host.name
        )

    def _set_input(self, host: Host, value: Any) -> None:
        if self.per_host:
            value = _build_input(self.operation.name, self.operation.input_model, value, host.name)
        self.params = {"params": value}

    def _check_result(self, result: Result) -> Result:
        if result.failed:
            if result.exception is not None:
                error = self._prepare_exception(result.exception)
                if error is not result.exception:
                    result = copy.copy(result)
                    result.exception = error
            return result
        output_model = self.operation.output_model
        if isinstance(result.result, output_model):
            return result
        output_error = OperationOutputError(
            self.operation.name,
            _get_task_name(self.task),
            type(result.result).__name__,
            output_model.__name__,
            self.host.name,
        )
        # The message names the task as the user wrote it; the attribute identifies it.
        if self._selected_task_name is not None:
            output_error.task_name = self._selected_task_name
        self._set_context(output_error, self._selected_task_name)
        logger.error("Host %r: %s", self.host.name, output_error)
        return Result(
            result.host,
            result=str(output_error),
            changed=result.changed,
            diff=result.diff,
            failed=True,
            exception=output_error,
        )
