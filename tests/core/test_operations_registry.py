from __future__ import annotations

import importlib
import importlib.metadata
import sys
import textwrap
import threading
import time
from asyncio import run
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import TYPE_CHECKING, Any, TypedDict, TypeVar

import pytest

from nornir import InitNornir
from nornir.core.exceptions import (
    OperationAlreadyRegisteredError,
    OperationAmbiguousRegistrationError,
    OperationContractNotFoundError,
    OperationEntryPointError,
    OperationNotRegisteredError,
    SyncTaskOnAsyncRunError,
)
from nornir.core.operations import (
    OPERATION_TASKS_GROUP,
    Operation,
    OperationKind,
    OperationRegistry,
    RegistrationSource,
)
from nornir.plugins.runners import AsyncioRunner, SerialRunner
from tests.core.operations_helpers import (
    DualModeTasks,
    GetConfig,
    GetConfigInput,
    GetConfigOutput,
    aios_get_config,
    eos_get_config,
    ios_get_config,
    junos_get_config,
    make_nornir,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator
    from pathlib import Path

    from nornir.core.operations import Registration
    from nornir.core.task import Task

pytestmark = pytest.mark.usefixtures("operation_registry")

InT = TypeVar("InT")
OutT = TypeVar("OutT")


def other_ios_get_config(task: Task, params: GetConfigInput) -> GetConfigOutput:
    return GetConfigOutput(config="other")


class AsyncCallable:
    async def __call__(self, task: Task, params: GetConfigInput) -> GetConfigOutput:
        return await aios_get_config(task, params)


async def async_generator(task: Task, params: GetConfigInput) -> AsyncIterator[GetConfigOutput]:
    yield await aios_get_config(task, params)


@pytest.mark.parametrize(
    ("member", "value"), [(OperationKind.SYNC, "sync"), (OperationKind.ASYNC, "async")]
)
def test_operation_kind_has_its_string_value(member: OperationKind, value: str) -> None:
    assert OperationKind(value) is member
    assert member == value
    assert str(member) == value
    assert f"{member:>8}" == f"{value:>8}"


@pytest.mark.parametrize(
    ("task", "kind"),
    [
        (ios_get_config, OperationKind.SYNC),
        (partial(ios_get_config), OperationKind.SYNC),
        (aios_get_config, OperationKind.ASYNC),
        (partial(aios_get_config), OperationKind.ASYNC),
        (AsyncCallable(), OperationKind.ASYNC),
        (async_generator, OperationKind.ASYNC),
    ],
)
def test_registration_infers_callable_kind(task: Callable[..., Any], kind: OperationKind) -> None:
    registration = OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=task
    )
    assert registration.kind is kind


@pytest.mark.parametrize("kind", ["", "SYNC", "Async", "asyncio", " sync", "async "])
def test_invalid_lookup_kind_is_rejected_before_discovery(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_discovery() -> None:
        pytest.fail("invalid filters must be rejected before discovery")

    monkeypatch.setattr(OperationRegistry, "_load_entry_points", unexpected_discovery)
    with pytest.raises(ValueError, match="OperationKind"):
        OperationRegistry.get("get_config", "ios", "napalm", kind=kind)


# --- Registration by call ---------------------------------------------------------------


def test_registering_the_same_task_twice_is_accepted() -> None:
    first = OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )
    second = OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )

    assert first is second
    assert first.source == RegistrationSource(
        kind="call", module="tests.core.operations_helpers", qualname="ios_get_config"
    )


def test_a_different_task_for_a_taken_key_raises_with_both_sources() -> None:
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )

    with pytest.raises(OperationAlreadyRegisteredError) as info:
        OperationRegistry.register(
            operation="get_config", platform="ios", connection="napalm", task=other_ios_get_config
        )

    assert str(info.value) == (
        "cannot register tests.core.test_operations_registry.other_ios_get_config as "
        "the sync task for get_config.ios.napalm: "
        "tests.core.operations_helpers.ios_get_config already registered it. "
        "Pass replace=True with the sync task to use instead."
    )


@pytest.mark.parametrize("async_first", [False, True])
def test_local_registrations_share_a_key_across_both_interfaces(async_first: bool) -> None:
    tasks = DualModeTasks()
    key = ("get_config", "eos", "uninstalled_connection")

    def register_sync() -> Registration:
        return GetConfig.register(platform=key[1], connection=key[2], task=tasks.sync)

    def register_async() -> Registration:
        return OperationRegistry.register(
            operation=key[0], platform=key[1], connection=key[2], task=tasks.async_
        )

    with pytest.raises(OperationNotRegisteredError):
        OperationRegistry.get(*key)
    if async_first:
        first = register_async()
        missing_kind = OperationKind.SYNC
    else:
        first = register_sync()
        missing_kind = OperationKind.ASYNC

    assert OperationRegistry.get(*key, kind=None) is first
    with pytest.raises(
        OperationNotRegisteredError, match=f"^no {missing_kind} task registered"
    ) as missing:
        OperationRegistry.get(*key, kind=missing_kind)
    assert missing.value.kind == missing_kind
    available = f"{key[1]}.{key[2]} ({first.kind})"
    assert missing.value.registered == (available,)
    assert str(missing.value).endswith(f": {available}.")
    if async_first:
        asynchronous, synchronous = first, register_sync()
    else:
        synchronous, asynchronous = first, register_async()

    with pytest.raises(OperationAmbiguousRegistrationError) as info:
        OperationRegistry.get(*key)
    assert (info.value.operation, info.value.platform, info.value.connection) == key
    assert 'kind="sync"' in str(info.value)
    assert 'kind="async"' in str(info.value)
    assert OperationRegistry.get(*key, kind="sync") is synchronous
    assert OperationRegistry.get(*key, kind=OperationKind.ASYNC) is asynchronous
    assert register_sync() is synchronous
    assert register_async() is asynchronous
    assert synchronous.source.qualname == "DualModeTasks.sync"
    assert asynchronous.source.qualname == "DualModeTasks.async_"

    for task, kind, expected in (
        (other_ios_get_config, "sync", synchronous),
        (AsyncCallable(), "async", asynchronous),
    ):
        with pytest.raises(OperationAlreadyRegisteredError, match=str(expected.source)):
            OperationRegistry.register(
                operation=key[0], platform=key[1], connection=key[2], task=task
            )
        assert OperationRegistry.get(*key, kind=kind) is expected


