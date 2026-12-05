"""Pydantic schemas and domain types for Tamam."""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Role = Literal["guest", "staff", "manager"]
Department = Literal["front_desk", "housekeeping", "engineering", "fnb", "security"]
ReplyLanguage = Literal["en", "ar", "hi", "ru"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
TaskStatus = Literal["open", "assigned", "acknowledged", "completed", "cancelled"]
TaskSource = Literal["manual", "guest", "agent", "approval"]
ActorType = Literal["user", "system", "agent", "simulated_staff"]
SimBehavior = Literal["off", "normal", "silent", "stuck", "false_completion"]


class LoginRequest(BaseModel):
    """Credentials payload for POST /auth/login."""

    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    """JWT access token and basic user identity returned on login."""

    access_token: str
    token_type: str = "bearer"
    name: str
    role: Role


class UserOut(BaseModel):
    """Public user representation (never includes password_hash)."""

    id: str
    name: str
    email: EmailStr
    role: Role
    department: Department | None = None


class TaskCreate(BaseModel):
    """Payload for POST /tasks (manager)."""

    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    department: Department
    priority: TaskPriority = "normal"
    room: str | None = Field(default=None, max_length=32)
    guest_id: str | None = None


class GuestRequestCreate(BaseModel):
    """Payload for POST /guest/requests."""

    text: str = Field(min_length=1, max_length=1000)


class GuestChatRequest(BaseModel):
    """Payload for POST /guest/chat."""

    message: str = Field(min_length=1, max_length=1000)


class GuestLanguageUpdate(BaseModel):
    """Payload for PATCH /guest/language."""

    reply_language: ReplyLanguage


class ApprovalApproveRequest(BaseModel):
    """Optional note payload for POST /manager/approvals/{id}/approve."""

    note: str | None = Field(default=None, max_length=500)


class ApprovalRejectRequest(BaseModel):
    """Required reason payload for POST /manager/approvals/{id}/reject."""

    reason: str = Field(min_length=1, max_length=500)


class PIIRevealRequest(BaseModel):
    """Payload for POST /manager/pii/reveal."""

    collection: Literal["guests", "reservations", "staff"]
    id: str


class SettingsUpdateRequest(BaseModel):
    """Payload for PATCH /manager/settings."""

    sla_scale: float = Field(ge=0.05, le=2.0)


class SimulationUpdateRequest(BaseModel):
    """Payload for PATCH /manager/simulation."""

    staff_id: str
    behavior: SimBehavior


class TranslationRateRequest(BaseModel):
    """Payload for POST /manager/translations/{id}/rate."""

    approved: bool


class EvalRunRequest(BaseModel):
    """Payload for POST /manager/eval/run."""

    categories: list[str] | None = None
    repeats: Literal[1, 3] = 1


class DemoLoginRequest(BaseModel):
    """Payload for POST /auth/demo-login."""

    role: Role


class TaskAssign(BaseModel):
    """Payload for POST /tasks/{id}/assign."""

    staff_id: str
    note: str | None = Field(default=None, max_length=500)


class TaskActionNote(BaseModel):
    """Optional note payload for acknowledge, complete, cancel, or reopen."""

    note: str | None = Field(default=None, max_length=500)
