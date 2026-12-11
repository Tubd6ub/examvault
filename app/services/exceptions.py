"""Domain exceptions raised by the ExamVault service layer."""

from __future__ import annotations


class ExamVaultError(Exception):
    """Base domain exception."""


class ValidationError(ExamVaultError):
    """Raised when user-supplied metadata or file content is invalid."""


class NotFoundError(ExamVaultError):
    """Raised when a requested resource does not exist."""


class AuthenticationRequiredError(ExamVaultError):
    """Raised when an unauthenticated actor requests a protected action."""


class PermissionDeniedError(ExamVaultError):
    """Raised when an authenticated actor lacks permission for an action."""


class StorageError(ExamVaultError):
    """Raised when S3 object storage operations fail."""
