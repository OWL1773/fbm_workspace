"""Safe exception types whose messages never include archived content."""


class ArchiveSecurityError(RuntimeError):
    """Archive path, permissions, key, or signature failed a security check."""


class ArchiveIntegrityError(RuntimeError):
    """The append-only event chain does not match its durable state."""