def test_replace_true_replaces_and_the_run_uses_the_new_task() -> None:
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )
    OperationRegistry.register(
        operation="get_config",
        platform="ios",
        connection="napalm",
        task=other_ios_get_config,
        replace=True,
    )
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    results = list(nr.run_operation(GetConfig, connection="napalm").results())

    assert results[0].result == GetConfigOutput(config="other")


@pytest.mark.parametrize(
    ("operation", "platform", "connection"),
    [("get_config", None, "napalm"), ("get_config", "", "napalm"), ("get_config", "ios", "")],
)
def test_empty_or_none_key_parts_are_rejected(
    operation: str, platform: str | None, connection: str
) -> None:
    with pytest.raises(ValueError, match="must be a non-empty string"):
        OperationRegistry.register(
            operation=operation,
            platform=platform,  # type: ignore[arg-type]
            connection=connection,
            task=ios_get_config,
        )


def test_deregister_removes_the_task() -> None:
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )
    OperationRegistry.deregister(operation="get_config", platform="ios", connection="napalm")

    assert OperationRegistry.operations()[0].implementations == ()


def test_two_classes_with_one_name_raise_when_the_name_is_looked_up() -> None:
    class OtherGetConfig(Operation[GetConfigInput, GetConfigOutput]):
        name = "get_config"

    nr = make_nornir(SerialRunner(), {"r1": "ios"})
    for lookup in (
        lambda: OperationRegistry.contract("get_config"),
        lambda: nr.run_operation(GetConfig, connection="napalm"),
        lambda: nr.run_operation(OtherGetConfig, connection="napalm"),
    ):
        with pytest.raises(OperationAlreadyRegisteredError) as info:
            lookup()
        assert str(info.value) == (
            "operation name 'get_config' is already defined by "
            "tests.core.operations_helpers.GetConfig; cannot define "
            "tests.core.test_operations_registry."
            "test_two_classes_with_one_name_raise_when_the_name_is_looked_up."
            "<locals>.OtherGetConfig."
        )


def test_the_same_definition_executed_again_replaces_the_class() -> None:
    source = textwrap.dedent(
        """
        from nornir.core.operations import Operation

        class In:
            pass

        class Again(Operation[In, In]):
            name = "again"
        """
    )
    namespace: dict[str, object] = {"__name__": "notebook_cell"}
    exec(source, namespace)  # noqa: S102 - a notebook cell executed twice
    first = OperationRegistry.contract("again")
    namespace = {"__name__": "notebook_cell"}
    exec(source, namespace)  # noqa: S102 - the same notebook cell executed again

    assert OperationRegistry.contract("again") is not first
    assert OperationRegistry.contract("again") is namespace["Again"]


def test_type_arguments_must_be_classes() -> None:
    with pytest.raises(TypeError, match="must be classes"):

        class Broken(Operation["GetConfigInput", GetConfigOutput]):
            name = "broken"


def test_a_base_without_name_is_not_registered() -> None:
    class Base(Operation[GetConfigInput, GetConfigOutput]):
        pass

    class Concrete(Base):
        name = "concrete"

    names = [info.name for info in OperationRegistry.operations()]
    assert "concrete" in names
    assert Concrete.input_model is GetConfigInput
    assert Concrete.output_model is GetConfigOutput


def test_task_for_a_name_with_no_contract() -> None:
    OperationRegistry.register(
        operation="not_defined", platform="ios", connection="napalm", task=ios_get_config
    )
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    infos = {info.name: info for info in OperationRegistry.operations()}
    assert infos["not_defined"].operation is None
    assert infos["not_defined"].input_model is None
    with pytest.raises(OperationContractNotFoundError, match="'not_defined'"):
        nr.run_operation("not_defined", connection="napalm")


def test_listing_reports_models_kind_and_source_without_calling_tasks() -> None:
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=aios_get_config
    )
    OperationRegistry.register(
        operation="get_config", platform="eos", connection="napalm", task=eos_get_config
    )

    info = next(i for i in OperationRegistry.operations() if i.name == "get_config")

    assert info.operation is GetConfig
    assert info.input_model is GetConfigInput
    assert info.output_model is GetConfigOutput
    assert [(r.platform, r.kind, r.source.qualname) for r in info.implementations] == [
        ("eos", "sync", "eos_get_config"),
        ("ios", "async", "aios_get_config"),
    ]


# --- Entry points -----------------------------------------------------------------------


