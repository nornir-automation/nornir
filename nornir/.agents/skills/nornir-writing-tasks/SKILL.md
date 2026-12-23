---
name: nornir-writing-tasks
description: Use when writing or reviewing Nornir 3.7+ tasks, typed results, progress reports, subtasks, Operations or failed hosts. Triggers on nornir.core.task, ResultWithProgress, AggregatedResult, nr.run(), task.run(), run_operation() or multi.result.
---

# Writing Nornir tasks

Targets Nornir 3.7.0.

## Type the value returned by each host

Write a Python function that takes a `Task` first. Use a plain return annotation such as `-> str` for a value alone. Nornir wraps it in a `Result`. Use `-> Result[T]` when you also need to report changes, an error or other metadata.

```python
from dataclasses import dataclass

from nornir.core.task import Result, Task


@dataclass
class Facts:
    name: str
    platform: str | None


def get_facts(task: Task) -> Result[Facts]:
    facts = Facts(name=task.host.name, platform=task.host.platform)
    return Result(host=task.host, result=facts)
```

Given an initialized Nornir instance `nr`, `nr.run(task=get_facts)` returns `AggregatedResult[Facts]`. Each host has a `MultiResult[Facts]`. Type checkers infer the type of `multi.result` from the task annotation. A task returning `Result[Facts] | None` requires a check for `None` as well.

```python
results = nr.run(task=get_facts)
for name, multi in results.items():
    if multi.failed:
        print(name, multi[0].exception or multi[0].result)
        continue
    print(name, multi.result.platform)
```

- Check `multi.failed` first. A failed task can put error text in the field typed as the successful result.
- `multi[0]` holds the parent result. Later entries hold subtask results, possibly of other types. Indexed results are typed as `Result[Any]`.
- A bare `Result` means `Result[Any]` with a checker that supports type variable defaults. For unannotated tasks, mypy and ty use `Any`. Pyright and Pylance can infer the type from the function body.
- Prefer separate variables for runs with different result types. If one variable must hold both, annotate it with `AggregatedResult` from `nornir.core.task`.

## Report progress

Nornir executes a generator returned by a task, including one created by a helper. To return a generator as data, wrap it in `Result(host=task.host, result=generator)`.

Use the progress annotations from `nornir.core.task` to preserve the final result type. A synchronous generator returns its final `Result`. An async generator must yield it or the final value is `None`.

```python
from nornir.core.task import AsyncResultWithProgress, PartialResult, Result, ResultWithProgress, Task


def read_name(task: Task) -> ResultWithProgress[str]:
    yield PartialResult(host=task.host, result="Reading inventory")
    return Result(host=task.host, result=task.host.name)


async def read_name_async(task: Task) -> AsyncResultWithProgress[str]:
    yield PartialResult(host=task.host, result="Reading inventory")
    yield Result(host=task.host, result=task.host.name)
```

A matching `Generator[PartialResult, None, Result[T]]` annotation also preserves `T`. A general `Iterator` annotation loses that information. Partial results go to streams, handles and the optional processor hook `task_instance_progress`. They do not appear in `MultiResult`.

## Handle changes and failures

- For a device change, set `changed` to reflect what happened and include a useful `diff` when available. Keep credentials out of results and logs.
- Raise an exception or return `Result(host=task.host, failed=True, result=message)` to fail a host. Set `exception=exc` to preserve a caught error. Use `severity_level` to set the severity reported on a result. Setting severity alone does not mark a failure.
- Use `task.run(task=child)` for a synchronous subtask and `await task.arun(task=child)` for an async one. A failed subtask normally raises `NornirSubTaskError` in the parent. Let cancellation and timeout exceptions propagate.
- By default, Nornir records failed hosts in `nr.data.failed_hosts` and skips them on later runs. With `raise_on_error=True`, a failed run raises `NornirExecutionError` before updating that set. To retry only those hosts, pass `on_good=False, on_failed=True` to `nr.run()`. Call `nr.data.recover_host(name)` when a host is ready to rejoin normal runs.

## Run one action across platforms

Use an Operation when callers need a common input and output across platform-specific tasks. Import `Operation` from `nornir.core.operations` and define an `Operation[Input, Output]` subclass with a unique `name`. Register implementations with `MyOperation.register(platform=..., connection=..., task=...)`. Each task accepts the input as `params` and returns the output model or a `Result` containing it.

- Across the inventory, `nr.run_operation(MyOperation, params, connection=...)` returns a stream. Iterate over `.results()` for final results only. For async tasks, use `async for` with `nr.arun_operation(...).results()`.
- Inside a task, `task.run_operation(...)` and `await task.arun_operation(...)` return a `MultiResult` for the current host. The connection defaults to the enclosing Operation's connection, then to `core.operation_connection`.
- You can register a sync and an async task for the same platform and connection. The entry point selects the matching kind. A missing implementation fails only the affected host.

## Documentation

- [Typed results](https://nornir.readthedocs.io/en/stable/tutorial/task_results.html#Typing-the-results) and [failed hosts](https://nornir.readthedocs.io/en/stable/tutorial/failed_tasks.html)
- [Reporting progress](https://nornir.readthedocs.io/en/stable/howto/long_running_tasks.html#Report-progress-from-a-task) and [processors](https://nornir.readthedocs.io/en/stable/tutorial/processors.html)
- [Operations across vendors](https://nornir.readthedocs.io/en/stable/howto/operations.html) and [Operation registration](https://nornir.readthedocs.io/en/stable/plugins/index.html#operations)
- [Upgrade checks for Nornir 3.7](https://nornir.readthedocs.io/en/stable/upgrading/3_7.html#type-checking)
