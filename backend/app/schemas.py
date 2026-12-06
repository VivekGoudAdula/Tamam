"""Pydantic schemas and domain types for Tamam."""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Role = Literal["super_admin", "guest", "staff", "manager"]
Department = Literal["front_desk", "housekeeping", "engineering", "fnb", "security"]
ReplyLanguage = Literal["en", "ar", "hi", "ru"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
TaskStatus = Literal["open", "queued", "assigned", "acknowledged", "completed", "cancelled"]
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
    must_change_password: bool = False


class UserOut(BaseModel):
    """Public user representation (never includes password_hash)."""

    id: str
    name: str
    email: EmailStr
    role: Role
    department: Department | None = None
    room: str | None = None
    booking_code: str | None = None
    stay_status: str | None = None
    must_change_password: bool = False
    hotel_id: str | None = None
    hotel_name: str | None = None
    support_view: bool = False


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

    role: Literal["guest", "staff", "manager"]
    hotel_slug: str | None = Field(default=None, max_length=100)


class StayLoginRequest(BaseModel):
    """Payload for POST /auth/stay-login (booking code + last name, or QR token)."""

    booking_code: str | None = Field(default=None, max_length=32)
    last_name: str | None = Field(default=None, max_length=80)
    token: str | None = Field(default=None, max_length=256)
    hotel_slug: str | None = Field(default=None, max_length=100)


class ChangePasswordRequest(BaseModel):
    """Payload for POST /auth/change-password."""

    current_password: str | None = Field(default=None, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AcceptInviteRequest(BaseModel):
    """Payload for POST /auth/accept-invite."""

    token: str = Field(min_length=8, max_length=256)
    password: str = Field(min_length=8, max_length=128)


class StaffCreateRequest(BaseModel):
    """Payload for POST /manager/team."""

    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    department: Department
    languages: list[str] = Field(min_length=1, max_length=6)
    role: Literal["staff", "supervisor"] = "staff"
    access_mode: Literal["temp_password", "invite_link"] = "temp_password"
    temp_password: str | None = Field(default=None, min_length=8, max_length=128)


class StaffUpdateRequest(BaseModel):
    """Payload for PATCH /manager/team/{staff_id}."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    department: Department | None = None
    languages: list[str] | None = Field(default=None, min_length=1, max_length=6)
    role: Literal["staff", "supervisor"] | None = None
    weekly_shifts: dict[str, list[str]] | None = None
    add_one_off_shift: dict[str, str] | None = None
    remove_one_off_shift: dict[str, str] | None = None


class DepartmentCapacitiesRequest(BaseModel):
    """Payload for PATCH /manager/team/capacities."""

    capacities: dict[Department, int]


class StaffAvailabilityActionRequest(BaseModel):
    """Payload for POST /staff/availability."""

    action: Literal["start_shift", "break", "end_shift"]


class HotelCreateRequest(BaseModel):
    """Payload for POST /platform/hotels."""

    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    city: str = Field(default="", max_length=80)
    country: str = Field(default="", max_length=80)
    timezone: str = Field(default="Asia/Dubai", min_length=2, max_length=64)
    currency: str = Field(default="AED", min_length=3, max_length=8)
    languages: list[str] = Field(default_factory=lambda: ["en", "ar", "hi", "ru"])


class HotelLocationUpdateRequest(BaseModel):
    """Payload for PATCH /manager/hotel-location."""

    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    city: str | None = Field(default=None, max_length=80)
    country: str | None = Field(default=None, max_length=80)


class HotelUpdateRequest(BaseModel):
    """Payload for PATCH /platform/hotels/{hotel_id}."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    country: str | None = Field(default=None, min_length=2, max_length=80)
    timezone: str | None = Field(default=None, min_length=2, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=8)
    languages: list[str] | None = None


class ManagerCreateRequest(BaseModel):
    """Payload for POST /platform/hotels/{hotel_id}/managers."""

    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    access_mode: Literal["temp_password", "invite_link"] = "temp_password"
    temp_password: str | None = Field(default=None, min_length=8, max_length=128)


class TaskAssign(BaseModel):
    """Payload for POST /tasks/{id}/assign."""

    staff_id: str
    note: str | None = Field(default=None, max_length=500)


class TaskActionNote(BaseModel):
    """Optional note payload for acknowledge, complete, cancel, or reopen."""

    note: str | None = Field(default=None, max_length=500)
