---
name: nornir-choosing-connection-plugins
description: Use when selecting or configuring a Nornir 3.7+ connection plugin (driver) for a device or platform, such as nornir_netmiko, nornir_napalm or nornir_scrapli, when checking whether a plugin supports sync, asyncio or both, or when opening and closing connections. Triggers on connection_options in inventory, platform names, host.get_connection(), host.aget_connection(), ConnectionModeMismatchError or nr.close_connections().
---

# Choosing a Nornir connection plugin

Targets Nornir 3.7.0.

## Compare the plugins

| | nornir_netmiko | nornir_napalm | nornir_scrapli |
| --- | --- | --- | --- |
| Connection names | `netmiko` | `napalm` | `scrapli`, `scrapli_netconf`; `scrapli_cfg` in 1.x only |
| Library | Netmiko | NAPALM | scrapli, scrapli_cfg, scrapli_netconf |
| Protocol | SSH CLI; Telnet and serial for some device types | depends on the NAPALM driver (see below) | SSH CLI, NETCONF |
| Result of the tasks | command output as text, or parsed with TextFSM, TTP or Genie | Python dicts from NAPALM getters | text, with the scrapli response in `scrapli_response` for parsing with TextFSM or Genie |
| Configuration tasks | send config, commit, save | replace or merge, compare, commit, commit confirm, rollback, validate | send configs; with `scrapli_cfg`: load, diff, commit, abort |
| Supports `asyncio` | no | no | 1.6.0: `scrapli` and `scrapli_cfg`. 2.0.0: `scrapli` and `scrapli_netconf` |

The tasks of nornir_netmiko, nornir_napalm and nornir_scrapli 2.0.0 are annotated with a bare `-> Result`, so their results have the type `Any` in Nornir 3.7. The tasks of nornir_scrapli 1.6.0 declare the type of their result, such as `str` for `send_command`. To get a typed result from the other plugins, call the plugin task from your own task and return a typed value; see the `nornir-writing-tasks` skill.

## Choose by need

- **The tasks are `async def` on `AsyncioRunner`:** only nornir_scrapli supports asyncio: 1.6.0 for the `scrapli` and `scrapli_cfg` connections, 2.0.0 for the `scrapli` and `scrapli_netconf` connections. See "nornir_scrapli and asyncio" below.
- **The same structured data from devices of different vendors:** nornir_napalm. NAPALM getters return the same dict structure for every driver, on the platforms that the NAPALM drivers support.
- **Configuration replace or merge with diff and rollback:** nornir_napalm, or nornir_scrapli with the `scrapli_cfg` connection. Check the NAPALM configuration support matrix for the platform, because commit confirm, atomic changes and rollback differ between drivers.
- **A platform outside the NAPALM and scrapli core drivers, over SSH:** nornir_netmiko. Netmiko lists a large number of platforms, in three groups: regularly tested, limited testing and experimental. scrapli supports more platforms through scrapli_community.
- **NETCONF:** nornir_scrapli with the `scrapli_netconf` connection. The NETCONF tasks are sync only in 1.6.0, and sync and async in 2.0.0.

## nornir_netmiko

- Package: `nornir_netmiko`. Tasks: `netmiko_send_command`, `netmiko_send_config`, `netmiko_multiline`, `netmiko_commit`, `netmiko_save_config`, `netmiko_file_transfer`.
- The connection maps NAPALM platform names to Netmiko device types: `ios` → `cisco_ios`, `nxos` and `nxos_ssh` → `cisco_nxos`, `eos` → `arista_eos`, `junos` → `juniper_junos`, `iosxr` → `cisco_xr`. Any other `platform` value is passed to Netmiko as the device type.
- `extras` under `connection_options.netmiko` are passed to Netmiko's `ConnectHandler`, for example `secret` or `session_log`.
- `netmiko_send_command` passes extra arguments to Netmiko's `send_command`, so `use_textfsm=True`, `use_ttp=True` or `use_genie=True` return parsed output.

A host in the inventory file, for example `hosts.yaml` with `SimpleInventory`:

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

- Package: `nornir_napalm`. Tasks: `napalm_get`, `napalm_cli`, `napalm_configure`, `napalm_confirm_commit`, `napalm_rollback`, `napalm_ping`, `napalm_validate`. This section was written for version 0.6.0, which ships a `py.typed` marker.
- `platform` is the NAPALM driver name. NAPALM core drivers:

  | Driver | Platform | Structured data |
  | --- | --- | --- |
  | `eos` | Arista EOS | yes |
  | `junos` | Juniper Junos | yes |
  | `iosxr_netconf` | Cisco IOS-XR | yes |
  | `iosxr` | Cisco IOS-XR (XML agent) | no |
  | `nxos` | Cisco NX-OS (NX-API) | yes |
  | `nxos_ssh` | Cisco NX-OS over SSH | no |
  | `ios` | Cisco IOS | no |

