from __future__ import annotations

from typing import Any


class GlobalState:
    """Share state across Nornir instances created by filtering an inventory.

    The ``failed_hosts`` set contains the names of hosts where a task failed.
    """

    __slots__ = "dry_run", "failed_hosts"

    def __init__(self, dry_run: bool = False, failed_hosts: set[str] | None = None) -> None:
        self.dry_run = dry_run
        self.failed_hosts = failed_hosts or set()

    def recover_host(self, host: str) -> None:
        """Remove ``host`` from list of failed hosts."""
        self.failed_hosts.discard(host)

    def reset_failed_hosts(self) -> None:
        """Reset failed hosts and make all hosts available for future tasks."""
        self.failed_hosts = set()

    def dict(self) -> dict[str, Any]:
        """Return a dictionary representing the object.

        Returns:
            The value of each attribute in ``__slots__`` keyed by its name.

        """
        return {item: getattr(self, item) for item in GlobalState.__slots__}
