# Implementation Plan: Dual-mode Operation registration

**Branch** `dgarros/brain-op-async` | **Date** 2026-12-22 | [Specification](spec.md)

**Input** [Feature 005](spec.md) extends [Typed Operations](../004-typed-operations/spec.md).
Spec Kit resolves this checkout through the local feature directory setting.

## Summary

Keep one task per Operation, platform, connection and execution kind. Infer kind from
each callable. Select the matching task for each host at the existing dispatch point.
Keep the public lookup strict about ambiguity and preserve host-level mismatch errors
when execution has only the opposite task. Extend package discovery to support two
declarations in one distribution and isolate failures by kind.

## Technical Context

| Area | Decision |
| --- | --- |
| Language and target | Pure Python library, Python 3.10 through 3.15 on Linux, macOS and Windows |
| Dependencies | Standard library enum, import metadata and existing synchronization. No new dependencies or lock changes |
| Storage | Process-local registry with lazy package discovery. No persistence or inventory migration |
| Testing | pytest with temporary distributions and in-memory inventories, strict mypy, Ruff, nbval, Sphinx |
| Performance | Load package metadata once per process. Probe at most two registration keys per resolved host. Enumerate the catalog only for reports and missing-key diagnostics |
| Scope | Two kinds per triple across direct, nested, submitted and streamed Operations. No transport changes, fallback executors or new plugins |

## Constitution Check

### Before Phase 0

| Principle | Assessment |
| --- | --- |
| I. Python first | Pass. Dispatch plain callables with the existing task machinery. |
| II. Thin core | Pass. Registry and selection only. No device logic or dependency. |
| III. Typing | Pass by design. Annotate keys, normalization, selection and tests. Preserve typed Operation registration. |
| IV. Support matrix | Pass by design. Use portable temporary packages and existing runner fixtures on the full CI matrix. |
| V. Documentation | Pass by design. Re-execute the Operations notebook, update prerelease guidance and add a numbered changelog entry. |
| VI. Stable API | Pass. Operations first shipped in the 3.7 prerelease, and the changes affect those APIs. |

The tracking issue is required before merge. Record the prerelease API rationale in the PR.
Before merge, verify maintainer review, the CI matrix and all five gates of `make tests`.

## Project Structure

### Documentation (this feature)

- [Research](research.md) records the registry, concurrency and compatibility decisions.
- [Data model](data-model.md) defines state changes and selection precedence.
- [Public contract](contracts/registry.md) and [package contract](contracts/entry-points.md)
  describe the two interfaces.
- [Quickstart](quickstart.md) covers local validation. Task decomposition follows separately.

### Source Code (repository root)

| Path | Planned responsibility |
| --- | --- |
| `nornir/core/operations.py` | Kind, registration identity, discovery, queries, overrides and host selection |
| `nornir/core/exceptions.py` | Ambiguous lookup error in the Operation error family |
| `tests/core/test_operations_registry.py` | State transitions, distributions, malformed declarations, races and error isolation |
| `tests/core/test_operations.py`, `tests/core/test_async_operations.py` | Both execution modes, streams, submissions, mixed hosts and diagnostics |
| `tests/core/test_operations_tasks.py` | Nested selection and inherited connection |
| `tests/core/operations_helpers.py`, `tests/core/operations_typing_fixture.py`, `tests/core/test_operations_typing.py` | Distinguishable outputs and positive and negative typing checks |
| `docs/howto/operations.ipynb`, `docs/upgrading/testing_3_7_prereleases.rst`, `CHANGELOG.rst` | Working examples, migration notes and release history |

### Delivery sequence

1. **P1** — Reproduce duplicate registration with two distinct tasks. Introduce canonical
   kinds and shared key handling across all registry state, including legacy imports.
   Wire selection into the common host path. Verify all eight outcomes, both orders,
   mixed inventories, nested inheritance and result validation (FR-001–004, FR-011–012).
2. **P2** — Add explicit package declarations and verify discovery across one or two
   packages and local overrides. Exercise malformed names, cause preservation and
   failure isolation (FR-006–010).
3. **P3** — Complete inspection, per-kind removal and override coverage before, during
   and after discovery. Exercise both public input forms, ambiguity and full validation
   (FR-002–006, FR-009–010). Publish examples and run the complete gate.

## Complexity Tracking

| API change | Compatibility rationale | Alternative considered |
| --- | --- | --- |
| Extend `get` and `deregister` with an optional keyword and refine `Registration.kind`. | Operations first shipped in the 3.7 beta. Principle VI assesses compatibility against stable releases and permits changes to prerelease-only APIs. The [prerelease guide](../../docs/upgrading/testing_3_7_prereleases.rst) documents the typing change and legacy import behavior. | Separate methods would duplicate lookup and removal and leave unqualified lookup ambiguous. Waiting for a major release would stabilize the single-task limitation. |

## Constitution Check after Phase 1

| Principle | Design review |
| --- | --- |
| I | Pass. The selection policy returns an existing task directly. Tracebacks and debugging stay in user code. |
| II | Pass. Both contracts use existing extension points. No transport, plugin or dependency added. |
| III | Pass by design. String inputs normalize to a typed enum. The typing fixture covers the public return type. |
| IV | Pass by design. The quickstart and test plan cover both orders, all eight dispatch cases, host isolation and import races without live devices. Matrix execution remains an implementation gate. |
| V | Pass by design. The validation guide identifies the executable examples, release notes and full build. |
| VI | Pass. The public contract identifies the new optional arguments, enum and ambiguity error for the prerelease Operations API. |

Planning can proceed to task decomposition. Implementation and release gates remain open.
