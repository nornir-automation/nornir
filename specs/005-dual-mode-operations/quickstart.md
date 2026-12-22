# Validate dual-mode Operations

From the repository root, run `uv sync --locked` with a supported interpreter.
Use a clean project environment. The examples use in-memory hosts and test tasks.
No credentials, network devices or installed connection plugins are required.

## Run both modes

Start `uv run python` and paste the block below, including blank lines. Use a fresh
process for each attempt. Before implementation, the second registration raises
OperationAlreadyRegisteredError. After implementation the block completes successfully.

```python
import asyncio
from nornir.core.operations import OperationRegistry
from nornir.plugins.runners import AsyncioRunner, SerialRunner
from tests.core.operations_helpers import GetConfig, eos_get_config, aeos_get_config, make_nornir

key = ("get_config", "eos", "scrapli")
GetConfig.register(platform="eos", connection="scrapli", task=eos_get_config)
GetConfig.register(platform="eos", connection="scrapli", task=aeos_get_config)
assert OperationRegistry.get(*key, kind="sync").task is eos_get_config
assert OperationRegistry.get(*key, kind="async").task is aeos_get_config

sync_nr = make_nornir(SerialRunner(), {"r1": "eos"}, "scrapli")
assert not sync_nr.run_operation(GetConfig).result().failed

async def check_async() -> None:
    nr = make_nornir(AsyncioRunner(), {"r1": "eos"}, "scrapli")
    assert not (await nr.arun_operation(GetConfig).result()).failed

asyncio.run(check_async())
OperationRegistry.deregister(operation="get_config", platform="eos", connection="scrapli", kind="async")
assert OperationRegistry.get(*key).task is eos_get_config
```

Repeat with the registration lines reversed. Both runs must succeed again. Before
removal, an unqualified lookup should raise the [ambiguity error](contracts/registry.md).

## Verify discovery and execution

Exit the interpreter and run the focused suites after adding the feature tests.

```sh
uv run pytest -q tests/core/test_operations_registry.py
uv run pytest -q tests/core/test_operations.py tests/core/test_async_operations.py tests/core/test_operations_tasks.py
uv run pytest -q tests/core/test_operations_typing.py
make tests
```

- **Registry** — Use temporary distributions for the [paired declarations](contracts/entry-points.md),
  split providers and legacy names. Check both sources in a healthy listing. Break one
  explicit declaration and verify the other still runs while full validation fails.
  Repeat with a broken legacy import and a sync replacement. Only qualified sync
  lookup and execution succeed. Check the [transition table](data-model.md) for
  removals and replacements performed during imports.
- **Execution** — Cover every cell in the [dispatch table](spec.md#functional-requirements)
  with task invocation counts, a mixed inventory, nested calls and streamed results.
  Verify that no mismatched task runs and one host's failure leaves others successful.
- **Typing and documentation** — Confirm enum return types and existing task model
  checks. Re-execute changed notebooks before running the final gate. Expect Ruff,
  mypy, nbval, pytest and Sphinx to pass. Review generated API diffs before commit.
