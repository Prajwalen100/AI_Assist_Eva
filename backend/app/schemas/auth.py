"""Authentication schemas."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import ORMModel


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: "CurrentUser"
    #: The same capability flags /auth/me returns, so the frontend can render
    #: the right navigation immediately after sign-in without a second call.
    permissions: dict = Field(default_factory=dict)


class CurrentUser(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    college_id: Optional[uuid.UUID] = None
    can_publish_results: bool = False
    is_active: bool = True
    last_login_at: Optional[datetime] = None


class CollegeContext(BaseModel):
    id: uuid.UUID
    name: str
    code: str


class MeResponse(BaseModel):
    user: CurrentUser
    college: Optional[CollegeContext] = None
    #: Capability flags the frontend uses to decide what to render, so the UI
    #: and the API agree on permissions from one source.
    permissions: dict


TokenResponse.model_rebuild()
