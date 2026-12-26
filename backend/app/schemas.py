"""Pydantic schemas and domain types for Tamam."""

from typing import Any, Literal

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
    hotel_timezone: str | None = None
    hotel_currency: str | None = None
    support_view: bool = False
    modules: dict[str, bool] = Field(
        default_factory=lambda: {
            "core": True,
            "booking": False,
            "tables": False,
            "feedback": False,
            "leads_concierge": False,
        }
    )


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
    client_message_id: str | None = Field(default=None, max_length=80)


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
    slug: str | None = Field(
        default=None, min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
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


class TaskAssign(BaseModel):
    """Payload for POST /tasks/{id}/assign."""

    staff_id: str
    note: str | None = Field(default=None, max_length=500)


class TaskActionNote(BaseModel):
    """Optional note payload for acknowledge, complete, cancel, or reopen."""

    note: str | None = Field(default=None, max_length=500)


class EmergencyNumbersSchema(BaseModel):
    """Emergency phone numbers configured per hotel."""

    ambulance: str = Field(default="", max_length=32)
    police: str = Field(default="", max_length=32)
    fire: str = Field(default="", max_length=32)
    security_desk: str = Field(default="", max_length=32)


class HotelProfileUpdateRequest(BaseModel):
    """Payload for PUT /manager/hotel-setup/profile."""

    name: str = Field(min_length=2, max_length=120)
    address: str = Field(default="", max_length=300)
    phone: str = Field(default="", max_length=40)
    check_in_time: str = Field(default="15:00", pattern=r"^\d{2}:\d{2}$")
    check_out_time: str = Field(default="12:00", pattern=r"^\d{2}:\d{2}$")
    currency: str = Field(default="AED", min_length=3, max_length=8)
    languages: list[str] = Field(min_length=1)
    default_reply_language: str = Field(default="en", min_length=2, max_length=10)
    emergency_numbers: EmergencyNumbersSchema = Field(default_factory=EmergencyNumbersSchema)


class RoomTypeRequest(BaseModel):
    """Payload for creating or updating a room type."""

    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    capacity: int = Field(ge=1, le=20)
    bed_type: str = Field(min_length=2, max_length=60)
    amenities: list[str] = Field(default_factory=list)
    nightly_rate: float = Field(ge=0, le=1000000)


class RoomCreateRequest(BaseModel):
    """Payload for creating a single room."""

    number: str = Field(min_length=1, max_length=20)
    floor: int = Field(ge=-5, le=200)
    room_type: str = Field(min_length=1, max_length=80)
    connecting_room: str | None = Field(default=None, max_length=20)
    status: Literal["available", "occupied", "maintenance", "inactive"] = "available"


class RoomRangeCreateRequest(BaseModel):
    """Payload for bulk-creating rooms by floor range x rooms per floor."""

    floor_start: int = Field(ge=-5, le=200)
    floor_end: int = Field(ge=-5, le=200)
    rooms_per_floor: int = Field(ge=1, le=100)
    room_type: str = Field(min_length=1, max_length=80)
    status: Literal["available", "occupied", "maintenance", "inactive"] = "available"


class RoomUpdateRequest(BaseModel):
    """Payload for updating a room."""

    number: str | None = Field(default=None, min_length=1, max_length=20)
    floor: int | None = Field(default=None, ge=-5, le=200)
    room_type: str | None = Field(default=None, min_length=1, max_length=80)
    connecting_room: str | None = Field(default=None, max_length=20)
    status: Literal["available", "occupied", "maintenance", "inactive"] | None = None


class WeekdayHoursSchema(BaseModel):
    """Opening hours for a single weekday."""

    open: str = Field(default="07:00", pattern=r"^\d{2}:\d{2}$")
    close: str = Field(default="23:00", pattern=r"^\d{2}:\d{2}$")
    closed: bool = False


class RestaurantRequest(BaseModel):
    """Payload for creating or updating a restaurant."""

    name: str = Field(min_length=2, max_length=100)
    cuisine: str = Field(min_length=2, max_length=80)
    opening_hours: dict[str, WeekdayHoursSchema] = Field(default_factory=dict)
    slot_length: int = Field(default=60, ge=15, le=240)
    seats_per_slot: int = Field(default=20, ge=1, le=500)
    max_party_size: int = Field(default=8, ge=1, le=50)
    in_room_dining: bool = False
    auto_confirm: bool = True
    min_lead_hours: int = Field(default=2, ge=0, le=72)
    cancel_cutoff_hours: int = Field(default=2, ge=0, le=72)
    approval_above_party: int = Field(default=8, ge=1, le=50)
    request_timeout_minutes: int = Field(default=60, ge=5, le=1440)


class SlotUpdateRequest(BaseModel):
    """Payload for blocking/unblocking or updating seats on a dining slot."""

    blocked: bool | None = None
    seats_total: int | None = Field(default=None, ge=0, le=500)


class InventoryCreateRequest(BaseModel):
    """Payload for creating an inventory item."""

    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=2, max_length=60)
    unit: str = Field(default="pcs", min_length=1, max_length=20)
    stock: int = Field(ge=0, le=1000000)
    low_threshold: int = Field(ge=0, le=1000000)
    substitutes: list[str] = Field(default_factory=list)


