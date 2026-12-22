---
description: "Implementation tasks for dual-mode Operation registration"
---

# Tasks: Dual-mode Operation registration

Use the [plan](plan.md), [stories and requirements](spec.md), [research](research.md),
[data model](data-model.md), [registry contract](contracts/registry.md),
[package contract](contracts/entry-points.md) and [quickstart](quickstart.md).

## Format: `[ID] [P?] [Story] Description`

Each checkbox identifies one task. [P] marks independent work within the batches below.
Story labels map to the three acceptance sections in the specification.

## Path Conventions

Paths start at the repository root. Run commands there. Use the existing pure Python
package, test fixtures and documentation. No new runtime dependencies are needed.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Run `uv sync --locked` against `pyproject.toml` and `uv.lock`, then run the focused suites listed in `specs/005-dual-mode-operations/quickstart.md` and record any baseline failures.
- [X] T002 Reproduce the second registration conflict from `specs/005-dual-mode-operations/quickstart.md` in a fresh process. Confirm that reversing the order also raises OperationAlreadyRegisteredError.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T003 [P] Add typed sync and async task pairs with distinguishable outputs and invocation tracking in `tests/core/operations_helpers.py`. Keep existing fixtures unchanged and use fresh hosts for each mode.
- [X] T004 [P] Define OperationAmbiguousRegistrationError under OperationError in `nornir/core/exceptions.py`. Identify the Operation, platform, connection and both valid kind filters. Preserve the existing exception copy and context conventions.
- [X] T005 Add contract tests in `tests/core/test_operations_registry.py` for enum identity, equality and formatting, exact string normalization, invalid lookup filters before discovery, and detection of partials, callable objects, coroutines and async generators. Confirm the missing enum fails first.
- [X] T006 Define string-backed OperationKind with SYNC and ASYNC, value-based formatting and typed normalization in `nornir/core/operations.py`. Use _is_async_task for Registration.kind. “Values are `sync` and `async`. Absence of a filter never creates a third kind.” “Origin stays `call` or `entry_point`. It is independent of execution kind.” Test enum behavior now and exercise filtered lookup in T012.

**Checkpoint** — The typed fixtures, kind and error are available for all stories.

## Phase 3: User Story 1 - Run the same Operation in either mode (Priority: P1) 🎯 MVP

**Goal** — Select a local task by execution mode with unchanged inventory and inputs.
Covers FR-001–004 and FR-011–012, SC-002, SC-005 and SC-008.

**Independent test** — Register both local tasks in either order. For each combination
of two requested modes and four available task sets, check the exact output or error
and invocation count. Repeat for nested calls without installing a package.

### Tests for User Story 1

- [X] T007 [P] [US1] Exercise both registration interfaces and orders, idempotent bound methods, same-kind collisions, source retention, missing and ambiguous lookups, and registration without a connection plugin in `tests/core/test_operations_registry.py`. Revise test_replace_overrides_a_task_whose_package_failed_to_load to require qualified sync success and failures for async and unqualified lookup.
- [X] T008 [P] [US1] Cover all four sync availability cases, direct and submitted runs, stream results, connection-specific platform overrides, host context and deduplicated missing-key suggestions in `tests/core/test_operations.py`.
- [X] T009 [P] [US1] Cover all four async availability cases, submissions, streams and mixed EOS/Junos success and mismatch in `tests/core/test_async_operations.py`. Assert zero incompatible calls and unchanged typed outputs.
- [X] T010 [P] [US1] Verify both nested execution modes in `tests/core/test_operations_tasks.py` with a dual registration, inherited connection, explicit override and matching child task attribution.

### Implementation for User Story 1

