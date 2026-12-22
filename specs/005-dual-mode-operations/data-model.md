# Phase 1 data model

## Entities and identity

| Entity | Fields and relationships | Invariants |
| --- | --- | --- |
| Operation contract | Name, input model, output model | Shared by both modes. A registration can precede its contract. |
| OperationKind | SYNC or ASYNC | Values are `sync` and `async`. Absence of a filter never creates a third kind. |
| Registration | Operation name, platform, connection, kind, task, source | First four fields form the key. Names are non-empty strings. At most one registration per key. |
| RegistrationSource | Origin kind, module, qualified name, optional distribution and entry point | Origin stays `call` or `entry_point`. It is independent of execution kind. |
| Shared failure | Operation name and recorded errors | Contract and malformed declaration failures apply to both kinds. |
| Per-kind state | Optional registration, recorded errors, package suppression flag | A conflict can coexist with the original task. A suppressed key can have a local replacement or be empty. |

Use the same four-part key in registration, task failure and override collections.
The two keys for a triple are independent. Legacy import failures are recorded against
each unprotected key. Copy recorded exceptions when raising to keep host context isolated.

## Transitions for one key

| Event | Result |
| --- | --- |
| Ordinary local registration | Insert if empty. Equal tasks reuse the original registration. A different task raises immediately and leaves state intact. |
| Local replacement | Keep an equal registration or install the replacement. Always clear this key's failures and suppress package discovery for it. |
| Removal | Clear registration and failures, mark suppressed. Without a filter apply to both keys atomically. |
| Local registration after removal | Install the task while retaining package suppression. |
| Package publication | Ignore suppressed keys. Accept an empty key or equal task. Record conflicts without replacing the original. |
| Package failure | Append to the applicable unsuppressed keys. An unrelated successful declaration never clears a failure. |
| Test reset | Clear all state and restore lazy loading. |

## Read precedence

1. Normalize the optional filter, finish lazy discovery and check shared errors.
2. Snapshot the two registrations and first applicable failures together. Avoid
   running user code or copying exceptions while holding the state lock.
3. For an unqualified lookup, report any failure first (sync then async), then
   ambiguity, the sole task or absence. Qualified lookup checks only its own key.
4. Execution checks the requested failure, then the requested task. If absent,
   use a healthy opposite task solely for mismatch diagnostics. If the opposite
   kind is absent or failed, report absence. Never invoke an incompatible task.
5. A selected task remains bound for that invocation. Later changes affect future
   selections. Connection state and lifecycle remain host responsibilities.