class InventoryUpdateRequest(BaseModel):
    """Payload for updating an inventory item."""

    name: str | None = Field(default=None, min_length=2, max_length=100)
    category: str | None = Field(default=None, min_length=2, max_length=60)
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    low_threshold: int | None = Field(default=None, ge=0, le=1000000)
    substitutes: list[str] | None = None


class InventoryRestockRequest(BaseModel):
    """Payload for POST /manager/hotel-setup/inventory/{id}/restock."""

    amount: int = Field(ge=1, le=100000)
    note: str = Field(default="", max_length=200)


class InventoryAdjustRequest(BaseModel):
    """Payload for POST /manager/hotel-setup/inventory/{id}/adjust."""

    delta: int = Field(ge=-100000, le=100000)
    reason: str = Field(min_length=2, max_length=200)


class DepartmentPrioritySlaSchema(BaseModel):
    """Acknowledge and completion SLA targets in minutes."""

    acknowledge_minutes: int = Field(ge=1, le=1440)
    complete_minutes: int = Field(ge=1, le=10080)


class DepartmentConfigSchema(BaseModel):
    """Per-department SLA targets and default staff capacity."""

    sla: dict[Literal["low", "normal", "high", "urgent"], DepartmentPrioritySlaSchema]
    staff_capacity: int = Field(ge=1, le=20)


class DepartmentsSlaUpdateRequest(BaseModel):
    """Payload for PUT /manager/hotel-setup/departments."""

    departments: dict[str, DepartmentConfigSchema]


class ApprovalRulesUpdateRequest(BaseModel):
    """Payload for PUT /manager/hotel-setup/approval-rules."""

    rules: dict[str, bool]


class HotelInfoRequest(BaseModel):
    """Payload for creating or updating a hotel info base entry."""

    title: str = Field(min_length=2, max_length=120)
    text: str = Field(min_length=2, max_length=4000)
    language: str = Field(default="en", min_length=2, max_length=10)
    public: bool = True


class CsvImportCommitRequest(BaseModel):
    """Payload for committing validated CSV rows."""

    rows: list[dict[str, Any]] = Field(min_length=1, max_length=1000)


class RoomLiveStatusRequest(BaseModel):
    """Payload for PATCH /tasks/rooms/{room_number}/status."""

    status: Literal[
        "clean", "dirty", "occupied", "out_of_order", "available", "maintenance", "inactive"
    ]
    reason: str | None = Field(default=None, max_length=300)


class ForgotPasswordRequest(BaseModel):
    """Payload for POST /auth/forgot-password."""

    email: EmailStr