- [X] T011 [US1] Migrate registrations, failures and suppression together in `nornir/core/operations.py`. Use Operation name, platform, connection and kind in that order. “First four fields form the key. Names are non-empty strings. At most one registration per key.” Preserve equal-task identity and conflict sources. Adapt legacy imports to infer kind, scope unknown import failures to unprotected kinds, preserve unfiltered removal of both and reset all state.
- [X] T012 [US1] Implement keyword-only optional kind on get in `nornir/core/operations.py`. Normalize before side effects. Take one locked snapshot after shared checks, copy errors outside the lock and apply the data model's read precedence. Qualified absence raises OperationNotRegisteredError. Unqualified lookup reports sync then async failures before ambiguity, sole registration or absence.
- [X] T013 [US1] Update _OperationTask._select in `nornir/core/operations.py` to use that snapshot after host platform resolution. Prioritize requested errors then matching task. Use only a healthy opposite task for SyncTaskOnAsyncRunError or AsyncTaskOnSyncRunError, otherwise report absence. Preserve context, model validation and unique platform.connection suggestions. Never bridge modes.
- [X] T014 [US1] Run `uv run pytest -q tests/core/test_operations.py tests/core/test_async_operations.py tests/core/test_operations_tasks.py tests/core/test_operations_registry.py` and verify all eight cells in `specs/005-dual-mode-operations/spec.md`. Run the quickstart through both executions, reserving filtered removal for US3.

**Checkpoint** — Local workflows succeed independently in either order.

## Phase 4: User Story 2 - Distribute or supplement an Operation (Priority: P2)

**Goal** — Discover paired or independent providers while isolating failures. Covers
FR-006–010, SC-001, SC-003, SC-006 and SC-007.

**Independent test** — Use temporary distributions to compare one paired package,
two providers and a legacy provider plus a local task. Break one explicit declaration.
The healthy kind must still run while global validation fails.

### Tests for User Story 2

- [X] T015 [P] [US2] Extend temporary distribution scenarios in `tests/core/test_operations_registry.py` for paired, split, legacy sync-only and async-only declarations, local supplementation, sorted sources, duplicates, explicit mismatches, missing imports and invalid names. Update exact malformed-name expectations to show both accepted formats.
- [X] T016 [P] [US2] Exercise sync dispatch with a valid sync provider and conflicting, mislabeled or unimportable async providers in `tests/core/test_operations.py`. Use isolated metadata fixtures and verify the healthy host completes.
- [X] T017 [P] [US2] Exercise the reciprocal isolation cases with an async runner in `tests/core/test_async_operations.py`. Check the requested failure on an affected host and successful async output on an unaffected host.

### Implementation for User Story 2

- [X] T018 [US2] Parse three or four nonempty dot-separated components in `nornir/core/operations.py`. Accept only exact sync and async suffixes. Include the distribution, declaration and grammar in OperationEntryPointError. “Contract and malformed declaration failures apply to both kinds.”
- [X] T019 [US2] Implement protected import and publication in `nornir/core/operations.py`. Skip protected explicit kinds and fully protected legacy triples. Import outside the state lock with existing loader and reentry guards. Recheck protection under lock before publishing successes or failures. Reject mismatches only for the declared kind, scope known conflicts to the inferred kind and preserve original import causes.
- [X] T020 [US2] Update operations and load in `nornir/core/operations.py` to expose both sources sorted by platform, connection and kind value, and surface the first recorded failure across scopes. Preserve pending registrations without contracts. “Shared by both modes. A registration can precede its contract.”
- [X] T021 [US2] Run `uv run pytest -q tests/core/test_operations_registry.py tests/core/test_operations.py tests/core/test_async_operations.py` against the cases in `specs/005-dual-mode-operations/contracts/entry-points.md`, including existing reentrant import and deadlock checks.

**Checkpoint** — Installing a second provider adds coverage without displacing the first.

## Phase 5: User Story 3 - Inspect and override a single kind (Priority: P3)

**Goal** — Manage either task independently before, during and after discovery.
Covers FR-002–006 and FR-009–010, SC-004 and SC-006.

**Independent test** — Add, replace and remove each kind. Compare the other task's
identity and source after all six changes. Repeat removal without a filter and verify
both kinds stay absent after discovery.

### Tests for User Story 3

- [X] T022 [P] [US3] Test filtered and unfiltered removal, invalid filters without mutation, equal-task overrides, clearing failures, repeated removal and local re-registration in `tests/core/test_operations_registry.py`. Use events to pause successful and failing imports while replacing or removing a kind. Check legacy protection for zero, one and two kinds.
- [X] T023 [P] [US3] Add positive type checks for both input forms, None, Registration.kind and unchanged model inference in `tests/core/operations_typing_fixture.py`. Add negative cases for non-string filters in `tests/core/test_operations_typing.py`. Check invalid strings at runtime.

