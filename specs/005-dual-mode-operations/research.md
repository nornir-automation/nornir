# Phase 0 research — Dual-mode Operations

The current Operations suite passed all 145 tests on Linux with Python 3.14 before
implementation. These findings describe the changes needed for [feature 005](spec.md).

## Kind detection and compatibility

**Decision.** Define a string-backed Enum with explicit values and value-based string
formatting on all supported interpreters. Normalize public inputs with the enum
constructor before discovery or mutation. Use the existing
[`_is_async_task`](../../nornir/core/task.py) once per registration, including package tasks.

**Rationale.** The helper handles coroutine functions, async generators, partials
and callable instances. The notebook formats registration kinds directly. A plain
mixed-in enum can display its qualified name. Test formatting, equality, invalid
strings and static typing, including consumers that previously expected a string literal.

**Alternatives considered.** StrEnum excludes Python 3.10. Inspecting only coroutines
misses progress-reporting tasks. A registration flag could contradict the callable.

## Lookup and execution

**Decision.** Read both kind states together after checking the shared contract.
Use one private snapshot for public lookup and a separate execution policy over that
snapshot in [operations.py](../../nornir/core/operations.py).

**Rationale.** All synchronous and asynchronous paths reach `_OperationTask._select`.
An explicit lookup reports absence while execution can name an incompatible task.
Keep the existing host, source and task annotations and deduplicate platform/connection
suggestions. Preserve existing single-mode error text where possible.

**Alternatives considered.** Two calls to public lookup can race with removal. An
unqualified fallback could surface an unrelated import failure. A default sync
preference would conceal ambiguity.

## Discovery and synchronization

**Decision.** Preserve lazy discovery, the loader lock and same-thread reentry guard.
Check suppression before import. Import outside the state lock. On completion, recheck
suppression and publish each result or error atomically under the state lock.

**Rationale.** A module can register a task or look up a contract while importing.
Another thread can replace or remove a task before import completes. A failure during
legacy import has unknown kind. After loading a callable, a conflict has a known kind.
Keep these stages distinct when adapting the current generic failure handler.

**Alternatives considered.** Holding the state lock through import risks deadlock.
Skipping all legacy imports on a single override hides the other implementation.
Use event-controlled imports in tests to verify both successful and failing races.

## Compatibility with existing tests

**Decision.** Retain the temporary distribution fixtures, exact single-mode diagnostics
and reentrancy tests in [the registry suite](../../tests/core/test_operations_registry.py).
Extend the malformed-name assertion to mention both formats. Revise
`test_replace_overrides_a_task_whose_package_failed_to_load` to assert qualified sync
success plus async and unqualified failures.

**Rationale.** That test assumes replacing sync suppresses a legacy package entirely.
The agreed design protects only sync. The current equal-task shortcut must also apply
override effects when replace is requested, even if it returns the same registration.

**Alternatives considered.** Clearing both failures makes a broken async provider
invisible. Converting every fixture to explicit kinds would lose legacy coverage.

The prerelease API rationale is recorded in
[the plan](plan.md#complexity-tracking).
