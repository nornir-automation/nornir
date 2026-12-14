---
name: nornir-choosing-connection-plugins
description: Use when selecting or configuring a Nornir 3.7+ connection plugin (driver) for a device or platform, such as nornir_netmiko, nornir_napalm, nornir_scrapli or nornir_netconf, when checking whether a plugin supports sync, asyncio or both, or when opening and closing connections. Triggers on connection_options in inventory, platform names, host.get_connection(), host.aget_connection(), ConnectionModeMismatchError or nr.close_connections().
---

# Choosing a Nornir connection plugin

Targets Nornir 3.7.0b1. The new APIs can still change before 3.7.0.

## Compare the plugins

| | nornir_netmiko | nornir_napalm | nornir_scrapli | nornir_netconf |
| --- | --- | --- | --- | --- |
| Connection names | `netmiko` | `napalm` | `scrapli`, `scrapli_cfg`, `scrapli_netconf` | `netconf` |
| Library | Netmiko | NAPALM | scrapli, scrapli_cfg, scrapli_netconf | ncclient |
| Protocol | SSH CLI; Telnet and serial for some device types | depends on the NAPALM driver (see below) | SSH CLI, NETCONF | NETCONF |
| Result of the tasks | command output as text, or parsed with TextFSM, TTP or Genie | Python dicts from NAPALM getters | text, with the scrapli response in `scrapli_response` for parsing with TextFSM or Genie | `RpcResult` dataclass holding the RPC reply |
| Configuration tasks | send config, commit, save | replace or merge, compare, commit, commit confirm, rollback, validate | send configs; with `scrapli_cfg`: load, diff, commit, abort | edit-config, commit, lock, validate |
| Supports `asyncio` | no | no | `scrapli` and `scrapli_cfg` in the pre-release 1.6.0a1; `scrapli_netconf` no | no |
| Latest release | 1.0.1 (December 2023) | 0.6.0 (August 2026) | 1.6.0a1 pre-release (1.x line) | 2.1.0 (October 2024) |

The tasks of all four plugins are annotated with a bare `-> Result`, so their results have the type `Any` in Nornir 3.7. To get a typed result, call the plugin task from your own task and return a typed value; see the `nornir-writing-tasks` skill.

## Choose by need

- **The tasks are `async def` on `AsyncioRunner`:** only nornir_scrapli 1.6.0a1 supports asyncio, for the `scrapli` and `scrapli_cfg` connections. See "nornir_scrapli and asyncio" below.
- **The same structured data from devices of different vendors:** nornir_napalm. NAPALM getters return the same dict structure for every driver, on the platforms that the NAPALM drivers support.
- **Configuration replace or merge with diff and rollback:** nornir_napalm, or nornir_scrapli with the `scrapli_cfg` connection. Check the NAPALM configuration support matrix for the platform, because commit confirm, atomic changes and rollback differ between drivers.
- **A platform outside the NAPALM and scrapli core drivers, over SSH:** nornir_netmiko. Netmiko lists a large number of platforms, in three groups: regularly tested, limited testing and experimental. scrapli supports more platforms through scrapli_community.
- **NETCONF:** nornir_netconf (ncclient), or the `scrapli_netconf` connection of nornir_scrapli. Both are sync only.

## nornir_netmiko

- Install with `pip install nornir_netmiko`. Tasks: `netmiko_send_command`, `netmiko_send_config`, `netmiko_multiline`, `netmiko_commit`, `netmiko_save_config`, `netmiko_file_transfer`.
- The connection maps NAPALM platform names to Netmiko device types: `ios` → `cisco_ios`, `nxos` and `nxos_ssh` → `cisco_nxos`, `eos` → `arista_eos`, `junos` → `juniper_junos`, `iosxr` → `cisco_xr`. Any other `platform` value is passed to Netmiko as the device type.
- `extras` under `connection_options.netmiko` are passed to Netmiko's `ConnectHandler`, for example `secret` or `session_log`.
- `netmiko_send_command` passes extra arguments to Netmiko's `send_command`, so `use_textfsm=True`, `use_ttp=True` or `use_genie=True` return parsed output.

