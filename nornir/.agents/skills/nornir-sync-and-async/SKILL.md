---
name: nornir-sync-and-async
description: Use when choosing how Nornir 3.7+ runs tasks, selecting ThreadedRunner, SerialRunner or AsyncioRunner, writing async def tasks, loading the inventory with AInitNornir, or following, cancelling or time-limiting a run. Triggers on nr.arun(), AInitNornir, nr.stream(), nr.submit(), per_host_timeout, task.checkpoint(), or errors such as AsyncTaskOnSyncRunError, SyncTaskOnAsyncRunError, RunnerNotSyncError, RunnerNotAsyncError or InventoryPluginNotSyncError.
---

# Synchronous and asynchronous execution in Nornir

Targets Nornir 3.7.0.

## Choose a runner

| Runner | Tasks | Entry points | Use it when |
| --- | --- | --- | --- |
| `ThreadedRunner` (default) | `def` | `run`, `stream`, `submit` | you want to run synchronous tasks on up to `num_workers` hosts at once (default 20) |
| `SerialRunner` | `def` | `run`, `stream` | you need breakpoints or exclusive access to a shared resource |
| `AsyncioRunner` (opt-in) | `async def` | `arun`, `astream`, `asubmit` | your task awaits I/O on an event loop |

Keep the default threaded runner for synchronous tasks. It supports progress, cancellation and time limits. When upgrading, check any tasks that return generators. Nornir now executes them. Wrap a generator in a `Result` to return it as data.

`AsyncioRunner` does not create a thread for each host. For a task that uses `await host.aget_connection(...)`, the connection plugin must declare `asyncio` support. See the `nornir-choosing-connection-plugins` skill.

`SerialRunner` runs every task on the caller's thread, so a debugger breakpoint in a task works.

## Select the asyncio runner and load the inventory

In the configuration file, select the runner by its entry-point name `asyncio`. In Python, use `with_runner`, which returns a copy of the `Nornir` object. The example uses an existing `config.yaml` and inventory.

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

- With `AsyncioRunner`, use `async with nr` so that connections are closed when the block ends, for hosts that succeeded and hosts that failed.
- Inside an event loop, load the inventory with `await AInitNornir(...)`. It takes the same arguments as `InitNornir` and returns a `Nornir` instance. It does not select the runner for you. Reading configuration, importing plugins and constructing the runner still happen on the event loop.

### AInitNornir and inventory plugins

- Legacy inventory plugins, including `SimpleInventory`, are built and loaded in a worker thread. Nornir constructs capability-aware plugins on the event loop and awaits `aload()` when the plugin declares `asyncio`. Otherwise it runs `load()` in a worker thread.
- Use `InitNornir` if a synchronous inventory loader must run on the main thread, for example to install a signal handler.
- A sync transform function runs in a worker thread. An `async def` transform function is awaited once per host, in inventory order, one host at a time. Register it in `AsyncTransformFunctionRegister`.
- `InitNornir` raises `InventoryPluginNotSyncError` for a plugin that supports only asyncio, and `TransformFunctionNotSyncError` for an `async def` transform function. Use `await AInitNornir(...)` in both cases.
- Cancelling `AInitNornir` propagates cancellation to an awaited `aload()`. It cannot stop a synchronous `load()` already running in a worker thread. Nornir discards that result.

## Sub-tasks in async tasks

- Await async subtasks with `await task.arun(child)`.
- For a `functools.partial` or a callable object, pass `name=` to `task.arun`, because the object can have no `__name__`.
- `task.run(sync_child)` still works inside an async task, but the sync sub-task runs on the event loop thread and blocks every other host until it returns. Use it only for short work.

## Do not block the event loop

- Do not call blocking libraries or `time.sleep` inside an `async def` task. Await an async client instead.
- Processor hooks, including `task_instance_progress`, run synchronously on the event loop. A slow hook blocks all other tasks until it returns.

## Errors when sync and async are mixed

| Error | Cause | Fix |
| --- | --- | --- |
| `AsyncTaskOnSyncRunError` | `nr.run()` or `task.run()` with an `async def` task | use `await nr.arun()` or `await task.arun()` |
| `SyncTaskOnAsyncRunError` | `await nr.arun()` with a `def` task | use a synchronous runner and `nr.run()`, or write an async task |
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

Synchronous tasks check for cancellation at `task.checkpoint()`, at each `yield` and when entering and returning from a subtask.

- For progress, yield `PartialResult` objects. Annotate a synchronous task with `ResultWithProgress[T]` and return a final `Result[T]`. An async generator uses `AsyncResultWithProgress[T]` and **yields** the final `Result[T]`. See `nornir-writing-tasks`.
- For live events use `with nr.stream(task=...) as stream` or `async with nr.astream(task=...) as stream`. Iterate over `stream` for every event or `stream.results()` for final results only. Leaving the context early cancels the run.
- For background work use `handle = nr.submit(...)` or `handle = await nr.asubmit(...)`. Use `for` or `async for` on `handle.results()` to read results in completion order. Call `handle.cancel()` in either mode to request cancellation. Retrieve the aggregate with `handle.result()` or `await handle.result()`.
- Set `per_host_timeout` and `timeout` in seconds on the runner or under `runner.options`. For one stream or background run pass `run_options=RunOptions(...)` from `nornir.core.run`. On `run()` and `arun()`, keyword arguments like `timeout` go to the task.

For a synchronous task named `change` on the default runner, request cancellation after the first failure.

```python
handle = nr.submit(task=change)
for res in handle.results():
    if res.failed:
        handle.cancel()  # hosts that have not started never start
        break
result = handle.result()
```

## Blocking calls and interruptions

- Set timeouts on blocking calls and use `task.checkpoint()` between commands. On `ThreadedRunner`, a deadline can mark a host as timed out while a blocked worker continues. On `SerialRunner`, the caller waits for the call to return. A task that returns before reaching another checkpoint can keep its own result after a cancellation request.
- A cancelled host holds `TaskCancelledError`, and a host past its time limit holds `TaskTimeoutError`. Both subclass `BaseException`, so `except Exception` in a task does not stop them. Do not catch them with a bare `except:` or `except BaseException`.

## Documentation

- [How to run native asyncio tasks](https://nornir.readthedocs.io/en/stable/howto/asyncio_runner.html)
- [How to load the inventory from an async application](https://nornir.readthedocs.io/en/stable/howto/async_inventory.html)
- [How to follow, stop and time-limit long-running tasks](https://nornir.readthedocs.io/en/stable/howto/long_running_tasks.html)
- [Execution model](https://nornir.readthedocs.io/en/stable/plugins/execution_model.html)
- [Inventory plugin capabilities](https://nornir.readthedocs.io/en/stable/howto/writing_capability_inventory_plugins.html)
- [Running an Operation in both modes](https://nornir.readthedocs.io/en/stable/howto/operations.html#Run-the-same-Operation-in-both-modes)
- [Upgrading async tasks and inventory transforms](https://nornir.readthedocs.io/en/stable/upgrading/3_7.html#async-tasks-and-inventory-transforms)
