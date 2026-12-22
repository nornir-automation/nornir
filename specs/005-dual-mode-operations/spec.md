# Feature Specification: Dual-mode Operation registration

**Feature Branch**: `dgarros/brain-op-async`

**Created**: 2026-12-22

**Status**: Draft

**Input**: Let plugin authors provide synchronous and asynchronous tasks for the same
Operation, platform and connection. Let users choose between them by how they run the
Operation, with no change to inventory or connection settings.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Run the same Operation in either mode (Priority: P1)

An operator retrieves the configuration of EOS devices through a connection named
`scrapli`. Today, registering the second task conflicts with the first. The operator
wants to move a workflow to asynchronous execution while keeping existing synchronous
workflows working with the same inventory and Operation inputs.

**Why this priority**: Both workflows need to coexist before an operator can migrate
one at a time.

**Independent Test**: Register two local tasks that return distinguishable configurations.
Run GetConfig in each mode with compatible runners and fresh connections. Check which
task ran and verify that both results satisfy the same output contract.

**Acceptance Scenarios**:

1. **Given** both tasks for EOS and the same default connection, **When** the operator
   runs GetConfig synchronously and then asynchronously, **Then** each run invokes only
   its matching task, regardless of registration order.
2. **Given** a parent Operation that calls GetConfig for its host, **When** the parent
   runs in either mode, **Then** the nested call selects the corresponding task using
   the inherited connection.
3. **Given** EOS supports both modes and Junos supports only sync, **When** the operator
   runs asynchronously, **Then** EOS succeeds and only the Junos host reports a mismatch.

### User Story 2 - Distribute or supplement an Operation (Priority: P2)

A plugin author ships both tasks in one package. Another author adds async support to a
sync-only package without modifying it. A site can supply the extra task locally too.

**Why this priority**: Authors can add coverage incrementally while existing installations
continue to work.

**Independent Test**: Compare discovery from one package containing both tasks with
discovery from two separate packages and from one package plus a local task.

**Acceptance Scenarios**:

1. **Given** one package declares both kinds, **When** a user installs it and lists
   implementations, **Then** both appear with their respective kinds and sources.
2. **Given** an existing package declares only a sync task without naming its kind,
   **When** a second package or a local registration adds async support, **Then** both
   tasks are selectable without editing the original package.
3. **Given** a valid sync task and two conflicting async declarations, **When** the
   user runs synchronously, **Then** the sync task works. **When** the user inspects
   the async registration, **Then** the conflict identifies both sources.

### User Story 3 - Inspect and override a single kind (Priority: P3)

A site maintainer temporarily replaces a faulty task while leaving other workflows alone.

**Why this priority**: A local fix should affect only the intended workflows.

**Independent Test**: Inspect, replace and remove each kind in turn, both before and
after package discovery. Compare the other task and its source after every step.

**Acceptance Scenarios**:

1. **Given** two healthy registrations, **When** the maintainer requests a single task
   without specifying a kind, **Then** the lookup reports ambiguity and identifies the
   two choices. Selecting either kind returns that task.
2. **Given** a local sync replacement, **When** discovery finds a packaged async task,
   **Then** the local sync task and packaged async task both remain available.
3. **Given** both tasks, **When** the maintainer removes async, **Then** an unqualified
   lookup returns sync. Removing the registration without a kind then leaves neither.

### Edge Cases

- A replacement made before discovery protects that kind even if a legacy declaration
  fails to import. With neither kind protected, that failure affects both. With both
  protected, the package declaration is skipped entirely.
- A declaration labelled async that points to a sync task fails for async. It cannot
  supply or displace a sync task.
- A failure of the shared Operation contract still affects both kinds. A host with an
  open connection in the opposite mode still requires that connection to be closed first.

## Requirements *(mandatory)*

### Functional Requirements

**Registration and management**

- **FR-001**: Authors MUST be able to register one sync and one async task per Operation
  name, platform and connection, in either order. Nornir MUST infer each local task's
  kind without requiring a flag, an installed connection plugin or a capability check.
- **FR-002**: Repeating the same task MUST be idempotent. A different task of the same
  kind MUST raise `OperationAlreadyRegisteredError` identifying both sources unless
  explicitly replaced. Only a local override may replace a task, and it MUST affect
  only the inferred kind, including any previous discovery failure for that kind.