```yaml
router1:
  platform: ios
  connection_options:
    netmiko:
      extras:
        secret: secret
        session_log: router1.txt
```

## nornir_napalm

- Install with `pip install nornir_napalm`. Tasks: `napalm_get`, `napalm_cli`, `napalm_configure`, `napalm_confirm_commit`, `napalm_rollback`, `napalm_ping`, `napalm_validate`. Version 0.6.0 requires Python 3.10 or later and ships a `py.typed` marker.
- `platform` is the NAPALM driver name. NAPALM core drivers:

  | Driver | Platform | Backend library | Structured data |
  | --- | --- | --- | --- |
  | `eos` | Arista EOS | pyeapi | yes |
  | `junos` | Juniper Junos | junos-eznc | yes |
  | `iosxr_netconf` | Cisco IOS-XR | ncclient | yes |
  | `iosxr` | Cisco IOS-XR (XML agent) | pyIOSXR | no |
  | `nxos` | Cisco NX-OS (NX-API) | pynxos | yes |
  | `nxos_ssh` | Cisco NX-OS over SSH | Netmiko | no |
  | `ios` | Cisco IOS | Netmiko | no |

- `extras` under `connection_options.napalm` are passed to the NAPALM driver constructor. Driver-specific options go under `optional_args`, for example `{"optional_args": {"global_delay_factor": 2}}`.
- `napalm_get` takes a list of getters, such as `getters=["facts", "interfaces"]`, and returns one dict entry per getter.

## nornir_scrapli

- Pin the release line. The major version of nornir_scrapli matches the major version of scrapli: `nornir-scrapli>=1,<2` for scrapli v1, `>=2,<3` for scrapli v2. `pip install nornir-scrapli` without a constraint installs the latest calendar version, which is a 1.x release. scrapli v2 changes the inventory `extras` and the task arguments, and the `cfg_*` tasks are not available in 2.x.
- Tasks in `nornir_scrapli.tasks`: CLI tasks (`send_command`, `send_commands`, `send_config`, `send_configs`, `send_interactive`, `get_prompt`, and the `_from_file` variants), `cfg_*` tasks for `scrapli_cfg`, and `netconf_*` tasks for `scrapli_netconf`.
- The `scrapli` connection maps NAPALM platform names to scrapli platforms: `ios` → `cisco_iosxe`, `nxos` → `cisco_nxos`, `iosxr` → `cisco_iosxr`, `eos` → `arista_eos`, `junos` → `juniper_junos`. Any other value must be a scrapli or scrapli_community platform. `platform` is required.
- The result holds the scrapli `Response` in `scrapli_response`, for example `result["host"].scrapli_response.textfsm_parse_output()`.
- Select the transport under `connection_options.scrapli.extras.transport`. The default for sync connections is `system`.

### nornir_scrapli and asyncio

The pre-release `nornir-scrapli[asyncio]==1.6.0a1` requires Nornir 3.7.0a1 or later.

- `nornir_scrapli.async_tasks` has async versions of the CLI tasks and the `cfg_*` tasks, with the same arguments and results. NETCONF tasks stay sync only.
- The `scrapli` and `scrapli_cfg` connections declare both `sync` and `asyncio`, with the same connection names and inventory. When `transport` is not set, an async connection uses `asyncssh` (installed by the `asyncio` extra). The `system` and `paramiko` transports cannot open an async connection.
- The plugins are registered in `nornir.plugins.capability_connections`. `InitNornir` finds them. If you build a `Nornir` object without `InitNornir`, register `ScrapliCore` and `ScrapliConfig` with `CapabilityConnectionPluginRegister`.
- When a run is cancelled or a host passes its time limit, Nornir does not close the connections of that host. The scrapli driver can hold unread output or stay in configuration mode. Close the connections of the hosts in `nr.data.failed_hosts` before running another task on them:

```python
for host in nr.inventory.hosts.values():
    if host.name in nr.data.failed_hosts:
        await host.aclose_connections()
```

- On `ThreadedRunner` and `SerialRunner`, a sync scrapli task sends all its commands in one call, so a cancellation or a time limit cannot interrupt it.

## nornir_netconf

