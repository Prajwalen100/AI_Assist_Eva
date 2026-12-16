"""Typed application errors mapped to stable API error codes.

Every error carries a machine-readable ``code`` so the frontend can branch on
it (for example to render the "OCR not configured" empty state) instead of
pattern-matching prose.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


class AppError(Exception):
    status_code: int = 400
    code: str = "APP_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: Optional[str] = None,
        status_code: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details or {}

    def to_payload(self) -> Dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"


class AuthenticationError(AppError):
    status_code = 401
    code = "AUTHENTICATION_ERROR"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "PERMISSION_DENIED"


class TenantIsolationError(AppError):
    """Raised when a request reaches a resource belonging to another college."""

    status_code = 404  # deliberately 404, not 403: existence must not leak
    code = "NOT_FOUND"


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class DuplicateSubmissionError(ConflictError):
    code = "DUPLICATE_SUBMISSION"


class UploadRejectedError(AppError):
    status_code = 413
    code = "UPLOAD_REJECTED"


class NotConfiguredError(AppError):
    """A capability is unavailable because credentials were never supplied.

    Phase 17: the application must clearly report this rather than pretending
    the feature succeeded.
    """

    status_code = 503
    code = "NOT_CONFIGURED"


class OCRNotConfiguredError(NotConfiguredError):
    code = "OCR_NOT_CONFIGURED"


class AINotConfiguredError(NotConfiguredError):
    code = "AI_NOT_CONFIGURED"


class ProviderError(AppError):
    status_code = 502
    code = "PROVIDER_ERROR"


class OCRProviderError(ProviderError):
    code = "OCR_PROVIDER_ERROR"


class AIProviderError(ProviderError):
    code = "AI_PROVIDER_ERROR"


class InvalidModelResponseError(AppError):
    """The model returned JSON that failed schema or arithmetic validation."""

    status_code = 502
    code = "INVALID_MODEL_RESPONSE"


class ResultsNotPublishedError(PermissionDeniedError):
    code = "RESULTS_NOT_PUBLISHED"


class WorkflowStateError(ConflictError):
    code = "INVALID_WORKFLOW_STATE"
