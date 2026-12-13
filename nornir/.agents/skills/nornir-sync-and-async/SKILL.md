---
name: nornir-sync-and-async
description: Use when choosing how Nornir 3.7+ runs tasks, selecting ThreadedRunner, SerialRunner or AsyncioRunner, writing async def tasks, loading the inventory with AInitNornir, or following, cancelling or time-limiting a run. Triggers on nr.arun(), AInitNornir, nr.stream(), nr.submit(), per_host_timeout, task.checkpoint(), or errors such as AsyncTaskOnSyncRunError, SyncTaskOnAsyncRunError, RunnerNotSyncError, RunnerNotAsyncError or InventoryPluginNotSyncError.
---

# Synchronous and asynchronous execution in Nornir

Targets Nornir 3.7.0b1. The new APIs can still change before 3.7.0.

## Choose a runner

| Runner | Tasks | Entry points | Use it when |
| --- | --- | --- | --- |
| `ThreadedRunner` (default) | `def` | `run`, `stream`, `submit` | most scripts; at most `num_workers` hosts run at the same time (default 20) |
| `SerialRunner` | `def` | `run`, `stream` | debugging with breakpoints, or a resource that must not be used in parallel |
| `AsyncioRunner` (opt-in) | `async def` | `arun`, `astream`, `asubmit` | the application already runs an event loop, or the connection plugin supports asyncio |

Async is optional. Existing synchronous scripts keep working, and `ThreadedRunner` is still the default. Progress, cancellation and time limits also work with synchronous tasks, so they are not a reason to move to async (see "Follow, cancel and time-limit a run" below).

`AsyncioRunner` does not create a thread for each host. It is useful only when the tasks await an async client. The connection plugin must declare `asyncio` support; see the `nornir-choosing-connection-plugins` skill.

`SerialRunner` runs every task on the caller's thread, so a debugger breakpoint in a task works.

## Select the asyncio runner and load the inventory

In the configuration file, select the runner by its entry-point name `asyncio`. In Python, use `with_runner`, which returns a copy of the `Nornir` object:

```python
import asyncio

from nornir import AInitNornir
from nornir.core.task import Result, Task
from nornir.plugins.runners import AsyncioRunner


async def hello(task: Task) -> Result[str]:
    await asyncio.sleep(0.1)  # replace with an awaited call to the device or an API
    return Result(host=task.host, result=f"hello from {task.host.name}")


async def main() -> None:
    nr = await AInitNornir(config_file="config.yaml")
    nr = nr.with_runner(AsyncioRunner(num_workers=10))
    async with nr:
        results = await nr.arun(task=hello)
    for name, multi in results.items():
        if not multi.failed:
            print(name, multi.result)


asyncio.run(main())
```

- Use `async with nr` so that connections are closed when the block ends, for hosts that succeeded and hosts that failed.
- Inside an event loop, load the inventory with `await AInitNornir(...)`. It takes the same arguments as `InitNornir`, returns the same `Nornir` object, and does not block the loop.

### AInitNornir and inventory plugins

- Existing inventory plugins, including `SimpleInventory`, work with `AInitNornir`: a sync plugin is built and loaded in a worker thread.
- A plugin that must run in the main thread, for example to install a signal handler, fails with `AInitNornir`. Use `InitNornir` for it.
- A sync transform function runs in a worker thread. An `async def` transform function is awaited once per host, in inventory order, one host at a time. Register it in `AsyncTransformFunctionRegister`.
- `InitNornir` raises `InventoryPluginNotSyncError` for a plugin that supports only asyncio, and `TransformFunctionNotSyncError` for an `async def` transform function. Use `await AInitNornir(...)` in both cases.
- If the application cancels `AInitNornir`, an async plugin stops at once. A sync plugin keeps running in its thread until `load` returns, and its result is discarded.

The pre-release `nornir-infrahub==1.3.0a1` adds the `InfrahubAsyncInventory` plugin, which loads the inventory with `AInitNornir`.

## Sub-tasks in async tasks

