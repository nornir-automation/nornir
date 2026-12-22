# Package contract — Operation tasks

A provider may publish both implementations in one distribution.

```toml
[project.entry-points."nornir.plugins.operation_tasks"]
"get_config.eos.scrapli.sync" = "example.tasks:get_config"
"get_config.eos.scrapli.async" = "example.tasks:aget_config"
```

Existing declarations such as `get_config.eos.scrapli` infer kind from the task.
Each component must be nonempty and contain no dot. Only the exact suffixes above
are valid. Contract declarations in `nornir.plugins.operations` remain unchanged.

| Declaration or event | Import and failure scope |
| --- | --- |
| Malformed name, including unknown suffix | Record OperationEntryPointError against the Operation name before importing. Identify distribution, declaration and accepted formats. |
| Explicit kind | Skip protected kind. Otherwise import and validate. Import failure or mismatch yields OperationEntryPointError for the declared kind only. Never register the mismatched task. |
| Legacy name | Skip only if both kinds are protected. Otherwise import, infer kind and ignore a protected result. If import fails, record the error for each unprotected kind. |
| Competing tasks of one known kind | Record OperationAlreadyRegisteredError for that kind, naming both sources. Equal tasks remain idempotent. |

A local replacement or removal protects a kind. Recheck protection after imports.
Preserve the original cause of import errors. One broken declaration does not stop
other declarations loading. A protected declaration can share a module with another
declaration that still requires import. Suppression applies to individual declarations.