class PublicPageSettingsUpdateRequest(BaseModel):
    """Manager settings for the hotel's public landing page and AI budget."""

    published: bool = False
    tagline: str = Field(default="", max_length=160)
    about: str = Field(default="", max_length=2500)
    hero_photo_id: str | None = Field(default=None, max_length=64)
    daily_ai_budget: int = Field(default=300, ge=1, le=5000)


class PhotoReorderRequest(BaseModel):
    """Ordered list of public gallery photo IDs."""

    photo_ids: list[str] = Field(min_length=0, max_length=12)


class PublicLeadCreateRequest(BaseModel):
    """Public enquiry / lead submission from /h/:slug."""

    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    message: str = Field(min_length=2, max_length=1500)
    check_in: str | None = Field(default=None, max_length=30)
    check_out: str | None = Field(default=None, max_length=30)
    guests: int | None = Field(default=None, ge=1, le=20)
    consent: Literal[True]


class ManagerLeadUpdateRequest(BaseModel):
    """Manager update to a lead's status and internal notes."""

    status: Literal["new", "contacted", "closed"]
    notes: str = Field(default="", max_length=2000)


class PublicConciergeRequest(BaseModel):
    """Visitor message to the read-only Ask Tamam concierge."""

    session_id: str = Field(min_length=6, max_length=80)
    message: str = Field(min_length=1, max_length=500)
    language: Literal["en", "ar", "hi", "ru"] = "en"


class BookingTaxLine(BaseModel):
    """Named percentage tax or fee line configured by the hotel manager."""

    name: str = Field(min_length=1, max_length=80)
    percent: float = Field(ge=0.0, le=100.0)


class BookingSettingsUpdateRequest(BaseModel):
    """Manager booking engine configuration per hotel."""

    hold_minutes: int = Field(default=15, ge=1, le=120)
    free_cancellation_hours: int = Field(default=48, ge=0, le=720)
    tax_lines: list[BookingTaxLine] = Field(default_factory=list, max_length=10)
    per_night_fee_name: str = Field(default="", max_length=80)
    per_night_fee_amount: float = Field(default=0.0, ge=0.0, le=5000.0)
    min_nights: int = Field(default=1, ge=1, le=30)
    max_nights: int = Field(default=30, ge=1, le=90)
    max_days_ahead: int = Field(default=365, ge=1, le=730)
    max_adults: int = Field(default=6, ge=1, le=20)
    max_children: int = Field(default=4, ge=0, le=20)
    late_cancellation_rule: Literal["no_refund", "first_night_retained", "percentage_retained"] = (
        "no_refund"
    )
    late_cancellation_percent: float = Field(default=100.0, ge=0.0, le=100.0)
    auto_approve_extensions: bool = False
    extension_payment_expiry_minutes: int = Field(default=120, ge=15, le=1440)
    early_departure_refund_policy: Literal["non_refundable", "refund_on_request"] = "non_refundable"
    early_departure_auto_refund: bool = False


class GuestStayExtensionRequest(BaseModel):
    """Payload for POST /guest/stay-extension."""

    new_check_out: str = Field(min_length=10, max_length=10)
    target_room_number: str | None = Field(default=None, max_length=32)


class GuestEarlyDepartureRequest(BaseModel):
    """Payload for POST /guest/early-departure."""

    date: str = Field(min_length=10, max_length=10)
    time: str | None = Field(default=None, max_length=10)
    request_refund: bool = False


class PublicHoldCreateRequest(BaseModel):
    """Public 15-minute room hold request."""

    room_type: str = Field(min_length=1, max_length=100)
    check_in: str = Field(min_length=10, max_length=10)
    check_out: str = Field(min_length=10, max_length=10)
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str = Field(min_length=5, max_length=40)
    arrival_time: str | None = Field(default=None, max_length=40)
    special_requests: str = Field(default="", max_length=1000)
    consent: Literal[True]
    website: str = Field(default="", max_length=200)
    language: Literal["en", "ar", "hi", "ru"] = "en"
    source: Literal["web", "concierge"] = "web"
    concierge_session_id: str | None = Field(default=None, max_length=80)
    preferences: dict[str, bool] = Field(default_factory=dict)