- Await async sub-tasks with `await task.arun(child)`.
- For a `functools.partial` or a callable object, pass `name=` to `task.arun`, because the object can have no `__name__`.
- `task.run(sync_child)` still works inside an async task, but the sync sub-task runs on the event loop thread and blocks every other host until it returns. Use it only for short work.

## Do not block the event loop

- Do not call blocking libraries or `time.sleep` inside an `async def` task. Await an async client instead.
- Processor hooks are synchronous and run on the event loop. A slow hook stops all running tasks until it returns. Async processor hooks are not supported yet ([issue #1090](https://github.com/nornir-automation/nornir/issues/1090)).

## Errors when sync and async are mixed

| Error | Cause | Fix |
| --- | --- | --- |
| `AsyncTaskOnSyncRunError` | `nr.run()` or `task.run()` with an `async def` task | use `await nr.arun()` or `await task.arun()` |
| `SyncTaskOnAsyncRunError` | `await nr.arun()` with a `def` task | use `nr.run()`, or make the task `async def` |
| `RunnerNotSyncError` | `nr.run()` while `AsyncioRunner` is selected | select `ThreadedRunner` or `SerialRunner` |
| `RunnerNotAsyncError` | `await nr.arun()` while a sync runner is selected | select `AsyncioRunner` |

Before 3.7, `nr.run()` with an `async def` task did not run the task and reported the host as successful. In 3.7 it raises `AsyncTaskOnSyncRunError`.

An exception raised by a task fails only that host. Cancelling `await nr.arun()` from the caller cancels the hosts that are still running, waits for their cleanup, then raises the cancellation without recording any result.

## Follow, cancel and time-limit a run

These features work with synchronous tasks on `ThreadedRunner`. You do not need `async def` tasks.

| Runner | Follow a run | Run in the background | Where a cancellation or a time limit stops a task |
| --- | --- | --- | --- |
| `ThreadedRunner` | `stream` | `submit` | at the next checkpoint |
| `SerialRunner` | `stream` | not supported | at the next checkpoint |
| `AsyncioRunner` | `astream` | `asubmit` | at the call that the task is awaiting |

A checkpoint is a call to `task.checkpoint()`, a `yield` in the task, or the start of a sub-task.

- **Progress:** a task reports progress with `yield PartialResult(host=task.host, result="copying image", progress=0.5)`. Its `return` value is still the final result. `nr.stream(...)` yields each partial result and then the final `Result` of each host.
- **Run in the background:** `handle = nr.submit(...)` returns at once. `handle.results()` yields the final result of each host as it finishes, `handle.cancel()` stops the run, and `handle.result()` returns the usual `AggregatedResult`.
- **Time limits:** set `per_host_timeout` (each host) and `timeout` (the whole run), in seconds, on the runner or under `runner.options` in the configuration file. To override them for one run, pass `run_options=RunOptions(...)` to `submit`, `stream`, `asubmit` or `astream`.

```python
handle = nr.submit(task=change)
for res in handle.results():
    if res.failed:
        handle.cancel()  # hosts that have not started never start
        break
result = handle.result()
```

Rules for tasks that call blocking libraries:

- Call `task.checkpoint()` between commands. On `ThreadedRunner`, a thread blocked in one long call cannot be interrupted: the host is recorded as timed out on time, but the thread keeps its worker slot until the call returns.
- A cancelled host holds `TaskCancelledError`, and a host past its time limit holds `TaskTimeoutError`. Both subclass `BaseException`, so `except Exception` in a task does not stop them. Do not catch them with a bare `except:` or `except BaseException`.

## Sources

- [How to run native asyncio tasks](https://nornir.readthedocs.io/en/develop/howto/asyncio_runner.html)
- [How to load the inventory from an async application](https://nornir.readthedocs.io/en/develop/howto/async_inventory.html)
- [How to follow, stop and time-limit long-running tasks](https://nornir.readthedocs.io/en/develop/howto/long_running_tasks.html)
- [Execution model](https://nornir.readthedocs.io/en/develop/plugins/execution_model.html)
- [Testing the 3.7 pre-releases](https://nornir.readthedocs.io/en/develop/upgrading/testing_3_7_prereleases.html)