- `extras` under `connection_options.napalm` are passed to the NAPALM driver constructor. Driver-specific options go under `optional_args`, for example `{"optional_args": {"global_delay_factor": 2}}`.
- `napalm_get` takes a list of getters, such as `getters=["facts", "interfaces"]`, and returns one dict entry per getter.

## nornir_scrapli

- Package: `nornir-scrapli`. Pin the release line. The major version of nornir_scrapli matches the major version of scrapli: `nornir-scrapli>=1,<2` for scrapli v1, `>=2,<3` for scrapli v2. Without a constraint, the latest release is a calendar version, which is a 1.x release. scrapli v2 changes the inventory `extras` and the task arguments, and the `cfg_*` tasks are not available in 2.x.
- Tasks in `nornir_scrapli.tasks`: CLI tasks (`send_command`, `send_commands`, `send_config`, `send_configs`, `send_interactive`, `get_prompt`, and the `_from_file` variants), `cfg_*` tasks for `scrapli_cfg`, and `netconf_*` tasks for `scrapli_netconf`.
- The `scrapli` connection maps NAPALM platform names to scrapli platforms: `ios` → `cisco_iosxe`, `nxos` → `cisco_nxos`, `iosxr` → `cisco_iosxr`, `eos` → `arista_eos`, `junos` → `juniper_junos`. Any other value must be a scrapli or scrapli_community platform. `platform` is required.
- The result holds the scrapli `Response` in `scrapli_response`, for example `result["host"].scrapli_response.textfsm_parse_output()`.
- Select the transport under `connection_options.scrapli.extras.transport`. The default for sync connections is `system`.

### nornir_scrapli and asyncio

The table below describes asyncio support in the nornir_scrapli 1.6.0 pre-release and the 2.0.0 proposal. Both use the asyncio runner introduced in Nornir 3.7. `nornir_scrapli.async_tasks` has the async tasks, with the same names, arguments and results as the tasks in `nornir_scrapli.tasks`.

| | 1.6.0 (scrapli v1) | 2.0.0 (scrapli v2) |
| --- | --- | --- |
| Async tasks | CLI tasks and `cfg_*` tasks | CLI tasks and `netconf_*` tasks |
| Connections that declare `sync` and `asyncio` | `scrapli`, `scrapli_cfg` | `scrapli`, `scrapli_netconf` |
| Sync only | `scrapli_netconf` and the `netconf_*` tasks | none |
| Package to depend on | `nornir-scrapli[asyncio]`; the extra adds `asyncssh` | `nornir-scrapli` |
| Transport of an async connection | `asyncssh` when `transport` is not set; `system` and `paramiko` cannot open an async connection | the same as in sync mode (`bin`, `ssh2`, `telnet`) |
| Plugin classes | `ScrapliCore`, `ScrapliConfig` | `ScrapliCore`, `ScrapliNetconf` |

- The connection names and the inventory are the same in sync and async mode.
- The plugin classes in the table are registered in `nornir.plugins.capability_connections`. `InitNornir` and `AInitNornir` find them. If you build a `Nornir` object without them, register the classes with `CapabilityConnectionPluginRegister`.
- When a run is cancelled or a host passes its time limit, Nornir does not close the connections of that host. The scrapli driver can hold unread output or stay in configuration mode. Close the connections of the hosts in `nr.data.failed_hosts` before running another task on them:

```python
for host in nr.inventory.hosts.values():
    if host.name in nr.data.failed_hosts:
        await host.aclose_connections()
```

- On `ThreadedRunner` and `SerialRunner`, a sync scrapli task sends all its commands in one call, so a cancellation or a time limit cannot interrupt it.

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
- nornir_scrapli asyncio guides for [1.6.0a1](https://github.com/scrapli/nornir_scrapli/blob/1.6.0a1/docs/user_guide/asyncio.md) and [the 2.0.0 proposal](https://github.com/scrapli/nornir_scrapli/blob/eddec228edbe00e40869121e531ced77e0e05ab0/docs/user_guide/asyncio.md), and nornir_scrapli pull requests [#179](https://github.com/scrapli/nornir_scrapli/pull/179), [#196](https://github.com/scrapli/nornir_scrapli/pull/196) and [#197](https://github.com/scrapli/nornir_scrapli/pull/197)
- [Writing capability-aware connection plugins](https://nornir.readthedocs.io/en/stable/howto/writing_capability_connection_plugins.html)
- [How to handle connections to devices](https://nornir.readthedocs.io/en/stable/howto/handling_connections.html)
