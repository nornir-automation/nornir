"""Contracts and registers of connection plugins.

:class:`ConnectionPlugin` is the synchronous contract that existing plugins implement.
:class:`CapabilityConnectionPlugin` and its facets are for plugins that declare whether
they support synchronous use, asyncio use, or both.

.. rubric:: Design notes

- A capability-aware plugin declares its modes in ``get_capabilities()``. Detecting the
  modes from the methods a plugin has was rejected: a plugin can have an asynchronous
  helper without supporting asyncio use. A third value ``"both"`` was rejected in favour
  of a set of the two modes.
- Capability-aware plugins have their own register and their own entry-point group,
  ``nornir.plugins.capability_connections``. A plugin found in the legacy group cannot
  be told apart from a legacy plugin that happens to have asynchronous methods, so the
  legacy group keeps meaning "synchronous only".
- ``PluginRegister.available`` is a class attribute, shared by every register that does
  not assign its own. :data:`CapabilityConnectionPluginRegister` assigns its own
  dictionary, so a name is found only where it was registered. Changing the storage of
  ``PluginRegister`` itself was left out, because existing code relies on it.
- A name registered in both registers is an error, whatever the mode of the call.
  Choosing a register from the mode was rejected: the same name would then mean two
  plugins.
- A connection is bound to the mode that opened it, and
  :class:`~nornir.core.inventory.Host` records the mode. The synchronous and asyncio
  transports of the client libraries surveyed (Scrapli, httpx, asyncssh, paramiko,
  netmiko) are different objects, so serving one open connection from both modes was
  rejected. Recording the mode on the host means a plugin keeps no mode state.
- Concurrent ``aget_connection`` calls for a name that is opening wait on one future
  for that name. A lock for each name was rejected: the second caller would repeat the
  lookup, where a future carries the outcome of the open.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from nornir.core.configuration import Config
from nornir.core.plugins.register import PluginRegister

CONNECTIONS_PLUGIN_PATH = "nornir.plugins.connections"
CAPABILITY_CONNECTIONS_PLUGIN_PATH = "nornir.plugins.capability_connections"

ConnectionCapability = Literal["sync", "asyncio"]


class ConnectionPlugin(Protocol):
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
        """Connect to the device.

        Populates the attribute :attr:`connection` with the underlying connection.
        """

    def close(self) -> None:
        """Close the connection with the device."""

    @property
    def connection(self) -> Any:
        """Established connection."""


class CapabilityConnectionPlugin(Protocol):
    """Common contract for plugins in the capability-aware registry.

    Plugins are constructible without arguments and without device I/O. Capability
    reporting is synchronous, performs no device I/O, and is stable for the lifetime
    of the instance. Operations are required only for the capabilities declared.
    """

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        """Return exactly ``{'sync'}``, ``{'asyncio'}``, or both capabilities."""
        ...

    @property
    def connection(self) -> Any:
        """The established transport after a successful open."""


class SyncCapabilityConnectionPlugin(ConnectionPlugin, CapabilityConnectionPlugin, Protocol):
    """Capability-aware plugin with synchronous open and close operations."""


class AsyncCapabilityConnectionPlugin(CapabilityConnectionPlugin, Protocol):
    """Capability-aware plugin with native asynchronous operations.

    Both operations are native coroutine methods and must not block the event loop.
    An unsuccessful or cancelled open releases acquired resources, and close is
    idempotent, including after an unsuccessful opening attempt.
    """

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
        """Establish the connection using the legacy open parameter contract."""

    async def aclose(self) -> None:
        """Close the transport; safe to call more than once."""


class DualCapabilityConnectionPlugin(
    SyncCapabilityConnectionPlugin, AsyncCapabilityConnectionPlugin, Protocol
):
    """Plugin that opens in either mode; the connection is bound to that mode until closed.

    Each mode may create its own transport object. The Host records the opening mode and
    rejects access from the other mode, so the plugin keeps no mode state of its own.
    """


ConnectionPluginRegister: PluginRegister[type[ConnectionPlugin]] = PluginRegister(
    CONNECTIONS_PLUGIN_PATH
)

CapabilityConnectionPluginRegister: PluginRegister[type[CapabilityConnectionPlugin]] = (
    PluginRegister(CAPABILITY_CONNECTIONS_PLUGIN_PATH)
)
CapabilityConnectionPluginRegister.available = {}