class PublicBookingCancelRequest(BaseModel):
    """Visitor cancellation request."""

    reason: str = Field(default="", max_length=500)


class ManagerBookingActionRequest(BaseModel):
    """Manager release-hold or cancel-booking payload with required reason."""

    reason: str = Field(min_length=2, max_length=500)
    refund_choice: Literal["policy", "full", "none"] = "policy"


class PaymentSettingsUpdateRequest(BaseModel):
    """Manager payment configuration per hotel (live mode remains locked)."""

    pay_now_enabled: bool = True
    charge_rule: Literal["full", "first_night", "percentage"] = "full"
    charge_percent: float = Field(default=100.0, ge=1.0, le=100.0)
    demo_exchange_rate: float = Field(default=23.0, ge=1.0, le=1000.0)


class ManagerRefundRequest(BaseModel):
    """Manager refund payload with required reason and optional partial amount."""

    reason: str = Field(min_length=2, max_length=500)
    amount: float | None = Field(default=None, gt=0.0, le=10000000.0)


class PublicTableBookingCreateRequest(BaseModel):
    """Public restaurant table booking request."""

    restaurant_id: str = Field(min_length=1, max_length=80)
    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)
    party_size: int = Field(ge=1, le=50)
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str = Field(min_length=5, max_length=40)
    notes: str = Field(default="", max_length=500)
    consent: Literal[True]
    website: str = Field(default="", max_length=200)
    language: Literal["en", "ar", "hi", "ru"] = "en"
    source: Literal["web", "concierge"] = "web"
    concierge_session_id: str | None = Field(default=None, max_length=80)


class GuestTableBookingCreateRequest(BaseModel):
    """In-stay guest table booking request (uses stay session)."""

    restaurant_id: str = Field(min_length=1, max_length=80)
    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)
    party_size: int = Field(ge=1, le=50)
    notes: str = Field(default="", max_length=500)


class TableBookingCancelRequest(BaseModel):
    """Cancel request for a table booking."""

    reason: str = Field(default="", max_length=500)


class ManagerTableBookingActionRequest(BaseModel):
    """Manager action (decline, cancel, etc.) on a table booking."""

    reason: str = Field(default="", max_length=500)


class ManagerTableBookingMoveRequest(BaseModel):
    """Manager request to move a table booking to another slot."""

    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)
    restaurant_id: str | None = Field(default=None, max_length=80)


class ManagerWalkInTableBookingRequest(BaseModel):
    """Manager walk-in or phone table booking request."""

    restaurant_id: str = Field(min_length=1, max_length=80)
    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)
    party_size: int = Field(ge=1, le=50)
    guest_name: str = Field(min_length=2, max_length=120)
    guest_phone: str = Field(default="", max_length=40)
    guest_email: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=500)
    source: Literal["manager", "phone", "walk_in"] = "manager"


class FeedbackSubmitRequest(BaseModel):
    """Public guest feedback submission at /f/:token."""

    overall_rating: int = Field(ge=1, le=5)
    room_cleanliness: int | None = Field(default=None, ge=1, le=5)
    staff_service: int | None = Field(default=None, ge=1, le=5)
    dining: int | None = Field(default=None, ge=1, le=5)
    value: int | None = Field(default=None, ge=1, le=5)
    requests_handled: int | None = Field(default=None, ge=1, le=5)
    comment: str = Field(default="", max_length=2000)
    contact_requested: bool = False


class FeedbackHandleRequest(BaseModel):
    """Manager mark-handled payload for a feedback item."""

    internal_note: str = Field(default="", max_length=1000)


class FeedbackSettingsUpdateRequest(BaseModel):
    """Manager settings for auto-checkout grace hours and guest feedback."""

    auto_checkout_grace_hours: int = Field(default=3, ge=0, le=24)
    feedback_delay_hours: int = Field(default=2, ge=0, le=72)
    feedback_review_url: str = Field(default="", max_length=500)
    feedback_reminders_enabled: bool = True


