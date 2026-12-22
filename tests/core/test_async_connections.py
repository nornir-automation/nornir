from __future__ import annotations

import asyncio
import copy
import logging
import pickle  # noqa: S403 - this test verifies trusted local Host serialization.
import time
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterator

from nornir.core.configuration import Config
from nornir.core.exceptions import (
    ConnectionAlreadyOpen,
    ConnectionException,
    ConnectionModeMismatchError,
    ConnectionNotOpen,
    ConnectionPluginAmbiguousError,
    ConnectionPluginContractError,
    ConnectionPluginNotAsyncError,
    ConnectionPluginNotSyncError,
    SyncAsyncMismatchError,
)
from nornir.core.inventory import (
    ConnectionOptions,
    Defaults,
    Groups,
    Host,
    Hosts,
    Inventory,
)
from nornir.core.plugins.connections import (
    AsyncCapabilityConnectionPlugin,
    CapabilityConnectionPlugin,
    CapabilityConnectionPluginRegister,
    ConnectionCapability,
    ConnectionPlugin,
    ConnectionPluginRegister,
)


class LegacyPlugin:
    instances: ClassVar[list[Any]] = []

    def __init__(self) -> None:
        self.opened = 0
        self.closed = 0
        self.parameters: dict[str, Any] = {}
        self._connection = object()
        self.__class__.instances.append(self)

    @property
    def connection(self) -> object:
        return self._connection

    def open(
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        self.opened += 1
        self.parameters = {
            "hostname": hostname,
            "username": username,
            "password": password,
            "port": port,
            "platform": platform,
            "extras": extras,
            "configuration": configuration,
        }

    def close(self) -> None:
        self.closed += 1

    async def aopen(
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        raise AssertionError("legacy async extension must not be used")

    async def aclose(self) -> None:
        raise AssertionError("legacy async extension must not be used")


class SyncPlugin(LegacyPlugin):
    instances: ClassVar[list[Any]] = []

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        return frozenset({"sync"})


class AsyncPlugin:
    instances: ClassVar[list[Any]] = []
    open_gate: ClassVar[asyncio.Event | None] = None
    open_started: ClassVar[asyncio.Event | None] = None
    close_gate: ClassVar[asyncio.Event | None] = None
    close_started: ClassVar[asyncio.Event | None] = None
    fail_open: ClassVar[bool] = False
    fail_close: ClassVar[bool] = False

    def __init__(self) -> None:
        self.opened = 0
        self.closed = 0
        self.open_cancelled = 0
        self.close_cancelled = 0
        self.parameters: dict[str, Any] = {}
        self._connection = object()
        self.__class__.instances.append(self)

    @property
    def connection(self) -> object:
        return self._connection

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        return frozenset({"asyncio"})

    async def aopen(
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        self.opened += 1
        self.parameters = {
            "hostname": hostname,
            "username": username,
            "password": password,
            "port": port,
            "platform": platform,
            "extras": extras,
            "configuration": configuration,
        }
        if self.open_started is not None:
            self.open_started.set()
        try:
            if self.open_gate is not None:
                await self.open_gate.wait()
            if self.fail_open:
                raise RuntimeError("open failed")
        except asyncio.CancelledError:
            self.open_cancelled += 1
            raise

    async def aclose(self) -> None:
        if self.close_started is not None:
            self.close_started.set()
        try:
            if self.close_gate is not None:
                await self.close_gate.wait()
            else:
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            self.close_cancelled += 1
            raise
        if self.fail_close:
            raise RuntimeError("close failed")
        self.closed += 1


class DualPlugin(SyncPlugin):
    instances: ClassVar[list[Any]] = []

    def __init__(self) -> None:
        super().__init__()
        self.async_opened = 0
        self.async_closed = 0

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        return frozenset({"sync", "asyncio"})

    async def aopen(
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        self.async_opened += 1
        self.parameters = {
            "hostname": hostname,
            "username": username,
            "password": password,
            "port": port,
            "platform": platform,
            "extras": extras,
            "configuration": configuration,
        }
        await asyncio.sleep(0)

    async def aclose(self) -> None:
        await asyncio.sleep(0)
        self.async_closed += 1


class MutableCapabilitiesPlugin(DualPlugin):
    instances: ClassVar[list[Any]] = []

    def __init__(self) -> None:
        super().__init__()
        self.reported: frozenset[ConnectionCapability] = frozenset({"sync", "asyncio"})

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        return self.reported


class FailingSyncClosePlugin(SyncPlugin):
    instances: ClassVar[list[Any]] = []

    def close(self) -> None:
        self.closed += 1
        raise RuntimeError("sync close failed")


class FailingAsyncClosePlugin(AsyncPlugin):
    instances: ClassVar[list[Any]] = []
    fail_close: ClassVar[bool] = True


class FailingAsyncCloseDualPlugin(DualPlugin):
    instances: ClassVar[list[Any]] = []

    async def aclose(self) -> None:
        await asyncio.sleep(0)
        raise RuntimeError("close failed")


@pytest.fixture(autouse=True)
def isolated_connection_registries() -> Iterator[None]:
    legacy_available = ConnectionPluginRegister.available
    capability_available = CapabilityConnectionPluginRegister.available
    legacy = legacy_available.copy()
    capability = capability_available.copy()
    legacy_available.clear()
    capability_available.clear()
    for plugin in (
        LegacyPlugin,
        SyncPlugin,
        AsyncPlugin,
        DualPlugin,
        MutableCapabilitiesPlugin,
        FailingSyncClosePlugin,
        FailingAsyncClosePlugin,
        FailingAsyncCloseDualPlugin,
    ):
        plugin.instances.clear()
    AsyncPlugin.open_gate = None
    AsyncPlugin.open_started = None
    AsyncPlugin.close_gate = None
    AsyncPlugin.close_started = None
    AsyncPlugin.fail_open = False
    AsyncPlugin.fail_close = False
    yield
    legacy_available.clear()
    legacy_available.update(legacy)
    capability_available.clear()
    capability_available.update(capability)
    ConnectionPluginRegister.available = legacy_available
    CapabilityConnectionPluginRegister.available = capability_available


def configured_host() -> tuple[Host, Config]:
    config = Config()
    defaults = Defaults(
        username="default-user",
        connection_options={"transport": ConnectionOptions(port=22, extras={"source": "defaults"})},
    )
    host = Host(
        "host",
        hostname="host.example",
        platform="linux",
        connection_options={"transport": ConnectionOptions(username="host-user")},
        defaults=defaults,
    )
    return host, config


def test_legacy_and_capability_sync_opening_preserve_public_types_and_parameters() -> None:
    host, config = configured_host()
    ConnectionPluginRegister.register("legacy", LegacyPlugin)
    CapabilityConnectionPluginRegister.register("transport", SyncPlugin)

    legacy: ConnectionPlugin = host.open_connection("legacy", config)
    sync: ConnectionPlugin = host.open_connection("transport", config)

    assert isinstance(sync, SyncPlugin)
    assert host.connections == {"legacy": legacy, "transport": sync}
    assert host.get_connection("transport", config) is sync.connection
    assert sync.opened == 1
    assert sync.parameters == {
        "hostname": "host.example",
        "username": "host-user",
        "password": None,
        "port": 22,
        "platform": "linux",
        "extras": {"source": "defaults"},
        "configuration": config,
    }


def test_open_parameter_overrides_and_default_to_host_attributes_false() -> None:
    host, config = configured_host()
    CapabilityConnectionPluginRegister.register("transport", SyncPlugin)

    plugin = host.open_connection(
        "transport",
        config,
        hostname="explicit.example",
        port=443,
        extras={"source": "explicit"},
        default_to_host_attributes=False,
    )

    assert isinstance(plugin, SyncPlugin)
    assert plugin.parameters == {
        "hostname": "explicit.example",
        "username": None,
        "password": None,
        "port": 443,
        "platform": None,
        "extras": {"source": "explicit"},
        "configuration": config,
    }


def test_async_open_uses_parameters_once_and_keeps_async_only_cache_private() -> None:
    async def scenario() -> None:
        host, config = configured_host()
        CapabilityConnectionPluginRegister.register("transport", AsyncPlugin)

        first = await host.aget_connection("transport", config)
        second = await host.aget_connection("transport", config)

        plugin = AsyncPlugin.instances[0]
        assert first is second is plugin.connection
        assert plugin.opened == 1
        assert plugin.parameters["username"] == "host-user"
        assert host.connections == {}
        assert host._async_connections == {"transport": plugin}

    asyncio.run(scenario())


@pytest.mark.parametrize("async_first", [False, True])
def test_dual_connection_is_bound_to_its_opening_mode_and_stays_public(async_first: bool) -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("dual", DualPlugin)

        opened_plugin: ConnectionPlugin | AsyncCapabilityConnectionPlugin
        if async_first:
            opened_plugin = await host.aopen_connection("dual", config)
            assert host.connection_mode("dual") == "asyncio"
            with pytest.raises(ConnectionModeMismatchError) as excinfo:
                host.get_connection("dual", config)
            assert (excinfo.value.opened_in, excinfo.value.requested) == ("asyncio", "sync")
            assert "'aclose_connection(...)'" in str(excinfo.value)
            with pytest.raises(ConnectionModeMismatchError):
                host.close_connection("dual")
            transport = await host.aget_connection("dual", config)
        else:
            opened_plugin = host.open_connection("dual", config)
            assert host.connection_mode("dual") == "sync"
            with pytest.raises(ConnectionModeMismatchError) as excinfo:
                await host.aget_connection("dual", config)
            assert (excinfo.value.opened_in, excinfo.value.requested) == ("sync", "asyncio")
            assert "'close_connection(...)'" in str(excinfo.value)
            transport = host.get_connection("dual", config)

        assert isinstance(opened_plugin, DualPlugin)
        assert transport is opened_plugin.connection
        assert opened_plugin.opened + opened_plugin.async_opened == 1
        assert host.connections == {"dual": opened_plugin}
        assert host._async_connections == {}
        assert host._capability_connections["dual"].plugin is opened_plugin

        if async_first:
            await host.aclose_connection("dual")
            assert (opened_plugin.async_closed, opened_plugin.closed) == (1, 0)
            reopened: object = host.open_connection("dual", config)
            assert host.connection_mode("dual") == "sync"
        else:
            host.close_connection("dual")
            assert (opened_plugin.closed, opened_plugin.async_closed) == (1, 0)
            reopened = await host.aopen_connection("dual", config)
            assert host.connection_mode("dual") == "asyncio"
        assert reopened is not opened_plugin
        assert len(DualPlugin.instances) == 2

    asyncio.run(scenario())


def test_async_close_of_a_sync_bound_connection_calls_the_synchronous_close() -> None:
    async def scenario() -> None:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("dual", DualPlugin)
        host.get_connection("dual", Config())

        await host.aclose_connection("dual")

        plugin = DualPlugin.instances[0]
        assert (plugin.closed, plugin.async_closed) == (1, 0)
        assert host.connections == {}
        assert host._capability_connections == {}
        assert host.connection_mode("dual") is None

    asyncio.run(scenario())


def test_connection_mode_reports_the_bound_mode_for_every_kind_of_plugin() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        ConnectionPluginRegister.register("legacy", LegacyPlugin)
        CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        CapabilityConnectionPluginRegister.register("dual-sync", DualPlugin)
        CapabilityConnectionPluginRegister.register("dual-async", DualPlugin)
        names = ("legacy", "sync", "async", "dual-sync", "dual-async")
        assert [host.connection_mode(name) for name in names] == [None] * len(names)

        host.get_connection("legacy", config)
        host.get_connection("sync", config)
        await host.aget_connection("async", config)
        host.get_connection("dual-sync", config)
        await host.aget_connection("dual-async", config)

        assert [host.connection_mode(name) for name in names] == [
            "sync",
            "sync",
            "asyncio",
            "sync",
            "asyncio",
        ]
        assert host.connection_mode("missing") is None

        await host.aclose_connections()
        assert [host.connection_mode(name) for name in names] == [None] * len(names)

    asyncio.run(scenario())


def test_mode_checks_apply_before_uncached_and_cached_returns() -> None:
    async def scenario() -> None:
        config = Config()
        CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)

        sync_host = Host("sync-host")
        with pytest.raises(ConnectionPluginNotAsyncError):
            await sync_host.aget_connection("sync", config)
        assert SyncPlugin.instances[0].opened == 0
        sync_host.get_connection("sync", config)
        with pytest.raises(ConnectionPluginNotAsyncError):
            await sync_host.aget_connection("sync", config)
        assert "sync" in sync_host.connections

        async_host = Host("async-host")
        with pytest.raises(ConnectionPluginNotSyncError):
            async_host.get_connection("async", config)
        assert AsyncPlugin.instances[0].opened == 0
        await async_host.aget_connection("async", config)
        with pytest.raises(ConnectionPluginNotSyncError):
            async_host.get_connection("async", config)
        assert "async" in async_host._async_connections

    asyncio.run(scenario())


def test_legacy_async_extensions_do_not_enable_async_mode() -> None:
    async def scenario() -> None:
        host = Host("host")
        ConnectionPluginRegister.register("legacy", LegacyPlugin)

        with pytest.raises(ConnectionPluginNotAsyncError):
            await host.aget_connection("legacy", Config())

        assert LegacyPlugin.instances == []

    asyncio.run(scenario())


def test_pending_open_is_awaited_by_async_get_and_rejected_by_explicit_and_sync_paths() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        gate = asyncio.Event()
        started = asyncio.Event()
        AsyncPlugin.open_gate = gate
        AsyncPlugin.open_started = started
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        opening = asyncio.create_task(host.aopen_connection("async", config))
        await started.wait()

        waiter = asyncio.create_task(host.aget_connection("async", config))
        await asyncio.sleep(0)
        assert not waiter.done()
        with pytest.raises(ConnectionAlreadyOpen):
            await host.aopen_connection("async", config)
        with pytest.raises(ConnectionAlreadyOpen):
            host.open_connection("async", config)
        with pytest.raises(ConnectionAlreadyOpen):
            host.get_connection("async", config)
        assert not waiter.done()

        gate.set()
        plugin = await opening
        transport = await waiter
        assert isinstance(plugin, AsyncPlugin)
        assert transport is plugin.connection
        assert plugin.opened == 1
        assert len(AsyncPlugin.instances) == 1
        assert host._opening == {}

    asyncio.run(scenario())


def test_concurrent_async_gets_share_one_open() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        gate = asyncio.Event()
        AsyncPlugin.open_gate = gate
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)

        gets = asyncio.gather(
            host.aget_connection("async", config),
            host.aget_connection("async", config),
            host.aget_connection("async", config),
        )
        await asyncio.sleep(0)
        assert len(AsyncPlugin.instances) == 1
        gate.set()
        first, second, third = await gets

        plugin = AsyncPlugin.instances[0]
        assert first is second is third is plugin.connection
        assert plugin.opened == 1
        assert host._async_connections == {"async": plugin}
        assert host._opening == {}

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel", [False, True])
def test_waiters_receive_a_failed_open_and_reopen_after_a_cancelled_one(cancel: bool) -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        gate = asyncio.Event()
        started = asyncio.Event()
        AsyncPlugin.open_gate = gate
        AsyncPlugin.open_started = started
        AsyncPlugin.fail_open = not cancel
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        opening = asyncio.create_task(host.aopen_connection("async", config))
        await started.wait()
        waiter = asyncio.create_task(host.aget_connection("async", config))
        await asyncio.sleep(0)
        assert not waiter.done()

        if cancel:
            # The waiter was not cancelled: it opens the connection itself, ungated.
            AsyncPlugin.open_gate = None
            opening.cancel()
            with pytest.raises(asyncio.CancelledError):
                await opening
            transport = await waiter
            assert len(AsyncPlugin.instances) == 2
            assert transport is AsyncPlugin.instances[1].connection
            assert host._async_connections == {"async": AsyncPlugin.instances[1]}
        else:
            gate.set()
            with pytest.raises(RuntimeError, match="open failed"):
                await opening
            with pytest.raises(RuntimeError, match="open failed"):
                await waiter
            assert len(AsyncPlugin.instances) == 1
            assert host._async_connections == {}
        assert host._opening == {}

    asyncio.run(scenario())


@pytest.mark.parametrize("fail", [False, True])
def test_cancelled_waiter_does_not_cancel_the_open_for_the_others(
    fail: bool, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        gate = asyncio.Event()
        started = asyncio.Event()
        AsyncPlugin.open_gate = gate
        AsyncPlugin.open_started = started
        AsyncPlugin.fail_open = fail
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        opening = asyncio.create_task(host.aopen_connection("async", config))
        await started.wait()
        cancelled = asyncio.create_task(host.aget_connection("async", config))
        waiter = asyncio.create_task(host.aget_connection("async", config))
        await asyncio.sleep(0)

        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        gate.set()

        if fail:
            with pytest.raises(RuntimeError, match="open failed"):
                await opening
            with pytest.raises(RuntimeError, match="open failed"):
                await waiter
            assert host._async_connections == {}
        else:
            plugin = await opening
            assert await waiter is plugin.connection
            assert host._async_connections == {"async": plugin}
        assert len(AsyncPlugin.instances) == 1
        assert host._opening == {}

    with caplog.at_level(logging.ERROR, logger="asyncio"):
        asyncio.run(scenario())

    # Python 3.14 logs the failure of a shielded future whose waiter was cancelled.
    assert [record.getMessage() for record in caplog.records if record.name == "asyncio"] == []


@pytest.mark.parametrize("cancel", [False, True])
def test_failed_or_cancelled_async_open_clears_reservation_without_publishing(
    cancel: bool,
) -> None:
    async def scenario() -> None:
        host = Host("host")
        gate = asyncio.Event()
        started = asyncio.Event()
        AsyncPlugin.open_gate = gate
        AsyncPlugin.open_started = started
        AsyncPlugin.fail_open = not cancel
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        opening = asyncio.create_task(host.aopen_connection("async", Config()))
        await started.wait()

        if cancel:
            opening.cancel()
            with pytest.raises(asyncio.CancelledError):
                await opening
            assert AsyncPlugin.instances[0].open_cancelled == 1
        else:
            gate.set()
            with pytest.raises(RuntimeError, match="open failed"):
                await opening

        assert host.connections == {}
        assert host._async_connections == {}
        assert host._capability_connections == {}
        assert host._opening == {}

    asyncio.run(scenario())


def test_cancelled_async_open_releases_plugin_partial_resource() -> None:
    class PartialResourcePlugin(AsyncPlugin):
        instances: ClassVar[list[Any]] = []

        def __init__(self) -> None:
            super().__init__()
            self.partial_resource: object | None = None
            self.released = 0

        async def aopen(
            self,
            hostname: str | None,
            username: str | None,
            password: str | None,
            port: int | None,
            platform: str | None,
            extras: dict[str, Any] | None = None,
            configuration: Config | None = None,
        ) -> None:
            self.partial_resource = object()
            try:
                await super().aopen(
                    hostname,
                    username,
                    password,
                    port,
                    platform,
                    extras,
                    configuration,
                )
            except asyncio.CancelledError:
                self.partial_resource = None
                self.released += 1
                raise

    async def scenario() -> None:
        host = Host("host")
        gate = asyncio.Event()
        started = asyncio.Event()
        PartialResourcePlugin.open_gate = gate
        PartialResourcePlugin.open_started = started
        CapabilityConnectionPluginRegister.register("partial", PartialResourcePlugin)
        opening = asyncio.create_task(host.aopen_connection("partial", Config()))
        await started.wait()
        plugin = PartialResourcePlugin.instances[0]
        assert plugin.partial_resource is not None

        opening.cancel()
        with pytest.raises(asyncio.CancelledError):
            await opening

        assert plugin.partial_resource is None
        assert plugin.released == 1
        assert host._opening == {}
        assert host.connections == {}
        assert host._async_connections == {}
        assert host._capability_connections == {}

    asyncio.run(scenario())


def test_cached_provenance_survives_deregistration_replacement_and_reporting_change() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("mutable", MutableCapabilitiesPlugin)
        transport = host.get_connection("mutable", config)
        plugin = MutableCapabilitiesPlugin.instances[0]
        plugin.reported = frozenset({"sync"})
        CapabilityConnectionPluginRegister.deregister("mutable")

        assert host.get_connection("mutable", config) is transport
        # The recorded dual declaration survives: the other mode is a mode mismatch of a
        # dual connection, not a missing capability, and nothing is reopened.
        with pytest.raises(ConnectionModeMismatchError):
            await host.aget_connection("mutable", config)

        CapabilityConnectionPluginRegister.register("mutable", AsyncPlugin)
        assert host.get_connection("mutable", config) is transport
        with pytest.raises(ConnectionModeMismatchError):
            await host.aget_connection("mutable", config)
        assert len(MutableCapabilitiesPlugin.instances) == 1
        assert AsyncPlugin.instances == []

    asyncio.run(scenario())


def test_ambiguity_is_checked_on_every_cached_and_uncached_lookup() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("dual", DualPlugin)
        host.get_connection("dual", config)
        ConnectionPluginRegister.register("dual", LegacyPlugin)

        operations: tuple[Coroutine[Any, Any, Any], ...] = (
            host.aget_connection("dual", config),
            host.aopen_connection("dual", config),
        )
        with pytest.raises(ConnectionPluginAmbiguousError):
            host.get_connection("dual", config)
        with pytest.raises(ConnectionPluginAmbiguousError):
            host.open_connection("dual", config)
        for operation in operations:
            with pytest.raises(ConnectionPluginAmbiguousError):
                await operation

        await host.aclose_connection("dual")
        assert (DualPlugin.instances[0].closed, DualPlugin.instances[0].async_closed) == (1, 0)

    asyncio.run(scenario())


def test_public_cache_replacement_is_treated_as_legacy_by_identity() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("dual", DualPlugin)
        original = host.open_connection("dual", config)
        replacement = LegacyPlugin()
        replacement.open(None, None, None, None, None)
        host.connections["dual"] = replacement

        assert isinstance(original, DualPlugin)
        assert host.get_connection("dual", config) is replacement.connection
        with pytest.raises(ConnectionPluginNotAsyncError):
            await host.aget_connection("dual", config)
        host.close_connection("dual")

        assert replacement.closed == 1
        assert original.closed == 0
        assert "dual" not in host._capability_connections

    asyncio.run(scenario())


def test_conflicting_public_and_private_entries_raise_contract_error() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        await host.aget_connection("async", config)
        host.connections["async"] = LegacyPlugin()

        with pytest.raises(ConnectionPluginContractError):
            host.get_connection("async", config)
        with pytest.raises(ConnectionPluginContractError):
            await host.aget_connection("async", config)
        with pytest.raises(ConnectionPluginContractError):
            host.close_connection("async")
        with pytest.raises(ConnectionPluginContractError):
            await host.aclose_connection("async")
        with pytest.raises(ConnectionPluginContractError):
            host.connection_mode("async")

    asyncio.run(scenario())


def test_filtered_inventory_shares_host_connection_state() -> None:
    host = Host("host", data={"site": "a"})
    inventory = Inventory(Hosts({"host": host}), Groups(), Defaults())
    ConnectionPluginRegister.register("legacy", LegacyPlugin)

    filtered_host = inventory.filter(site="a").hosts["host"]
    filtered_host.get_connection("legacy", Config())

    assert filtered_host is host
    assert inventory.hosts["host"].connections == filtered_host.connections


def test_empty_host_copy_pickle_and_inventory_serialization_are_unchanged() -> None:
    host = Host("host", hostname="host.example", data={"site": "a"})
    expected_dict = host.dict()
    expected_schema = Host.schema()

    copied = copy.copy(host)
    restored = pickle.loads(pickle.dumps(host))  # noqa: S301 - data is created in this test.

    for candidate in (copied, restored):
        assert candidate.dict() == expected_dict
        assert candidate.connections == {}
        assert candidate._async_connections == {}
        assert candidate._capability_connections == {}
        assert candidate._opening == {}
    assert host.dict() == expected_dict
    assert Host.schema() == expected_schema


def test_capability_connection_state_is_immutable() -> None:
    host = Host("host")
    CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
    host.get_connection("sync", Config())

    state = host._capability_connections["sync"]
    attribute = "capabilities"
    with pytest.raises(AttributeError):
        setattr(state, attribute, frozenset({"asyncio"}))


def test_sync_close_removes_instance_and_metadata_even_when_close_fails() -> None:
    host = Host("host")
    CapabilityConnectionPluginRegister.register("failing", FailingSyncClosePlugin)
    host.get_connection("failing", Config())

    with pytest.raises(RuntimeError, match="sync close failed"):
        host.close_connection("failing")

    assert "failing" not in host.connections
    assert "failing" not in host._capability_connections
    with pytest.raises(ConnectionNotOpen):
        host.close_connection("failing")


@pytest.mark.parametrize(
    ("plugin", "mode", "message"),
    [
        (FailingAsyncClosePlugin, "asyncio", "close failed"),
        (FailingAsyncCloseDualPlugin, "asyncio", "close failed"),
        (FailingSyncClosePlugin, "sync", "sync close failed"),
    ],
    ids=["async-only", "dual-in-asyncio-mode", "sync-mode"],
)
def test_failed_async_close_removes_the_connection_so_the_next_get_opens_a_new_one(
    plugin: type[CapabilityConnectionPlugin], mode: ConnectionCapability, message: str
) -> None:
    async def get(host: Host, config: Config) -> object:
        if mode == "asyncio":
            return await host.aget_connection("conn", config)
        return host.get_connection("conn", config)

    async def scenario() -> None:
        host = Host("host")
        config = Config()
        CapabilityConnectionPluginRegister.register("conn", plugin)
        first = await get(host, config)

        with pytest.raises(RuntimeError, match=message):
            await host.aclose_connection("conn")

        assert host.connection_mode("conn") is None
        second = await get(host, config)
        assert second is not first
        assert host.connection_mode("conn") == mode

    asyncio.run(scenario())


@pytest.mark.parametrize("legacy", [True, False], ids=["legacy", "sync-capability"])
def test_async_close_keeps_the_event_loop_running_during_a_synchronous_close(
    legacy: bool,
) -> None:
    loop_steps = 0
    loop_steps_during_close: list[int] = []

    def slow_close() -> None:
        before = loop_steps
        time.sleep(0.1)
        loop_steps_during_close.append(loop_steps - before)

    class SlowLegacyPlugin(LegacyPlugin):
        instances: ClassVar[list[Any]] = []

        def close(self) -> None:
            slow_close()

    class SlowSyncPlugin(SyncPlugin):
        instances: ClassVar[list[Any]] = []

        def close(self) -> None:
            slow_close()

    async def count_loop_steps() -> None:
        nonlocal loop_steps
        while True:
            loop_steps += 1
            await asyncio.sleep(0)

    async def scenario() -> None:
        host = Host("host")
        if legacy:
            ConnectionPluginRegister.register("slow", SlowLegacyPlugin)
        else:
            CapabilityConnectionPluginRegister.register("slow", SlowSyncPlugin)
        host.get_connection("slow", Config())
        counter = asyncio.create_task(count_loop_steps())
        await asyncio.sleep(0)
        try:
            await host.aclose_connection("slow")
        finally:
            counter.cancel()

        assert loop_steps_during_close != [0]
        assert len(loop_steps_during_close) == 1
        assert host.connection_mode("slow") is None

    asyncio.run(scenario())


def test_successful_async_open_caches_the_connection_even_if_its_sync_methods_change() -> None:
    class ChangesSyncMethodsWhileOpening(DualPlugin):
        instances: ClassVar[list[Any]] = []

        async def aopen(
            self,
            hostname: str | None,
            username: str | None,
            password: str | None,
            port: int | None,
            platform: str | None,
            extras: dict[str, Any] | None = None,
            configuration: Config | None = None,
        ) -> None:
            await super().aopen(hostname, username, password, port, platform, extras, configuration)
            # A plugin that replaces its own synchronous close while opening.
            vars(self)["close"] = None

    async def scenario() -> None:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("changing", ChangesSyncMethodsWhileOpening)

        await host.aopen_connection("changing", Config())

        assert host.connection_mode("changing") == "asyncio"
        await host.aclose_connection("changing")
        plugin = ChangesSyncMethodsWhileOpening.instances[0]
        assert (plugin.async_opened, plugin.async_closed) == (1, 1)
        assert host.connection_mode("changing") is None

    asyncio.run(scenario())


def test_cancelled_async_close_removes_the_connection_so_the_next_get_opens_a_new_one() -> None:
    async def scenario() -> None:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        first = await host.aget_connection("async", Config())
        plugin = AsyncPlugin.instances[0]

        close_started = asyncio.Event()
        AsyncPlugin.close_started = close_started
        AsyncPlugin.close_gate = asyncio.Event()
        close = asyncio.create_task(host.aclose_connection("async"))
        await close_started.wait()
        close.cancel()
        with pytest.raises(asyncio.CancelledError):
            await close

        assert plugin.close_cancelled == 1
        assert host.connection_mode("async") is None
        AsyncPlugin.close_started = None
        AsyncPlugin.close_gate = None
        assert await host.aget_connection("async", Config()) is not first

    asyncio.run(scenario())


def test_async_bulk_cleanup_closes_both_stores_through_each_bound_mode() -> None:
    async def scenario() -> None:
        host = Host("host")
        config = Config()
        ConnectionPluginRegister.register("legacy", LegacyPlugin)
        CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        CapabilityConnectionPluginRegister.register("dual-sync", DualPlugin)
        CapabilityConnectionPluginRegister.register("dual-async", DualPlugin)
        host.get_connection("legacy", config)
        host.get_connection("sync", config)
        await host.aget_connection("async", config)
        host.get_connection("dual-sync", config)
        await host.aget_connection("dual-async", config)

        await host.aclose_connections()

        assert LegacyPlugin.instances[0].closed == 1
        assert SyncPlugin.instances[0].closed == 1
        assert AsyncPlugin.instances[0].closed == 1
        dual_sync, dual_async = DualPlugin.instances
        assert (dual_sync.closed, dual_sync.async_closed) == (1, 0)
        assert (dual_async.async_closed, dual_async.closed) == (1, 0)
        assert host.connections == {}
        assert host._async_connections == {}
        assert host._capability_connections == {}

    asyncio.run(scenario())


def test_async_close_keeps_a_replacement_cached_while_the_old_connection_closes() -> None:
    class ReplacingDual(DualPlugin):
        instances: ClassVar[list[Any]] = []

        async def aclose(self) -> None:
            host.connections["dual"] = replacement
            await asyncio.sleep(0)
            self.async_closed += 1

    async def scenario() -> None:
        CapabilityConnectionPluginRegister.register("dual", ReplacingDual)
        await host.aget_connection("dual", Config())
        plugin: ReplacingDual = ReplacingDual.instances[0]

        await host.aclose_connection("dual")

        assert host.connections["dual"] is replacement
        assert "dual" not in host._capability_connections
        assert plugin.async_closed == 1
        assert host.get_connection("dual", Config()) is replacement.connection

    host = Host("host")
    replacement = LegacyPlugin()
    asyncio.run(scenario())


@pytest.fixture
def inventory_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    # Nornir's logging configuration stops "nornir" from propagating to the root logger,
    # where caplog listens, so attach its handler to the inventory logger directly.
    # Stop this logger from propagating as well: when no earlier test has applied Nornir's
    # logging configuration, each record would otherwise reach the handler twice.
    logger = logging.getLogger("nornir.core.inventory")
    propagate = logger.propagate
    logger.propagate = False
    logger.addHandler(caplog.handler)
    try:
        yield caplog
    finally:
        logger.removeHandler(caplog.handler)
        logger.propagate = propagate


def test_sync_bulk_cleanup_attempts_every_entry_and_raises_the_first_error(
    inventory_log: pytest.LogCaptureFixture,
) -> None:
    async def prepare() -> Host:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("failing", FailingSyncClosePlugin)
        CapabilityConnectionPluginRegister.register("later", SyncPlugin)
        CapabilityConnectionPluginRegister.register("async", AsyncPlugin)
        host.get_connection("failing", Config())
        host.get_connection("later", Config())
        await host.aget_connection("async", Config())
        return host

    host = asyncio.run(prepare())
    with pytest.raises(RuntimeError, match="sync close failed"):
        host.close_connections()

    assert "failing" not in host.connections
    assert "later" not in host.connections
    assert SyncPlugin.instances[0].closed == 1
    assert "async" in host._async_connections
    # The error that is not raised, for the asyncio-only entry, is logged instead.
    [record] = inventory_log.records
    assert record.getMessage() == "Host 'host': closing connection 'async' also failed"
    assert record.exc_info is not None
    assert isinstance(record.exc_info[1], ConnectionPluginNotSyncError)

    with pytest.raises(ConnectionPluginNotSyncError):
        host.close_connections()
    assert "async" in host._async_connections


def test_sync_bulk_cleanup_closes_sync_entries_before_raising_the_asyncio_bound_mismatch() -> None:
    async def prepare() -> Host:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("dual", DualPlugin)
        ConnectionPluginRegister.register("legacy", LegacyPlugin)
        CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
        await host.aget_connection("dual", Config())
        host.get_connection("legacy", Config())
        host.get_connection("sync", Config())
        return host

    host = asyncio.run(prepare())
    assert list(host.connections) == ["dual", "legacy", "sync"]

    with pytest.raises(ConnectionModeMismatchError) as excinfo:
        host.close_connections()

    assert (excinfo.value.opened_in, excinfo.value.requested) == ("asyncio", "sync")
    assert LegacyPlugin.instances[0].closed == 1
    assert SyncPlugin.instances[0].closed == 1
    assert list(host.connections) == ["dual"]
    assert host.connection_mode("dual") == "asyncio"
    dual = DualPlugin.instances[0]
    assert (dual.closed, dual.async_closed) == (0, 0)


def test_async_bulk_cleanup_attempts_all_and_raises_first_ordinary_error(
    inventory_log: pytest.LogCaptureFixture,
) -> None:
    class FirstFailure(AsyncPlugin):
        instances: ClassVar[list[Any]] = []
        fail_close: ClassVar[bool] = True

    class SecondFailure(AsyncPlugin):
        instances: ClassVar[list[Any]] = []
        fail_close: ClassVar[bool] = True

    async def scenario() -> None:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("first", FirstFailure)
        CapabilityConnectionPluginRegister.register("second", SecondFailure)
        CapabilityConnectionPluginRegister.register("sync", SyncPlugin)
        await host.aget_connection("first", Config())
        await host.aget_connection("second", Config())
        host.get_connection("sync", Config())

        with pytest.raises(RuntimeError, match="close failed"):
            await host.aclose_connections()

        assert FirstFailure.instances[0].closed == 0
        assert SecondFailure.instances[0].closed == 0
        assert SyncPlugin.instances[0].closed == 1
        assert host._async_connections == {}
        assert host.connections == {}
        [record] = inventory_log.records
        assert record.getMessage() == "Host 'host': closing connection 'second' also failed"
        assert record.exc_info is not None
        assert record.exc_info[1] is not None
        assert str(record.exc_info[1]) == "close failed"

    asyncio.run(scenario())


def test_async_bulk_cleanup_propagates_cancellation_without_later_attempts() -> None:
    class CancellingPlugin(AsyncPlugin):
        instances: ClassVar[list[Any]] = []

        async def aclose(self) -> None:
            raise asyncio.CancelledError

    async def scenario() -> None:
        host = Host("host")
        CapabilityConnectionPluginRegister.register("cancel", CancellingPlugin)
        CapabilityConnectionPluginRegister.register("later", AsyncPlugin)
        await host.aget_connection("cancel", Config())
        await host.aget_connection("later", Config())

        with pytest.raises(asyncio.CancelledError):
            await host.aclose_connections()

        assert "cancel" not in host._async_connections
        assert "later" in host._async_connections
        assert AsyncPlugin.instances[0].closed == 0

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "error",
    [
        ConnectionPluginNotAsyncError("name"),
        ConnectionPluginNotSyncError("name"),
        ConnectionModeMismatchError("name", "sync", "asyncio"),
        ConnectionPluginAmbiguousError("name"),
        ConnectionPluginContractError("name", "reason"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_connection_errors_are_connection_exceptions(error: ConnectionException) -> None:
    assert isinstance(error, ConnectionException)
    assert error.connection == "name"
    assert "'name'" in str(error)
    if isinstance(error, SyncAsyncMismatchError):
        assert type(error).__mro__.index(SyncAsyncMismatchError) < type(error).__mro__.index(
            ConnectionException
        )