### Implementation for User Story 3

- [X] T024 [US3] Apply replace=True even on the equal-task path in `nornir/core/operations.py`. Clear failures and protect just that key atomically. Preserve ordinary conflicts and suppression after removal. “A conflict can coexist with the original task. A suppressed key can have a local replacement or be empty.”
- [X] T025 [US3] Extend deregister with keyword-only optional kind in `nornir/core/operations.py`. Validate before mutation and atomically remove tasks, clear failures and suppress future package declarations for the selected kind or both when omitted. Never trigger discovery on removal.
- [X] T026 [US3] Run `uv run pytest -q tests/core/test_operations_registry.py tests/core/test_operations_typing.py` and `make mypy`. Repeat the full `specs/005-dual-mode-operations/quickstart.md` in both orders, checking ambiguity before removal and the sole surviving task afterward.

**Checkpoint** — Overrides survive late package publication and leave the other kind intact.

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T027 [P] Add paired registration, inspection, and removal examples to `docs/howto/operations.ipynb`. Execute the notebook and retain real outputs. Check that later examples start with their intended registrations.
- [X] T028 [P] Document both declaration formats, enum typing, ambiguity, legacy imports after partial overrides and unchanged connection lifetimes in `docs/upgrading/testing_3_7_prereleases.rst`.
- [X] T029 [P] Add an Unreleased entry in `CHANGELOG.rst` with the actual tracking issue or PR number. Verify the tracking issue before merge and carry the Principle VI rationale from `specs/005-dual-mode-operations/plan.md` into the PR.
- [X] T030 Run `make tests` from `Makefile` and resolve failures in Ruff, mypy, nbval, pytest and docs. Review generated changes under `docs/api/nornir/` without hand-editing. Confirm the full supported CI matrix and maintainer review before merge.

All five local gates passed on Linux with Python 3.14. The Operations suites also
passed on Linux with Python 3.10 through 3.13 and 3.15. Generated API files had no
diff, and all Sphinx warnings matched the baseline. The CI workflow covers Python
3.10 through 3.15 on Linux, macOS and Windows. CI results and maintainer approval
remain pre-merge checks.

## Dependencies & Execution Order

### Phase Dependencies

```text
T001 → T002 → (T003 + T004) → T005 → T006
  → US1 (T007–T014) → US2 (T015–T021) → US3 (T022–T026)
  → (T027 + T028 + T029) → T030
```

### User Story Dependencies

US1 supplies shared selection and legacy state. US2 extends discovery over that state.
US3 validates management against both formats, so its integrated checkpoint follows
US2. Local management tests can be designed from the registry contract alone.

### Within Each User Story

Run new cases before implementation and verify the expected failure. Serialize edits
to the same file. Run each checkpoint before continuing. Update docstrings alongside
public changes and keep all new functions fully annotated.

### Parallel Opportunities

Each group below can run after the previous checkpoint. Join each group before
editing the shared implementation. T027–T029 can proceed independently once US3 passes.

## Parallel Example: User Story 1

Run T007, T008, T009 and T010 together against the shared fixtures, then T011–T014 in order.

## Parallel Example: User Story 2

Run T015, T016 and T017 together. Keep host tests independent of newly added registry
test helpers. Follow with T018–T021 in order.

## Parallel Example: User Story 3

Run T022 and T023 together, then T024–T026 in order.

## Implementation Strategy

### MVP First (User Story 1 Only)

Complete T001–T014 and demonstrate local dual-mode dispatch without installed providers.

### Incremental Delivery

Add distribution support, then finish selective management. Each checkpoint demonstrates
the next user outcome. Complete documentation and the release gate for the full feature.

### Parallel Team Strategy

Split test work by file within each batch. Assign one owner at a time to the registry.

## Notes

Keep runner and connection protocols unchanged. Use the repository's existing lint
and typing rules. Record any platform-specific verification gaps in the PR.