class BalanceSettleRequest(BaseModel):
    """Manager front-desk balance settlement payload."""

    note: str = Field(default="", max_length=500)


class HotelModulesUpdateRequest(BaseModel):
    """Super admin per-hotel module switches (core is always True)."""

    booking: bool = False
    tables: bool = False
    feedback: bool = False
    leads_concierge: bool = False
    voice: bool = False


class VoiceTurnRequest(BaseModel):
    """Payload for POST /voice/turn called by Bolna."""

    call_id: str = Field(min_length=1, max_length=120)
    caller_number: str = Field(default="", max_length=40)
    dialed_number: str = Field(min_length=1, max_length=40)
    utterance: str = Field(default="", max_length=1000)
    language: str = Field(default="en", max_length=16)


class VoiceTurnResponse(BaseModel):
    """Response returned to Bolna from POST /voice/turn."""

    speak: str
    end_call: bool = False
    transfer: str | None = None


class VoiceEventRequest(BaseModel):
    """Payload for POST /voice/events webhook from Bolna."""

    event: str = Field(min_length=1, max_length=60)
    call_id: str = Field(min_length=1, max_length=120)
    dialed_number: str = Field(default="", max_length=40)
    duration_seconds: int | None = Field(default=None, ge=0)
    cost_estimate: float | None = Field(default=None, ge=0.0)
    error: str | None = Field(default=None, max_length=500)


class VoiceSettingsUpdateRequest(BaseModel):
    """Manager configuration for outbound callback voice channel."""

    bolna_agent_id_en: str = Field(default="", max_length=120)
    bolna_agent_id_hi: str = Field(default="", max_length=120)
    bolna_agent_id: str = Field(default="", max_length=120)
    dialed_number: str = Field(default="", max_length=40)
    enabled_languages: list[str] = Field(default_factory=lambda: ["en", "hi"], max_length=10)
    allowed_countries: list[str] = Field(
        default_factory=lambda: ["AE", "IN", "US", "GB"], max_length=30
    )
    transfer_number: str = Field(default="", max_length=40)
    after_hours_message: str = Field(
        default=(
            "Our phone assistant calls between 08:00 and 21:00 hotel time. Please message "
            "us in chat anytime."
        ),
        max_length=400,
    )
    disclosure_text: str = Field(
        default=(
            "An AI assistant will call this number. The call may be transcribed. You can "
            "say stop at any time."
        ),
        max_length=300,
    )
    recording_note: str = Field(
        default=(
            "Audio is handled by the telephony provider; Tamam stores only redacted transcripts."
        ),
        max_length=300,
    )
    monthly_minutes_cap: int = Field(default=500, ge=10, le=50000)
    min_wallet_balance: float = Field(default=1.0, ge=0.0, le=1000.0)
    max_call_seconds: int = Field(default=240, ge=60, le=900)
    business_hours_start: str = Field(default="08:00", max_length=5)
    business_hours_end: str = Field(default="21:00", max_length=5)


class PublicCallbackCreateRequest(BaseModel):
    """Public hotel page callback request."""

    session_id: str = Field(min_length=4, max_length=120)
    phone: str = Field(min_length=7, max_length=24)
    language: Literal["en", "hi"] = "en"
    topic: str = Field(default="booking", max_length=120)
    first_name: str = Field(default="Guest", max_length=80)
    consent: bool
    bot_check: str = Field(default="human", max_length=40)
    website: str = Field(default="", max_length=120)


class GuestCallbackCreateRequest(BaseModel):
    """Stay app callback request (can use masked booking phone)."""

    use_booking_phone: bool = True
    phone: str | None = Field(default=None, max_length=24)
    language: Literal["en", "hi"] = "en"
    topic: str = Field(default="room request", max_length=120)
    consent: bool
    website: str = Field(default="", max_length=120)