- Install with `pip install nornir_netconf`. Tasks: `netconf_get`, `netconf_get_config`, `netconf_edit_config`, `netconf_commit`, `netconf_lock`, `netconf_validate`, `netconf_capabilities`, `netconf_get_schemas`.
- `extras` under `connection_options.netconf` are passed to ncclient, for example `hostkey_verify`, `timeout`, `allow_agent` and `look_for_keys`. Set `port: 830` for NETCONF over SSH.
- Most tasks return an `RpcResult` dataclass in `Result.result`, with the reply in `rpc`. `netconf_lock` returns the ncclient manager, so that one locked session can be passed from task to task.

## Match the plugin to the runner

In Nornir 3.7, a connection plugin declares the execution modes it supports: `sync`, `asyncio` or both. The runner does not change what a plugin supports.

- Plugins registered the old way (`ConnectionPluginRegister`, entry-point group `nornir.plugins.connections`) are sync only. Use them from `def` tasks on `ThreadedRunner` or `SerialRunner`.
- Plugins registered in `CapabilityConnectionPluginRegister` (entry-point group `nornir.plugins.capability_connections`) declare `sync`, `asyncio` or both.
- An `async def` task on `AsyncioRunner` needs a plugin that declares `asyncio`. `aget_connection` raises a sync/async mismatch error for a plugin that does not declare `asyncio`.

## Get a connection in a task

- In a `def` task, call `task.host.get_connection(name, task.nornir.config)`.
- In an `async def` task, call `await task.host.aget_connection(name, task.nornir.config)`.

There is one connection for each host and connection name, bound to the mode that opened it. `task.host.connection_mode(name)` returns `"sync"`, `"asyncio"` or `None`. Asking for the other mode raises `ConnectionModeMismatchError` and does not reopen the connection. Close it first, then open it in the other mode.

Concurrent `aget_connection` calls for a name that is still opening, for example from sub-tasks started with `asyncio.gather`, wait for that open and share the connection.

## Close connections

- Sync code: `nr.close_connections()`, or `task.host.close_connection(name)`.
- Async code: use `async with nr:`, or await `nr.aclose_connections(on_good=True, on_failed=True)`, `host.aclose_connection(name)` or `host.aclose_connections()`. Async cleanup closes connections in both modes on a host.
- The default selection of `nr.close_connections()` skips failed hosts. Pass `on_failed=True` to close them too.
- In 3.7, `Host.close_connections` tries every connection, then raises the first error. Before, it stopped at the first error.

## Connection options in the inventory

Nornir reads connection parameters from the inventory when it opens a connection. Set common attributes (`hostname`, `username`, `password`, `platform`, `port`) on the host, group or defaults, and override them for one connection under `connection_options.<name>`. Plugin-specific options go under `connection_options.<name>.extras`.

## Sources

- [nornir_netmiko README](https://github.com/ktbyers/nornir_netmiko) and [Netmiko supported platforms](https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md)
- [nornir_napalm documentation](https://nornir.tech/nornir_napalm/), [nornir_napalm changelog](https://github.com/nornir-automation/nornir_napalm/blob/main/CHANGELOG.md) and [NAPALM supported devices](https://napalm.readthedocs.io/en/latest/support/)
- [nornir_scrapli documentation](https://scrapli.github.io/nornir_scrapli/), [nornir_scrapli versioning](https://scrapli.github.io/nornir_scrapli/user_guide/versioning), [nornir_scrapli platform map](https://github.com/scrapli/nornir_scrapli/blob/main/nornir_scrapli/connection.py)
- [nornir_scrapli asyncio guide (1.6.0a1)](https://github.com/scrapli/nornir_scrapli/blob/1.6.0a1/docs/user_guide/asyncio.md) and [nornir_scrapli pull request #179](https://github.com/scrapli/nornir_scrapli/pull/179)
- [nornir_netconf README](https://github.com/h4ndzdatm0ld/nornir_netconf)
- [Writing capability-aware connection plugins](https://nornir.readthedocs.io/en/develop/howto/writing_capability_connection_plugins.html)
- [How to handle connections to devices](https://nornir.readthedocs.io/en/develop/howto/handling_connections.html)
