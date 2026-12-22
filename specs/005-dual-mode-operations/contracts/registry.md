# Python contract — Operations

Expose `OperationKind` from `nornir.core.operations`. It inherits from str and Enum.
`OperationKind.SYNC` and `OperationKind.ASYNC` compare and format as `sync` and
`async`. Returned `Registration.kind` is always an enum member. Source kind is unchanged.

## Calls

The following signatures describe calls to OperationRegistry.

```python
def get(operation: str, platform: str, connection: str, *,
        kind: OperationKind | str | None = None) -> Registration: ...

def deregister(*, operation: str, platform: str, connection: str,
               kind: OperationKind | str | None = None) -> None: ...
```

- Omission and None are equivalent. Validate exact values before side effects.
  Empty text, uppercase text and `asyncio` raise ValueError.
- Both registration methods keep their signatures. A task supplies its own kind.
  No connection plugin, runner or device is required to register or inspect it.
- `replace=True` and filtered removal affect only their kind. Unfiltered removal
  clears both, even before first discovery. See [state transitions](../data-model.md).
- `operations()` lists both sources and kinds, sorted by platform, connection and
  kind value within each Operation. It and `load()` raise the first recorded failure
  across all scopes, preserving the existing validation contract.

## Diagnostics

Use exceptions from `nornir.core.exceptions`. Introduce
`OperationAmbiguousRegistrationError` deriving from OperationError for unqualified
lookup of two healthy tasks. Name the Operation, platform and connection and suggest
both `kind="sync"` and `kind="async"`. Explicit lookup never raises ambiguity.

A missing requested registration raises OperationNotRegisteredError. Name
the requested kind and preserve deduplicated platform.connection suggestions, which
cover both kinds. Conflicts raise OperationAlreadyRegisteredError naming the kind and
both sources. Package failures follow the
[package contract](entry-points.md).

Execution supplies its mode internally. Preserve the [eight dispatch outcomes](../spec.md#functional-requirements)
for both run and submit methods, their async counterparts, streaming and nested tasks.
Keep existing host and task attribution on mismatches and result errors.
