"""Shared API schema building blocks."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Generic, List, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Page(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int = 1
    page_size: int = 50

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // max(self.page_size, 1)))


class JobAccepted(BaseModel):
    """Returned by every endpoint that starts background work (Phase 10)."""

    job_id: Optional[str] = None
    task_id: Optional[str] = None
    status: str = "queued"
    message: str
    #: Where to poll for progress.
    status_url: Optional[str] = None


class OperationResult(BaseModel):
    success: bool = True
    message: str
    data: Dict[str, Any] = Field(default_factory=dict)