def make_distribution(
    root: Path,
    name: str,
    module: str,
    code: str,
    entry_points: dict[str, dict[str, str]],
) -> None:
    """Write an installed distribution under ``root``: one module and its metadata."""
    (root / f"{module}.py").write_text(textwrap.dedent(code), encoding="utf-8")
    dist_info = root / f"{name}-1.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n", encoding="utf-8"
    )
    lines = []
    for group, entries in entry_points.items():
        lines.append(f"[{group}]")
        lines.extend(f"{key} = {value}" for key, value in entries.items())
    (dist_info / "entry_points.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


CONTRACT_CODE = """
    from dataclasses import dataclass
    from nornir.core.operations import Operation

    @dataclass
    class FactsInput:
        pass

    @dataclass
    class FactsOutput:
        vendor: str

    class GetFacts(Operation[FactsInput, FactsOutput]):
        name = "get_facts"
"""

TASKS_CODE = """
    from {contract} import FactsOutput

    def ios_facts(task, params):
        return FactsOutput(vendor="cisco")

    async def eos_facts(task, params):
        return FactsOutput(vendor="arista")
"""


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Put a directory on ``sys.path``; its modules are unloaded after the test.

    Yields:
        The directory.

    """
    monkeypatch.syspath_prepend(str(tmp_path))
    before = set(sys.modules)
    yield tmp_path
    for module in set(sys.modules) - before:
        del sys.modules[module]


def start_loading() -> None:
    OperationRegistry._loaded = False


def test_entry_points_declare_contracts_and_implementations(site: Path) -> None:
    make_distribution(
        site,
        "ops_contracts_a",
        "ops_contracts_a",
        CONTRACT_CODE,
        {"nornir.plugins.operations": {"get_facts": "ops_contracts_a:GetFacts"}},
    )
    make_distribution(
        site,
        "ops_tasks_a",
        "ops_tasks_a",
        TASKS_CODE.format(contract="ops_contracts_a"),
        {
            "nornir.plugins.operation_tasks": {
                "get_facts.ios.napalm": "ops_tasks_a:ios_facts",
                "get_facts.eos.napalm": "ops_tasks_a:eos_facts",
            }
        },
    )
    start_loading()

    info = next(i for i in OperationRegistry.operations() if i.name == "get_facts")

    assert info.input_model is not None
    assert info.input_model.__name__ == "FactsInput"
    assert [
        (r.platform, r.kind, r.source.distribution, r.source.entry_point)
        for r in info.implementations
    ] == [
        ("eos", "async", "ops_tasks_a", "get_facts.eos.napalm"),
        ("ios", "sync", "ops_tasks_a", "get_facts.ios.napalm"),
    ]
    assert str(info.implementations[1].source) == (
        "distribution 'ops_tasks_a' (entry point 'get_facts.ios.napalm')"
    )
    nr = make_nornir(SerialRunner(), {"r1": "ios"})
    results = list(nr.run_operation("get_facts", connection="napalm").results())
    assert results[0].result.vendor == "cisco"


def test_contract_with_no_implementation_is_listed(site: Path) -> None:
    make_distribution(
        site,
        "ops_contracts_b",
        "ops_contracts_b",
        CONTRACT_CODE,
        {"nornir.plugins.operations": {"get_facts": "ops_contracts_b:GetFacts"}},
    )
    start_loading()

    info = next(i for i in OperationRegistry.operations() if i.name == "get_facts")

    assert info.output_model is not None
    assert info.output_model.__name__ == "FactsOutput"
    assert info.implementations == ()


def test_contract_entry_point_must_match_the_class_name(site: Path) -> None:
    make_distribution(
        site,
        "ops_contracts_c",
        "ops_contracts_c",
        CONTRACT_CODE,
        {"nornir.plugins.operations": {"facts": "ops_contracts_c:GetFacts"}},
    )
    start_loading()

    with pytest.raises(OperationEntryPointError, match="'ops_contracts_c'"):
        OperationRegistry.operations()


@pytest.mark.parametrize(
    "name",
    [
        "get_facts.ios",
        "get_facts..napalm",
        "get_facts.ios.napalm.",
        "get_facts.ios.napalm.SYNC",
        "get_facts.ios.napalm.asyncio",
        "get_facts.ios.napalm.sync.extra",
    ],
)
def test_malformed_implementation_name_raises_each_time(site: Path, name: str) -> None:
    make_distribution(
        site,
        "ops_tasks_d",
        "ops_tasks_d",
        "def ios_facts(task, params):\n    return None\n",
        {"nornir.plugins.operation_tasks": {name: "ops_tasks_d:ios_facts"}},
    )
    start_loading()

    with pytest.raises(OperationEntryPointError) as info:
        OperationRegistry.load()

    assert str(info.value) == (
        f"distribution 'ops_tasks_d' declares entry point {name!r}: in "
        "'nornir.plugins.operation_tasks', the name must be "
        "'<operation>.<platform>.<connection>' or "
        "'<operation>.<platform>.<connection>.<kind>' (kind: 'sync' or 'async')."
    )
    assert "ops_tasks_d" not in sys.modules
    with pytest.raises(OperationEntryPointError):
        OperationRegistry.load()
    with pytest.raises(OperationEntryPointError):
        OperationRegistry.contract("get_facts")
    for kind in OperationKind:
        with pytest.raises(OperationEntryPointError):
            OperationRegistry.get("get_facts", "ios", "napalm", kind=kind)


def test_two_distributions_declaring_one_key_raise_with_both(site: Path) -> None:
    for dist in ("ops_tasks_e", "ops_tasks_f"):
        make_distribution(
            site,
            dist,
            dist,
            "def ios_facts(task, params):\n    return None\n",
            {"nornir.plugins.operation_tasks": {"get_facts.ios.napalm": f"{dist}:ios_facts"}},
        )
    start_loading()

    with pytest.raises(OperationAlreadyRegisteredError) as info:
        OperationRegistry.load()

    message = str(info.value)
    assert "distribution 'ops_tasks_e'" in message
    assert "distribution 'ops_tasks_f'" in message


TASK_ALIASES = "from tests.core.operations_helpers import aios_get_config, ios_get_config\n"
TASK_KEY = ("get_config", "ios", "napalm")
TASK_ENTRY_POINT = ".".join(TASK_KEY)


@pytest.mark.parametrize("layout", ["paired", "split", "legacy-sync", "legacy-async"])
def test_discovery_lists_both_modes_and_their_sources(site: Path, layout: str) -> None:
    sync_name = TASK_ENTRY_POINT if layout == "legacy-sync" else f"{TASK_ENTRY_POINT}.sync"
    async_name = TASK_ENTRY_POINT if layout == "legacy-async" else f"{TASK_ENTRY_POINT}.async"
    sync_dist = "ops_pair"
    async_dist = sync_dist if layout == "paired" else "ops_async"
    if layout == "paired":
        make_distribution(
            site,
            sync_dist,
            sync_dist,
            TASK_ALIASES,
            {
                "nornir.plugins.operation_tasks": {
                    sync_name: f"{sync_dist}:ios_get_config",
                    async_name: f"{async_dist}:aios_get_config",
                }
            },
        )
    else:
        for dist, name, attr in (
            (sync_dist, sync_name, "ios_get_config"),
            (async_dist, async_name, "aios_get_config"),
        ):
            make_distribution(
                site,
                dist,
                dist,
                TASK_ALIASES,
                {"nornir.plugins.operation_tasks": {name: f"{dist}:{attr}"}},
            )
    start_loading()

    sync = OperationRegistry.get(*TASK_KEY, kind=OperationKind.SYNC)
    async_ = OperationRegistry.get(*TASK_KEY, kind=OperationKind.ASYNC)
    assert sync.task is ios_get_config
    assert async_.task is aios_get_config
    info = next(info for info in OperationRegistry.operations() if info.name == GetConfig.name)
    assert info.implementations == (async_, sync)
    assert (sync.source.distribution, sync.source.entry_point) == (sync_dist, sync_name)
    assert (async_.source.distribution, async_.source.entry_point) == (async_dist, async_name)


@pytest.mark.parametrize(
    ("legacy_attr", "local_task", "legacy_kind"),
    [
        ("ios_get_config", aios_get_config, OperationKind.SYNC),
        ("aios_get_config", ios_get_config, OperationKind.ASYNC),
    ],
)
def test_local_task_supplements_a_legacy_provider(
    site: Path,
    legacy_attr: str,
    local_task: Callable[..., Any],
    legacy_kind: OperationKind,
) -> None:
    make_distribution(
        site,
        "ops_legacy_pair",
        "ops_legacy_pair",
        TASK_ALIASES,
        {"nornir.plugins.operation_tasks": {TASK_ENTRY_POINT: f"ops_legacy_pair:{legacy_attr}"}},
    )
    start_loading()
    local = GetConfig.register(platform="ios", connection="napalm", task=local_task)

    packaged = OperationRegistry.get(*TASK_KEY, kind=legacy_kind)
    assert packaged.source.distribution == "ops_legacy_pair"
    assert OperationRegistry.get(*TASK_KEY, kind=local.kind) is local


@pytest.mark.parametrize("legacy_first", [True, False])
def test_explicit_and_legacy_duplicates_conflict_only_for_the_inferred_kind(
    monkeypatch: pytest.MonkeyPatch, legacy_first: bool
) -> None:
    # The entry points are listed here because the discovery order of installed
    # distributions depends on the file system.
    explicit = [
        (f"{TASK_ENTRY_POINT}.sync", "ios_get_config"),
        (f"{TASK_ENTRY_POINT}.async", "aios_get_config"),
    ]
    legacy = [(TASK_ENTRY_POINT, "aeos_get_config")]
    declarations = importlib.metadata.EntryPoints(
        importlib.metadata.EntryPoint(
            name=name,
            value=f"tests.core.operations_helpers:{target}",
            group=OPERATION_TASKS_GROUP,
        )
        for name, target in (legacy + explicit if legacy_first else explicit + legacy)
    )
    monkeypatch.setattr(importlib.metadata, "entry_points", declarations.select)
    start_loading()

    assert OperationRegistry.get(*TASK_KEY, kind="sync").task is ios_get_config
    with pytest.raises(OperationAlreadyRegisteredError, match="as the async task") as info:
        OperationRegistry.get(*TASK_KEY, kind="async")
    assert info.value.kind == "async"
    assert f"(entry point '{TASK_ENTRY_POINT}')" in str(info.value)
    assert f"(entry point '{TASK_ENTRY_POINT}.async')" in str(info.value)
    with pytest.raises(OperationAlreadyRegisteredError):
        OperationRegistry.get(*TASK_KEY)
    with pytest.raises(OperationAlreadyRegisteredError):
        OperationRegistry.load()


@pytest.mark.parametrize("broken_kind", [OperationKind.SYNC, OperationKind.ASYNC])
@pytest.mark.parametrize(
    ("target", "cause"),
    [
        ("ops_explicit_broken:{task}", None),
        ("ops_explicit_broken:missing", AttributeError),
        ("ops_explicit_missing:task", ModuleNotFoundError),
    ],
)
def test_explicit_failures_keep_their_declared_scope_and_cause(
    site: Path, broken_kind: OperationKind, target: str, cause: type[Exception] | None
) -> None:
    working_kind, task = (
        (OperationKind.ASYNC, aios_get_config)
        if broken_kind is OperationKind.SYNC
        else (OperationKind.SYNC, ios_get_config)
    )
    broken_entry = f"{TASK_ENTRY_POINT}.{broken_kind}"
    make_distribution(
        site,
        "ops_explicit_broken",
        "ops_explicit_broken",
        TASK_ALIASES,
        {
            "nornir.plugins.operation_tasks": {
                broken_entry: target.format(task=task.__name__),
                f"{TASK_ENTRY_POINT}.{working_kind}": f"ops_explicit_broken:{task.__name__}",
            }
        },
    )
    start_loading()

    working = OperationRegistry.get(*TASK_KEY, kind=working_kind)
    assert working.task is task
    assert OperationRegistry.get(*TASK_KEY) is working
    with pytest.raises(OperationEntryPointError) as info:
        OperationRegistry.get(*TASK_KEY, kind=broken_kind)
    assert info.value.entry_point == broken_entry
    if cause is None:
        assert info.value.__cause__ is None
        assert "sync" in info.value.reason
        assert "async" in info.value.reason
    else:
        assert isinstance(info.value.__cause__, cause)
    with pytest.raises(OperationEntryPointError) as global_error:
        OperationRegistry.load()
    assert global_error.value is not info.value
    assert global_error.value.__cause__ is info.value.__cause__


def test_unqualified_get_prefers_sync_failure_over_async_failure(site: Path) -> None:
    make_distribution(
        site,
        "ops_both_broken",
        "ops_both_broken",
        TASK_ALIASES,
        {
            "nornir.plugins.operation_tasks": {
                f"{TASK_ENTRY_POINT}.async": "ops_both_broken:missing_async",
                f"{TASK_ENTRY_POINT}.sync": "ops_both_broken:missing_sync",
            }
        },
    )
    start_loading()

    with pytest.raises(OperationEntryPointError) as info:
        OperationRegistry.get(*TASK_KEY)
    assert info.value.entry_point == f"{TASK_ENTRY_POINT}.sync"
    with pytest.raises(OperationEntryPointError) as global_error:
        OperationRegistry.load()
    assert global_error.value.entry_point == f"{TASK_ENTRY_POINT}.async"


@pytest.mark.parametrize("kind", [OperationKind.SYNC, OperationKind.ASYNC])
def test_add_replace_and_remove_each_kind_independently(kind: OperationKind) -> None:
    tasks = DualModeTasks()
    selecting_sync = kind is OperationKind.SYNC
    original = tasks.sync if selecting_sync else tasks.async_
    replacement = ios_get_config if selecting_sync else aios_get_config
    other = tasks.async_ if selecting_sync else tasks.sync
    survivor = GetConfig.register(platform="ios", connection="napalm", task=other)

    selected = GetConfig.register(platform="ios", connection="napalm", task=original)
    assert selected.kind is kind
    assert OperationRegistry.get(*TASK_KEY, kind=survivor.kind) is survivor

    selected = GetConfig.register(
        platform="ios", connection="napalm", task=replacement, replace=True
    )
    assert selected.task is replacement
    assert OperationRegistry.get(*TASK_KEY, kind=survivor.kind) is survivor

    for _ in range(2):
        OperationRegistry.deregister(
            operation=GetConfig.name, platform="ios", connection="napalm", kind=kind
        )
    with pytest.raises(OperationNotRegisteredError):
        OperationRegistry.get(*TASK_KEY, kind=kind)
    assert OperationRegistry.get(*TASK_KEY) is survivor


@pytest.mark.parametrize("kind", ["", "SYNC", "Async", "asyncio", " sync", "async "])
def test_invalid_removal_filter_leaves_both_tasks(kind: str) -> None:
    sync = GetConfig.register(platform="ios", connection="napalm", task=ios_get_config)
    async_ = GetConfig.register(platform="ios", connection="napalm", task=aios_get_config)

    with pytest.raises(ValueError, match="OperationKind"):
        OperationRegistry.deregister(
            operation=GetConfig.name, platform="ios", connection="napalm", kind=kind
        )
    assert OperationRegistry.get(*TASK_KEY, kind="sync") is sync
    assert OperationRegistry.get(*TASK_KEY, kind="async") is async_


@pytest.mark.parametrize("kind", ["sync", "async", None])
def test_removing_pending_explicit_declarations(site: Path, kind: str | None) -> None:
    for mode, attr in (("sync", "ios_get_config"), ("async", "aios_get_config")):
        dist = f"ops_pending_{mode}"
        make_distribution(
            site,
            dist,
            dist,
            TASK_ALIASES,
            {"nornir.plugins.operation_tasks": {f"{TASK_ENTRY_POINT}.{mode}": f"{dist}:{attr}"}},
        )
    start_loading()

    OperationRegistry.deregister(
        operation=GetConfig.name, platform="ios", connection="napalm", kind=kind
    )
    assert not OperationRegistry._loaded
    OperationRegistry.load()

    for mode, task in (("sync", ios_get_config), ("async", aios_get_config)):
        if kind is None or mode == kind:
            assert f"ops_pending_{mode}" not in sys.modules
            with pytest.raises(OperationNotRegisteredError):
                OperationRegistry.get(*TASK_KEY, kind=mode)
            local = OperationRegistry.register(
                operation=GetConfig.name, platform="ios", connection="napalm", task=task
            )
            assert OperationRegistry.get(*TASK_KEY, kind=mode) is local
        else:
            packaged = OperationRegistry.get(*TASK_KEY, kind=mode)
            assert packaged.task is task
            assert packaged.source.distribution == f"ops_pending_{mode}"


@pytest.mark.parametrize("already_loaded", [False, True])
def test_equal_override_protects_its_kind_and_clears_its_failure(
    site: Path,
    already_loaded: bool,
) -> None:
    make_distribution(
        site,
        "ops_both_fail",
        "ops_both_fail",
        TASK_ALIASES,
        {
            "nornir.plugins.operation_tasks": {
                f"{TASK_ENTRY_POINT}.sync": "ops_both_fail:missing_sync",
                f"{TASK_ENTRY_POINT}.async": "ops_both_fail:missing_async",
            }
        },
    )
    start_loading()
    sync = GetConfig.register(platform="ios", connection="napalm", task=ios_get_config)
    if already_loaded:
        with pytest.raises(OperationEntryPointError, match="missing_sync"):
            OperationRegistry.get(*TASK_KEY, kind="sync")

    assert (
        GetConfig.register(platform="ios", connection="napalm", task=ios_get_config, replace=True)
        is sync
    )
    assert OperationRegistry.get(*TASK_KEY, kind="sync") is sync
    assert OperationRegistry.get(*TASK_KEY) is sync
    with pytest.raises(OperationEntryPointError, match="missing_async"):
        OperationRegistry.get(*TASK_KEY, kind="async")
    OperationRegistry.deregister(
        operation=GetConfig.name, platform="ios", connection="napalm", kind="async"
    )
    OperationRegistry.load()
    assert OperationRegistry.get(*TASK_KEY) is sync


@pytest.mark.parametrize("protected", [0, 1, 2])
@pytest.mark.parametrize("broken", [False, True])
def test_legacy_protection_before_import(
    site: Path, protected: int, broken: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = "ops_pending_legacy"
    target = "missing_async" if broken else "aios_get_config"
    make_distribution(
        site,
        dist,
        dist,
        TASK_ALIASES,
        {"nornir.plugins.operation_tasks": {TASK_ENTRY_POINT: f"{dist}:{target}"}},
    )
    start_loading()
    original_load = importlib.metadata.EntryPoint.load
    attempts: list[str] = []

    def trace_load(entry_point: importlib.metadata.EntryPoint) -> object:
        attempts.append(entry_point.name)
        return original_load(entry_point)

    monkeypatch.setattr(importlib.metadata.EntryPoint, "load", trace_load)
    if protected >= 1:
        GetConfig.register(platform="ios", connection="napalm", task=ios_get_config, replace=True)
    if protected == 2:
        GetConfig.register(platform="ios", connection="napalm", task=aios_get_config, replace=True)

    if protected == 0:
        expected = OperationEntryPointError if broken else OperationNotRegisteredError
        with pytest.raises(expected):
            OperationRegistry.get(*TASK_KEY, kind="sync")
    else:
        assert OperationRegistry.get(*TASK_KEY, kind="sync").task is ios_get_config
    if broken and protected == 0:
        with pytest.raises(OperationEntryPointError, match="missing_async"):
            OperationRegistry.get(*TASK_KEY, kind="async")
    elif broken and protected == 1:
        OperationRegistry.load()
        with pytest.raises(OperationNotRegisteredError):
            OperationRegistry.get(*TASK_KEY, kind="async")
    else:
        async_ = OperationRegistry.get(*TASK_KEY, kind="async")
        assert async_.task is aios_get_config
        assert async_.source.kind == ("call" if protected == 2 else "entry_point")
    assert attempts == ([] if protected == 2 else [TASK_ENTRY_POINT])


@pytest.mark.parametrize("with_declared_failure", [False, True])
def test_replace_after_discovery_clears_only_unknown_kind_failures(
    site: Path, with_declared_failure: bool
) -> None:
    dist = "ops_unknown_kind"
    declarations = {TASK_ENTRY_POINT: f"{dist}:missing"}
    if with_declared_failure:
        declarations[f"{TASK_ENTRY_POINT}.async"] = f"{dist}:missing_async"
    make_distribution(
        site,
        dist,
        dist,
        TASK_ALIASES,
        {OPERATION_TASKS_GROUP: declarations},
    )
    start_loading()
    with pytest.raises(OperationEntryPointError, match="missing"):
        OperationRegistry.get(*TASK_KEY, kind="sync")

    local = GetConfig.register(
        platform="ios", connection="napalm", task=ios_get_config, replace=True
    )

    assert OperationRegistry.get(*TASK_KEY, kind="sync") is local
    if with_declared_failure:
        with pytest.raises(OperationEntryPointError, match="missing_async"):
            OperationRegistry.get(*TASK_KEY, kind="async")
        with pytest.raises(OperationEntryPointError, match="missing_async"):
            OperationRegistry.load()
    else:
        with pytest.raises(OperationNotRegisteredError):
            OperationRegistry.get(*TASK_KEY, kind="async")
        assert OperationRegistry.get(*TASK_KEY) is local
        OperationRegistry.load()


def test_async_run_reports_sync_only_after_replacing_a_broken_entry_point(site: Path) -> None:
    dist = "ops_unknown_kind"
    make_distribution(
        site,
        dist,
        dist,
        TASK_ALIASES,
        {OPERATION_TASKS_GROUP: {TASK_ENTRY_POINT: f"{dist}:missing"}},
    )
    start_loading()
    with pytest.raises(OperationEntryPointError, match="missing"):
        OperationRegistry.load()
    GetConfig.register(platform="ios", connection="napalm", task=ios_get_config, replace=True)

    async def scenario() -> None:
        nr = make_nornir(AsyncioRunner(), {"switch": "ios"}, "napalm")
        result = await nr.arun_operation(GetConfig).result()
        assert isinstance(result["switch"].exception, SyncTaskOnAsyncRunError)

    run(scenario())


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("broken", [False, True])
@pytest.mark.parametrize("replace", [False, True])
def test_override_during_import(
    site: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool, broken: bool, replace: bool
) -> None:
    dist = "ops_paused"
    name = f"{TASK_ENTRY_POINT}.sync" if explicit else TASK_ENTRY_POINT
    target = "missing_sync" if broken else "ios_get_config"
    make_distribution(
        site,
        dist,
        dist,
        TASK_ALIASES,
        {"nornir.plugins.operation_tasks": {name: f"{dist}:{target}"}},
    )
    start_loading()
    original_load = importlib.metadata.EntryPoint.load
    importing = threading.Event()
    resume = threading.Event()

    def pause_load(entry_point: importlib.metadata.EntryPoint) -> object:
        if entry_point.name == name:
            importing.set()
            assert resume.wait(5), "the import could not resume"
        return original_load(entry_point)

    monkeypatch.setattr(importlib.metadata.EntryPoint, "load", pause_load)
    with ThreadPoolExecutor() as executor:
        future = executor.submit(OperationRegistry.load)
        try:
            assert importing.wait(5), "discovery did not reach the entry point"
            if replace:
                local = GetConfig.register(
                    platform="ios", connection="napalm", task=other_ios_get_config, replace=True
                )
            else:
                OperationRegistry.deregister(
                    operation=GetConfig.name, platform="ios", connection="napalm", kind="sync"
                )
        finally:
            resume.set()
        if broken and not explicit and not replace:
            with pytest.raises(OperationEntryPointError, match="missing_sync"):
                future.result(timeout=5)
        else:
            future.result(timeout=5)

    if replace:
        assert OperationRegistry.get(*TASK_KEY, kind="sync") is local
    else:
        with pytest.raises(OperationNotRegisteredError):
            OperationRegistry.get(*TASK_KEY, kind="sync")
    expected = (
        OperationEntryPointError
        if broken and not explicit and not replace
        else OperationNotRegisteredError
    )
    with pytest.raises(expected):
        OperationRegistry.get(*TASK_KEY, kind="async")


def test_init_nornir_does_not_load_entry_points(site: Path) -> None:
    make_distribution(
        site,
        "ops_tasks_g",
        "ops_tasks_g",
        "def ios_facts(task, params):\n    return None\n",
        {"nornir.plugins.operation_tasks": {"broken": "ops_tasks_g:ios_facts"}},
    )
    hosts = site / "hosts.yaml"
    hosts.write_text("r1:\n  platform: ios\n", encoding="utf-8")
    start_loading()

    nr = InitNornir(
        inventory={"plugin": "SimpleInventory", "options": {"host_file": str(hosts)}},
        runner={"plugin": "serial"},
        logging={"enabled": False},
    )

    assert list(nr.inventory.hosts) == ["r1"]
    assert "ops_tasks_g" not in sys.modules
    with pytest.raises(OperationEntryPointError):
        OperationRegistry.load()


def test_replace_before_the_first_run_overrides_an_installed_task(site: Path) -> None:
    make_distribution(
        site,
        "ops_tasks_h",
        "ops_tasks_h",
        "def ios_get_config(task, params):\n    return None\n",
        {"nornir.plugins.operation_tasks": {"get_config.ios.napalm": "ops_tasks_h:ios_get_config"}},
    )
    start_loading()

    OperationRegistry.register(
        operation="get_config",
        platform="ios",
        connection="napalm",
        task=ios_get_config,
        replace=True,
    )

    assert OperationRegistry.get("get_config", "ios", "napalm").task is ios_get_config


def test_deregister_before_the_first_run_removes_an_installed_task(site: Path) -> None:
    make_distribution(
        site,
        "ops_tasks_i",
        "ops_tasks_i",
        "def ios_get_config(task, params):\n    return None\n",
        {"nornir.plugins.operation_tasks": {"get_config.ios.napalm": "ops_tasks_i:ios_get_config"}},
    )
    start_loading()

    OperationRegistry.deregister(operation="get_config", platform="ios", connection="napalm")

    with pytest.raises(OperationNotRegisteredError):
        OperationRegistry.get("get_config", "ios", "napalm")


def broken_distribution(root: Path) -> None:
    """Install a distribution whose module imports a dependency that is not installed."""
    make_distribution(
        root,
        "ops_tasks_broken",
        "ops_tasks_broken",
        "import ops_dependency_not_installed\n",
        {"nornir.plugins.operation_tasks": {"get_facts.ios.napalm": "ops_tasks_broken:facts"}},
    )
    start_loading()


def test_a_broken_package_does_not_stop_operations_of_other_packages(site: Path) -> None:
    broken_distribution(site)
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=ios_get_config
    )
    nr = make_nornir(SerialRunner(), {"r1": "ios"})

    result = nr.run_operation(GetConfig, connection="napalm").result()

    assert not result.failed


def test_a_broken_package_is_named_in_the_error(site: Path) -> None:
    broken_distribution(site)

    for lookup in (
        OperationRegistry.load,
        lambda: OperationRegistry.get("get_facts", "ios", "napalm"),
    ):
        with pytest.raises(OperationEntryPointError) as info:
            lookup()
        assert str(info.value) == (
            "distribution 'ops_tasks_broken' declares entry point 'get_facts.ios.napalm': "
            "cannot load 'ops_tasks_broken:facts': ModuleNotFoundError: No module named "
            "'ops_dependency_not_installed'"
        )
        assert isinstance(info.value.__cause__, ModuleNotFoundError)


SHARED_NAME_CODE = """
    from dataclasses import dataclass
    from nornir.core.operations import Operation

    @dataclass
    class ConfigInput:
        pass

    @dataclass
    class ConfigOutput:
        config: str

    class GetConfig(Operation[ConfigInput, ConfigOutput]):
        name = "shared_name"

    def plain_task(task):
        return "a task that does not use Operations"
"""


def test_two_packages_defining_one_operation_name_can_both_be_imported(site: Path) -> None:
    for module in ("ops_vendor_a", "ops_vendor_b"):
        (site / f"{module}.py").write_text(textwrap.dedent(SHARED_NAME_CODE), encoding="utf-8")

    importlib.import_module("ops_vendor_a")
    importlib.import_module("ops_vendor_b")

    with pytest.raises(OperationAlreadyRegisteredError, match=r"ops_vendor_b\.GetConfig"):
        OperationRegistry.contract("shared_name")


def test_load_reports_operation_name_conflict_before_task_failure(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in ("ops_first_contract", "ops_second_contract"):
        (site / f"{module}.py").write_text(textwrap.dedent(SHARED_NAME_CODE), encoding="utf-8")
    declarations = importlib.metadata.EntryPoints(
        [
            importlib.metadata.EntryPoint(
                name="shared_name.ios.napalm.sync",
                value="ops_first_contract:missing_task",
                group=OPERATION_TASKS_GROUP,
            ),
            importlib.metadata.EntryPoint(
                name="shared_name.eos.napalm.sync",
                value="ops_second_contract:plain_task",
                group=OPERATION_TASKS_GROUP,
            ),
        ]
    )
    monkeypatch.setattr(importlib.metadata, "entry_points", declarations.select)
    start_loading()

    for lookup in (OperationRegistry.load, OperationRegistry.operations):
        with pytest.raises(
            OperationAlreadyRegisteredError, match=r"ops_second_contract\.GetConfig"
        ):
            lookup()


SLOW_CONTRACT_CODE = """
    import time
    from dataclasses import dataclass
    from nornir.core.operations import Operation

    time.sleep(0.5)

    @dataclass
    class SlowInput:
        pass

    @dataclass
    class SlowOutput:
        pass

    class GetSlow(Operation[SlowInput, SlowOutput]):
        name = "get_slow"
"""


def test_loading_while_another_thread_imports_an_operation_does_not_deadlock(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A deadlock leaves both threads blocked for good. They hold locks created for this
    # test, so the other tests can still use the registry.
    monkeypatch.setattr(OperationRegistry, "_lock", threading.RLock())
    monkeypatch.setattr(OperationRegistry, "_load_lock", threading.RLock())
    make_distribution(
        site,
        "ops_slow",
        "ops_slow",
        SLOW_CONTRACT_CODE,
        {"nornir.plugins.operations": {"get_slow": "ops_slow:GetSlow"}},
    )
    start_loading()

    importer = threading.Thread(target=importlib.import_module, args=("ops_slow",), daemon=True)
    loader = threading.Thread(target=OperationRegistry.load, daemon=True)
    importer.start()
    time.sleep(0.1)  # The importer now holds the import lock of ops_slow.
    loader.start()
    importer.join(5)
    loader.join(5)

    assert not importer.is_alive()
    assert not loader.is_alive()


# A module named by an entry point that also registers a task by call while it is imported.
# The register() call comes before the function the entry point names.
REGISTERING_TASKS_CODE = """
    import time
    from nornir.core.operations import OperationRegistry

    def eos_get_config(task, params):
        return None

    time.sleep({delay})
    OperationRegistry.register(
        operation="get_config", platform="eos", connection="napalm", task=eos_get_config
    )

    def ios_get_config(task, params):
        return None
"""


def test_a_package_that_registers_a_task_while_it_is_imported_loads(site: Path) -> None:
    make_distribution(
        site,
        "ops_registering",
        "ops_registering",
        REGISTERING_TASKS_CODE.format(delay=0),
        {
            "nornir.plugins.operation_tasks": {
                "get_config.ios.napalm": "ops_registering:ios_get_config"
            }
        },
    )
    start_loading()

    registration = OperationRegistry.get("get_config", "ios", "napalm")

    assert registration.task.__name__ == "ios_get_config"


def test_registering_while_another_thread_loads_the_entry_points_does_not_deadlock(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A deadlock leaves both threads blocked for good. They hold locks created for this
    # test, so the other tests can still use the registry.
    monkeypatch.setattr(OperationRegistry, "_lock", threading.RLock())
    monkeypatch.setattr(OperationRegistry, "_load_lock", threading.RLock())
    make_distribution(
        site,
        "ops_registering_slow",
        "ops_registering_slow",
        REGISTERING_TASKS_CODE.format(delay=0.5),
        {
            "nornir.plugins.operation_tasks": {
                "get_config.ios.napalm": "ops_registering_slow:ios_get_config"
            }
        },
    )
    start_loading()

    importer = threading.Thread(
        target=importlib.import_module, args=("ops_registering_slow",), daemon=True
    )
    loader = threading.Thread(target=OperationRegistry.load, daemon=True)
    importer.start()
    time.sleep(0.1)  # The importer now holds the import lock of ops_registering_slow.
    loader.start()
    importer.join(5)
    loader.join(5)

    assert not importer.is_alive()
    assert not loader.is_alive()


def working_and_broken_get_config(root: Path) -> None:
    """Install two distributions that implement get_config with napalm.

    ``ops_get_config_ios`` implements it for ios and loads. ``ops_get_config_junos``
    implements it for junos, and its module imports a dependency that is not installed.
    """
    make_distribution(
        root,
        "ops_get_config_ios",
        "ops_get_config_ios",
        "from tests.core.operations_helpers import ios_get_config\n",
        {
            "nornir.plugins.operation_tasks": {
                "get_config.ios.napalm": "ops_get_config_ios:ios_get_config"
            }
        },
    )
    make_distribution(
        root,
        "ops_get_config_junos",
        "ops_get_config_junos",
        "import ops_dependency_not_installed\n",
        {
            "nornir.plugins.operation_tasks": {
                "get_config.junos.napalm": "ops_get_config_junos:junos_get_config"
            }
        },
    )
    start_loading()


def test_a_broken_package_fails_only_the_hosts_of_its_platform(site: Path) -> None:
    working_and_broken_get_config(site)
    nr = make_nornir(SerialRunner(), {"r1": "ios", "r3": "junos"})

    result = nr.run_operation(GetConfig, connection="napalm").result()

    assert not result["r1"].failed
    assert isinstance(result["r3"].exception, OperationEntryPointError)


def test_replace_overrides_a_task_whose_package_failed_to_load(site: Path) -> None:
    working_and_broken_get_config(site)

    OperationRegistry.register(
        operation="get_config",
        platform="junos",
        connection="napalm",
        task=junos_get_config,
        replace=True,
    )

    key = ("get_config", "junos", "napalm")
    assert OperationRegistry.get(*key, kind="sync").task is junos_get_config
    with pytest.raises(OperationNotRegisteredError):
        OperationRegistry.get(*key, kind="async")
    assert OperationRegistry.get(*key).task is junos_get_config
    OperationRegistry.load()


def test_a_registration_that_conflicts_with_a_package_fails_only_its_key(site: Path) -> None:
    working_and_broken_get_config(site)
    OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=eos_get_config
    )

    with pytest.raises(OperationAlreadyRegisteredError, match="ops_get_config_ios"):
        OperationRegistry.get("get_config", "ios", "napalm")
    with pytest.raises(OperationEntryPointError):
        OperationRegistry.get("get_config", "junos", "napalm")
    OperationRegistry.register(
        operation="get_config", platform="eos", connection="napalm", task=eos_get_config
    )
    assert OperationRegistry.get("get_config", "eos", "napalm").task is eos_get_config


# A module named by an entry point that looks up an Operation while it is imported, before
# it defines the function the entry point names.
LOOKING_UP_CODE = """
    from nornir.core.operations import OperationRegistry

    OperationRegistry.contract("get_config")

    def ios_get_config(task, params):
        return None
"""


def test_a_package_that_looks_up_an_operation_while_it_is_imported_loads(site: Path) -> None:
    make_distribution(
        site,
        "ops_looking_up",
        "ops_looking_up",
        LOOKING_UP_CODE,
        {
            "nornir.plugins.operation_tasks": {
                "get_config.ios.napalm": "ops_looking_up:ios_get_config"
            }
        },
    )
    start_loading()

    registration = OperationRegistry.get("get_config", "ios", "napalm")

    assert registration.task.__name__ == "ios_get_config"


# --- Definitions of Operation classes ---------------------------------------------------


def test_a_model_that_isinstance_rejects_is_rejected_when_the_operation_is_defined() -> None:
    class FactsDict(TypedDict):
        vendor: str

    with pytest.raises(TypeError, match=r"FactsDict cannot be a model .* isinstance\(\)"):

        class GetFactsDict(Operation[GetConfigInput, FactsDict]):
            name = "get_facts_dict"


def test_a_generic_base_without_name_can_be_subclassed() -> None:
    class NapalmOperation(Operation[InT, OutT]):
        """A base for the Operations that use NAPALM."""

    class GetNapalmConfig(NapalmOperation[GetConfigInput, GetConfigOutput]):
        name = "get_napalm_config"

    assert GetNapalmConfig.input_model is GetConfigInput
    assert GetNapalmConfig.output_model is GetConfigOutput
    assert OperationRegistry.contract("get_napalm_config") is GetNapalmConfig


def test_a_base_with_one_model_receives_the_other_from_its_subclass() -> None:
    class ConfigOperation(Operation[GetConfigInput, OutT]):
        """A base for the Operations that read the configuration."""

    class GetConfigText(ConfigOperation[GetConfigOutput]):
        name = "get_config_text"

    assert GetConfigText.input_model is GetConfigInput
    assert GetConfigText.output_model is GetConfigOutput


def test_a_named_operation_with_type_variables_raises() -> None:
    with pytest.raises(TypeError, match="give the input and output models"):

        class Unfinished(Operation[GetConfigInput, OutT]):
            name = "unfinished"


def test_registering_the_same_bound_method_twice_is_accepted() -> None:
    class Driver:
        def get_config(self, task: Task, params: GetConfigInput) -> GetConfigOutput:
            return GetConfigOutput(config="driver")

    driver = Driver()

    first = OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=driver.get_config
    )
    second = OperationRegistry.register(
        operation="get_config", platform="ios", connection="napalm", task=driver.get_config
    )

    assert second is first
