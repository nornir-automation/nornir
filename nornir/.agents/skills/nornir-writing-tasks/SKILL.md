---
name: nornir-writing-tasks
description: Use when writing or reviewing Nornir 3.7+ task functions, including return annotations for typed results, Result and AggregatedResult handling, sub-tasks and failed hosts. Triggers on code that imports nornir, defines functions that take a Task argument, calls nr.run() or task.run(), or reads multi.result.
---

# Writing Nornir tasks

Targets Nornir 3.7.0b1. The new APIs can still change before 3.7.0.

## Give every task a return annotation

In 3.7, the return annotation of a task sets the type of its result. Annotate with `-> Result[T]`, or with a plain type such as `-> str`. Nornir wraps a plain value in a `Result`.

```python
from dataclasses import dataclass

from nornir.core.task import Result, Task


@dataclass
class Facts:
    hostname: str
    platform: str


def get_facts(task: Task) -> Result[Facts]:
    facts = Facts(hostname=task.host.hostname or "", platform=task.host.platform or "")
    return Result(host=task.host, result=facts)
```

`nr.run(task=get_facts)` then returns `AggregatedResult[Facts]`, and `multi.result` has the type `Facts`. The type checker reports a wrong field name, and the editor completes field names. `task.run()`, `stream()`, `submit()` and the async methods follow the same rule.

These cases keep the type `Any`:

- A task annotated with a bare `Result`.
- A task without a return annotation, with mypy and ty. Pyright and Pylance infer the type from the body of the task.
- A generator task (annotated with `Generator`, `Iterator` or their async versions).
- The elements of a `MultiResult` after the first one, such as `result["host1"][1]`, because they hold the results of sub-tasks.

Prefer a dataclass or a Pydantic model over a dict for structured results, so that the type checker can check field names.

## Check `failed` before reading `result`

The type of `multi.result` is correct only for a host that succeeded. For a failed host, `multi.result` holds the error text. Always check `multi.failed` first:

```python
results = nr.run(task=get_facts)
for name, multi in results.items():
    if not multi.failed:
        print(name, multi.result.platform)
```

To read the error text of a failed host, use `multi[0].result`, which is not typed.

A task annotated `-> Result[Facts] | None` gives a result typed `Facts | None`. Check for `None` before reading fields.

## Variables that hold runs of different tasks

A variable keeps the type of the first run assigned to it. To store runs of tasks with different return types in one variable, list or dict, annotate it with a bare `AggregatedResult`:

```python
result: AggregatedResult = nr.run(task=backup)
```

Do the same when the task comes from a variable or a conditional expression.

## Sub-tasks

A synchronous task runs sub-tasks with `task.run(...)`. Sub-tasks run in order for a host, while other hosts continue in parallel. An `async def` task awaits async sub-tasks with `await task.arun(...)`. See the `nornir-sync-and-async` skill.

## Report changes

A task that changes a device returns a `Result` with `changed` and `diff` set, so that `print_result` and other tools can read them.

## Not covered yet

TODO: error handling inside tasks (raise or return a failed `Result`), `severity_level`, and processors. The 3.7 release sources do not change these topics.

## Sources

- [Processing results tutorial, "Typing the results"](https://nornir.readthedocs.io/en/develop/tutorial/task_results.html#Typing-the-results)
- [Testing the 3.7 pre-releases](https://nornir.readthedocs.io/en/develop/upgrading/testing_3_7_prereleases.html)
- [Nornir 3.7.0b1 release notes](https://github.com/nornir-automation/nornir/releases/tag/v3.7.0b1)
- [Typed results pull request #1129](https://github.com/nornir-automation/nornir/pull/1129)