- **FR-003**: The existing lookup and removal actions MUST accept an optional kind.
  Users may supply either member of the `OperationKind` enumeration (SYNC or ASYNC)
  or the exact text `sync` or `async`. Nornir MUST return the corresponding enumeration
  member on registrations and reject invalid strings with `ValueError` before any change.
- **FR-004**: A qualified lookup MUST return only the requested kind or report its
  absence with `OperationNotRegisteredError`. Without a kind, lookup MUST return the
  sole task, report ambiguity for two tasks or report absence for none. Applicable
  discovery errors take precedence over these outcomes.
- **FR-005**: Removal MUST suppress the selected kind or both when omitted, including
  pending package declarations and recorded failures. Repeated removal MUST be harmless.
- **FR-006**: Users MUST be able to list both registrations independently with their
  platform, connection, kind and source. Full validation and listing MUST continue to
  surface discovery errors even if a different kind is usable.

**Package discovery**

- **FR-007**: Authors MUST be able to publish both tasks together or independently.
  Accept the existing declaration name `<operation>.<platform>.<connection>` and the
  extended form `<operation>.<platform>.<connection>.<kind>`. Empty components, other
  lengths and unknown kinds MUST produce a package-specific `OperationEntryPointError`.
- **FR-008**: Discovery MUST infer the kind for legacy declarations and verify explicit
  kinds against their tasks. A mismatch MUST produce `OperationEntryPointError` for the
  declared kind only. Package declarations MUST never implicitly replace one another.
- **FR-009**: Discovery MUST skip a declaration before import if its declared kind has
  been overridden or removed. For legacy declarations it MUST skip import only when
  both kinds are protected. Otherwise it MUST respect protection after inferring the kind.
- **FR-010**: Conflicts and import errors MUST affect only the relevant kind when known.
  A legacy import failure of unknown kind MUST affect every unprotected kind. A lookup
  without a kind MUST report any applicable failure before ambiguity. Explicit lookup
  and execution MUST ignore failures specific to the other kind.

**Execution**

- **FR-011**: All Operation execution paths, including nested calls, submissions and
  streamed runs, MUST select by execution mode after resolving the host's platform
  and connection. Existing input, output and connection selection rules MUST remain intact.
- **FR-012**: In the absence of applicable discovery errors, each host MUST follow the
  table below. Nornir MUST leave other hosts unaffected and MUST never automatically
  bridge modes through a worker thread or an event loop.

| Available tasks | Sync run | Async run |
| --- | --- | --- |
| Both | Run sync | Run async |
| Sync only | Run sync | `SyncTaskOnAsyncRunError` |
| Async only | `AsyncTaskOnSyncRunError` | Run async |
| Neither | `OperationNotRegisteredError` | `OperationNotRegisteredError` |

### Key Entities

- **Operation** defines the shared action and its input and output contracts.
- **Registration** identifies a task and its source for one Operation name, platform,
  connection and execution kind.
- **Execution kind** describes whether a task runs synchronously or asynchronously.
  Connection capabilities remain a separate concern checked during connection acquisition.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Installing one package makes both modes available under one connection name.
- **SC-002**: An operator completes the same action in both modes with zero changes to
  inventory, connection settings or the action's inputs.
- **SC-003**: Existing sync-only and async-only providers require zero declaration edits
  to remain usable in their original mode.
- **SC-004**: Adding, replacing or removing either mode leaves the other mode's task and
  source unchanged in all six cases.
- **SC-005**: All eight combinations of mode requested and tasks available produce the
  specified result, with zero invocations of an incompatible task.
- **SC-006**: A conflict, failed import or incorrect declaration specific to one mode
  causes zero failed runs in the healthy mode.
- **SC-007**: A maintainer can identify both tasks, their modes and their providers from
  one listing without running either task.
- **SC-008**: Both registration orders select the same task for each mode.

## Assumptions

- This extends [Typed Operations](../004-typed-operations/spec.md). The rules above
  supersede its three-part-only declaration and single-task uniqueness rules. Existing
  malformed-name and shared contract failures retain their Operation-wide scope.
- Users choose a compatible runner. Connection lifetimes, simultaneous connections,
  automatic reopening and new execution runtimes are outside this feature.
- The existing lookup and removal actions evolve during the 3.7 prerelease, as discussed
  in the [prerelease guide](../../docs/upgrading/testing_3_7_prereleases.rst).
  Record the rationale under Principle VI during planning and PR review.
