---
name: nornir-choosing-connection-plugins
description: Use when selecting or configuring a Nornir 3.7+ connection plugin (driver) for a device or platform, such as nornir_netmiko, nornir_napalm or nornir_scrapli, when checking whether a plugin supports sync, asyncio or both, or when opening and closing connections. Triggers on connection_options in inventory, platform names, host.get_connection(), host.aget_connection(), ConnectionModeMismatchError or nr.close_connections().
---

# Choosing a Nornir connection plugin

Targets Nornir 3.7.0.

## Choose by task

| Need | Plugin | Connection | Check first |
| --- | --- | --- | --- |
| SSH CLI commands, configuration or file transfer | `nornir_netmiko` | `netmiko` | Device type and command parser support |
| Structured facts and interfaces across vendors | `nornir_napalm` | `napalm` | Getter support for each driver |
| Configuration diff, merge, replace or rollback | `nornir_napalm` | `napalm` | Driver support for the requested commit and rollback behavior |
| Scrapli CLI, configuration workflows or NETCONF | `nornir_scrapli` | `scrapli`, `scrapli_cfg` or `scrapli_netconf` | Which tasks, transports and connection names the installed package provides |

For a common input and output across different vendor tasks, see [Operations](https://nornir.readthedocs.io/en/stable/howto/operations.html). For typed results, check the plugin task's return annotation. If it returns a bare `Result`, wrap it in a task that validates and returns a typed value. See the `nornir-writing-tasks` skill.

## nornir_netmiko

- Import tasks from `nornir_netmiko.tasks`, including `netmiko_send_command`, `netmiko_send_config`, `netmiko_multiline`, `netmiko_commit`, `netmiko_save_config` and `netmiko_file_transfer`.
- The connection maps these NAPALM platform names to Netmiko device types. `ios` → `cisco_ios`, `nxos` and `nxos_ssh` → `cisco_nxos`, `eos` → `arista_eos`, `junos` → `juniper_junos`, `iosxr` → `cisco_xr`. Any other `platform` value is passed to Netmiko as the device type.
- `extras` under `connection_options.netmiko` are passed to Netmiko's `ConnectHandler`, for example `secret` or `session_log`.
- `netmiko_send_command` passes extra arguments to Netmiko's `send_command`, so you can request parsing with `use_textfsm=True`, `use_ttp=True` or `use_genie=True`. Check the returned type before processing the output.

For example, set the connection timeout for one host in `hosts.yaml` with `SimpleInventory`.

```yaml
router1:
  platform: ios
  connection_options:
    netmiko:
      extras:
        conn_timeout: 15
```

## nornir_napalm

- Import tasks from `nornir_napalm.plugins.tasks`, including `napalm_get`, `napalm_cli`, `napalm_configure`, `napalm_confirm_commit`, `napalm_rollback`, `napalm_ping` and `napalm_validate`.
- Set `platform` to the NAPALM driver name. Examples include `ios`, `junos`, `eos`, `nxos` and `nxos_ssh`. Check the [NAPALM support matrix](https://napalm.readthedocs.io/en/latest/support/) for the target driver and operation.
- `extras` under `connection_options.napalm` are passed to the NAPALM driver constructor. Driver-specific options go under `optional_args`, for example `{"optional_args": {"global_delay_factor": 2}}`.
- `napalm_get` takes a list of getters, such as `getters=["facts", "interfaces"]`, and returns one dict entry per getter.

## nornir_scrapli

- Import synchronous CLI tasks such as `send_command`, `send_configs` and `get_prompt` from `nornir_scrapli.tasks`. Check that the installed package provides the corresponding `cfg_*` or `netconf_*` tasks before choosing those connections.
- The `scrapli` connection uses these mappings for NAPALM platform names. `ios` → `cisco_iosxe`, `nxos` → `cisco_nxos`, `iosxr` → `cisco_iosxr`, `eos` → `arista_eos`, `junos` → `juniper_junos`. Any other value must be a scrapli or scrapli_community platform. `platform` is required.
- The result holds the scrapli `Response` in `scrapli_response`, for example `result["host"].scrapli_response.textfsm_parse_output()`.
- Set the transport under `connection_options.scrapli.extras.transport`. Check that it supports the selected mode. For async tasks, verify that your installed package provides `nornir_scrapli.async_tasks` and that the specific connection declares `asyncio`. Check CLI, configuration and NETCONF support separately.

## Check the installed plugin before choosing a runner

Changing runners cannot make a synchronous plugin asynchronous. Inspect the project's installed entry points with the same Python environment that runs the script. The following example lists connection names and modes without opening a device connection.

```python
from importlib.metadata import entry_points

for entry in entry_points(group="nornir.plugins.connections"):
    print(entry.name, "sync")

for entry in entry_points(group="nornir.plugins.capability_connections"):
    plugin = entry.load()()
    print(entry.name, sorted(plugin.get_capabilities()))
```

- Legacy plugins in `ConnectionPluginRegister` support synchronous tasks on `ThreadedRunner` and `SerialRunner`.
- Plugins in `CapabilityConnectionPluginRegister` declare `sync`, `asyncio` or both. Register each connection name only once across both registries. The example above lists installed entry points only. Also check for registrations made in application code.
- Use `InitNornir` or `AInitNornir` to discover installed connection plugins. When building a `Nornir` instance directly, register the classes explicitly.

## Get a connection in a task

- In a `def` task, call `task.host.get_connection(name, task.nornir.config)`.
- In an `async def` task, call `await task.host.aget_connection(name, task.nornir.config)`.
- `ConnectionPluginNotAsyncError` or `ConnectionPluginNotSyncError` means the plugin lacks the requested capability. Choose a matching plugin or execution mode.
- `ConnectionModeMismatchError` means a dual-mode connection is already open in the other mode. Check `task.host.connection_mode(name)` for `"sync"`, `"asyncio"` or `None`. Close the connection before reopening in another mode.
- Concurrent `aget_connection` calls for the same host and name share an in-progress open. Serialize commands if the underlying client cannot handle concurrent use.

## Close connections

- For synchronous runs use `with nr:` or `nr.close_connections(on_failed=True)`. For async runs use `async with nr:` or `await nr.aclose_connections(on_failed=True)`. Both context managers include failed hosts. Both explicit methods skip failed hosts by default.
- On one host, use `host.close_connection(name)` for a synchronous connection. Use `await host.aclose_connection(name)` for either mode. Async cleanup runs a synchronous close in a worker thread.
- Once closing starts, Nornir removes the connection from the host. If closing fails or is cancelled, the next request opens a new connection. Host-level bulk cleanup tries every connection after ordinary errors, logs later errors and raises the first one.
- Cancelling or timing out a task does not close its connections. A blocking call can continue past a deadline. Wait for active I/O to finish before closing or reusing the connection. After an interrupted configuration change, verify device state before retrying.

## Connection options in the inventory

Set common parameters (`hostname`, `username`, `password`, `platform`, `port`) on the host, group or defaults. Override them for a connection under `connection_options.<name>`. Put plugin-specific options under `connection_options.<name>.extras`. An Operation uses the connection's platform when set, then the host's platform.

## Documentation

- [Host connections](https://nornir.readthedocs.io/en/stable/howto/handling_connections.html) and [async connection examples](https://nornir.readthedocs.io/en/stable/howto/handling_connections.html#From-asynchronous-tasks)
- [Writing capability-aware connection plugins](https://nornir.readthedocs.io/en/stable/howto/writing_capability_connection_plugins.html)
- [Connection cleanup in Nornir 3.7](https://nornir.readthedocs.io/en/stable/upgrading/3_7.html#connection-cleanup)
- [nornir_netmiko](https://github.com/ktbyers/nornir_netmiko) and [Netmiko platforms](https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md)
- [nornir_napalm tasks and usage](https://github.com/nornir-automation/nornir_napalm)
- [nornir_scrapli documentation](https://scrapli.github.io/nornir_scrapli/) and [asyncio guide for the development branch](https://github.com/scrapli/nornir_scrapli/blob/develop-v1/docs/user_guide/asyncio.md)
