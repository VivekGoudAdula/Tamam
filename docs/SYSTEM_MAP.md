# Tamam system map

React Router in frontend/src/App.tsx connects the public hotel catalogue, booking, manage, stay-link and feedback pages to GuestPage, StaffPage, ManagerPage and PlatformPage. AuthContext and ProtectedRoute control navigation. lib/api.ts uses VITE_API_URL and a local bearer token. Manager tabs in components/manager use the same API as the role pages. The service worker handles browser notifications.

FastAPI main.py loads Settings, connects db_manager, attempts platform indexes and starts recovery_worker_loop. Every ten seconds it iterates active hotels with a scoped database and a resettable context variable. Booking runs hold expiry and pre-arrival reminders. Tables runs request expiry and daily slot generation. Checkout and feedback run before task recovery (assignment, simulation, acknowledgement deadlines, completion deadlines and guest timeouts). Email delivery and eval runs can outlive the originating request. Eval resets sandbox data including audit history, so use a disposable database.

## Trust boundaries

dependencies.py resolves users against signed hotel context and active hotel records. Stay sessions also require reservation ID, nonce, active status and checkout grace period. Super admins operate globally or through a manager support view with mutation guards. Public handlers resolve a slug or a stored token hash. Cashfree resolves a stored link after signature verification and checks provider status. TenantDatabase whitelists collections, adds hotel_id to reads, updates, deletes and aggregation input and stamps inserts. GridFS checks metadata. Raw database calls for platform, authentication and public resolution need their own constraints. Platform data includes hotels, usage and platform_audit.

Guest chat screens emergencies and injection before model execution. Policy and feasibility constrain tools, restricted requests go to approval, booking proposals require an explicit guest action. Task transitions append audit events. Safety utilities mask contacts and redact PII. llm.py adapts Groq chat completions with bounded retries and usage tracking. Module flags default to core on, booking, tables, feedback, leads_concierge and voice off. Voice also has a global switch.

## Request and state flow

1. The public hotel page resolves an active, published slug. Search and hold use the same availability function with half-open dates. A partial unique multikey index on hotel, room and each held night arbitrates competing inserts. A booking capability authorizes payment initiation. Cashfree events trigger an independent provider status read. Only the winning payment transition creates a reservation, records confirmation and queues the email. Cancellation uses the policy and price snapshots. A manage link, a stay QR and a booking token have different purposes.
2. StayLinkPage exchanges the QR at /auth/stay-login. The reservation ID becomes the guest ID. A staff account instead links users to staff by user ID or email. Public bookings begin as upcoming. This codebase has no manager check-in route. Arrival in the test harness is an explicit fixture change. Public checkout dates are calendar days, interpreted using the hotel clock for expiry. The shorter JWT session cap still applies.
3. Guest chat records a client message ID, calls the safety screen and runs permitted tools sequentially. A completed request retry can reuse its stored reply. Table, checkout and extension cards require a separate confirmation request. Manager approval of an extension starts payment, without changing the stay dates until payment clears.
4. Recovery ranks eligible department members by active work, guest language, longest idle and name. The normal capacity defaults to two. Breaks, disabled staff and ended shifts are excluded. An urgent request can use a busy person only when nobody is available and triggers a supervisor alert. A waiting task is reconsidered each tick. After an acknowledgement reminder, recovery tries other people, then escalates. Acknowledged work receives a completion reminder and escalation. The guest can verify or reopen completed work. The confirmation timeout is ten minutes times sla_scale.
5. Checkout dirties the room, opens turnover, cancels unstarted guest work and flags acknowledged work for follow-up. Feedback invitations use a separate token. Ratings of three or lower plus explicit contact consent create a high-priority recovery task. Manager analytics pairs each scalar with a drilldown. Guest ratings are all-time and covers use hotel-local today.
6. Voice routes and callback records are separate from web chat. External delivery depends on provider settings and enabled modules. The offline harness disables voice delivery, replaces SMTP and payment transport, blocks outgoing HTTP by default and advances time directly. It invokes the worker functions without starting the infinite loop.

## Runtime boundaries

- backend/app/config.py uses pydantic-settings with backend/.env. The frontend reads VITE_API_URL at build time. The build-test.mjs entry point disables dotenv and uses a virtual origin intercepted by Playwright.
- backend/app/seed.py, seed_sandbox.py, migrate_multitenant.py and toggle_modules.py are operational entry points outside request handling. Neither the demo nor the tests run them against an existing database.
- evals/scenarios.json feeds eval_runner.py. Its scenario and invariant checks are deterministic, while responses depend on model availability. The scorecard is separate from journey fixtures and is destructive inside its selected sandbox.
- The CI workflow checks backend Ruff and a TypeScript/Vite build. The verification commands live in E2E_REPORT.md. The test build uses its own output under frontend/node_modules.

## Tenant collections

agent_runs, alerts, approvals, audit_events, bookings, callback_requests, chat_messages, concierge_messages, concierge_sessions, do_not_call, email_events, eval_runs, feedback_requests, guests, hotel_info, inventory, payments, public_leads, public_photos, push_subscriptions, reservations, restaurants, room_types, rooms, sandbox_meta, security_events, settings, shifts, slots, staff, staff_notifications, stay_extensions, table_bookings, tasks, translations, users, voice_calls, voice_outbox

## Settings by environment name

MONGODB_URI, DB_NAME, FRONTEND_ORIGIN, GROQ_API_KEY, MODEL_ORCHESTRATOR, MODEL_FAST, EVAL_ENABLED, DEMO_LOGIN_ENABLED, JWT_SECRET, JWT_EXPIRE_HOURS, SEED_PASSWORD, SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM, APP_BASE_URL, CASHFREE_APP_ID, CASHFREE_SECRET_KEY, CASHFREE_ENV, CASHFREE_API_VERSION, BOLNA_WEBHOOK_SECRET, BOLNA_API_KEY, BOLNA_API_BASE, BOLNA_AGENT_ID, VOICE_ENABLED, BOLNA_ALLOWED_IPS, BOLNA_ENFORCE_IP, SMS_PROVIDER, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN, PLIVO_FROM_NUMBER

## Guest agent tools

get_open_requests, search_tables, propose_table_booking, get_my_table_booking, propose_checkout, propose_extension, propose_early_departure, check_restaurant_availability, check_stock, check_room_status, get_hotel_info, create_task, request_approval, escalate_emergency, confirm_task, report_issue

## Public concierge tools

get_hotel_info, list_room_types, get_room_type, list_restaurants, search_availability, compare_room_types, propose_booking, get_my_booking_status, search_tables, propose_table, get_my_table_booking

## Backend modules

- agent — Tamam Agent v1: guest request classification, feasibility checks, and safe fallback.
- analytics — MongoDB aggregation-backed manager analytics and reproducible drilldown queries.
- bolna_client — Provider client for Bolna Voice AI API (/user/me, /call, /executions/{id}).
- booking_service — B2 Availability Engine, 15-minute holds, and manager bookings service.
- callback_service — V2 Outbound Callback engine: guards, consent, Bolna POST /call, DNC list, and live UI state.
- checkout_feedback_service — B7 Checkout, Balance Settlement, and Guest Feedback & Recovery Service.
- concierge_agent — Read-only 'Ask Tamam' public concierge agent with strict tenant isolation and safety screens.
- config — Application configuration loaded from environment variables.
- db — MongoDB Atlas async client management.
- dependencies — FastAPI authentication, tenant isolation, and role-based authorization dependencies.
- email_service — Generic SMTP email service with background delivery for invites and password resets.
- eval_checks — Deterministic evaluation checks and global safety invariants (no LLM judge).
- eval_runner — In-app evaluation runner executing evals/scenarios.json through the live Tamam pipeline.
- feasibility — Read-only feasibility check tools for Agent v1 (never mutate slots, stock, or rooms).
- hotel_setup_service — Tenant-scoped hotel setup service: profile, rooms, room types, restaurants, slots, inventory, SLA, rules, info base, CSV import.
- llm — Provider-neutral async chat completion adapter (Groq OpenAI-compatible).
- main — FastAPI entrypoint for Tamam.
- migrate_multitenant — Idempotent multi-tenancy migration: python -m app.migrate_multitenant.
- notifications — In-app & Web Push notification queue helpers for staff members.
- payment_adapter — Provider-neutral payment adapter interface and Cashfree Payment Links implementation.
- payment_service — B3 Payment service: Cashfree Payment Links, webhook reconciliation, and refunds.
- platform — Platform-level MongoDB access for hotels, usage, platform_audit, indexes, and login lookups.
- policy — Deterministic policy layer and approval workflow helpers for Tamam.
- public_service — B1 Public hotel page, 3-size WebP gallery, leads inbox, and concierge overview service.
- recovery — Restart-safe background tracking, recovery, and staff simulation engine.
- safety — Safety layer: emergency detection, prompt-injection defense, and PII masking/redaction.
- sandbox — Deterministic synthetic hotel data generator and reset logic for Al Noor Grand Dubai.
- schemas — Pydantic schemas and domain types for Tamam.
- security — Password hashing, JWT token, and stay-access token helpers.
- seed — Idempotent database seed script for platform super_admin.
- seed_sandbox — Idempotent CLI command to reset and seed sandbox hotel data.
- staff_service — Shared staff availability, capacity, shift matching, and deactivation reassignment helpers.
- stay_modification_service — V0 Stay Extension & Early Departure engine (reusing availability, approvals, payments, and checkout).
- table_booking_service — B6 Deterministic Table Booking Engine for hotel restaurants.
- task_service — Shared helpers for task serialization, SLA calculation, and append-only audit logging.
- tenant — Tenant-scoped MongoDB data access layer enforcing hotel_id isolation on every query and write.
- toggle_modules — CLI script to flip hotel module switches on or off without data loss (audited).
- translation — Staff-language task instruction and completion-note translation using MODEL_FAST.
- voice_service — V1 Bolna Voice Gateway: tenant resolution, caller verification, spoken agent pipeline, and link outbox.

## Route inventory by role

GET /health is public. External routes may require a session, capability link or provider credentials.


### auth

- external · `POST /auth/login`
- authenticated · `POST /auth/change-password`
- external · `GET /auth/invite-info`
- external · `POST /auth/accept-invite`
- external · `POST /auth/forgot-password`
- external · `POST /auth/stay-login`
- authenticated · `GET /auth/me`

### guest

- guest · `GET /guest/stay-info`
- guest · `PATCH /guest/pre-arrival`
- guest · `POST /guest/requests`
- guest · `GET /guest/requests`
- guest · `POST /guest/requests/{task_id}/confirm`
- guest · `POST /guest/requests/{task_id}/report-issue`
- guest · `POST /guest/requests/{task_id}/cancel`
- guest · `POST /guest/chat`
- guest · `GET /guest/chat`
- guest · `GET /guest/language`
- guest · `PATCH /guest/language`
- guest · `POST /guest/table-bookings`
- guest · `GET /guest/table-bookings`
- guest · `GET /guest/checkout-summary`
- guest · `POST /guest/checkout`
- guest · `POST /guest/stay-extension`
- guest · `POST /guest/early-departure`
- guest · `POST /guest/callbacks`
- guest · `GET /guest/callbacks/{callback_id}`
- guest · `POST /guest/callbacks/{callback_id}/cancel`

### hotel_setup

- manager · `GET /manager/hotel-setup/checklist`
- manager · `GET /manager/hotel-setup/profile`
- manager · `PUT /manager/hotel-setup/profile`
- manager · `GET /manager/hotel-setup/room-types`
- manager · `POST /manager/hotel-setup/room-types`
- manager · `PUT /manager/hotel-setup/room-types/{room_type_id}`
- manager · `DELETE /manager/hotel-setup/room-types/{room_type_id}`
- manager · `POST /manager/hotel-setup/room-types/{room_type_id}/photos`
- manager · `GET /manager/hotel-setup/room-types/{room_type_id}/photos/{photo_id}`
- manager · `DELETE /manager/hotel-setup/room-types/{room_type_id}/photos/{photo_id}`
- manager · `GET /manager/hotel-setup/rooms`
- manager · `POST /manager/hotel-setup/rooms`
- manager · `POST /manager/hotel-setup/rooms/range`
- manager · `PUT /manager/hotel-setup/rooms/{room_id}`
- manager · `DELETE /manager/hotel-setup/rooms/{room_id}`
- manager · `POST /manager/hotel-setup/rooms/import/preview`
- manager · `POST /manager/hotel-setup/rooms/import/commit`
- manager · `GET /manager/hotel-setup/restaurants`
- manager · `POST /manager/hotel-setup/restaurants`
- manager · `PUT /manager/hotel-setup/restaurants/{restaurant_id}`
- manager · `GET /manager/hotel-setup/restaurants/{restaurant_id}/slots`
- manager · `PATCH /manager/hotel-setup/slots/{slot_id}`
- manager · `GET /manager/hotel-setup/inventory`
- manager · `POST /manager/hotel-setup/inventory`
- manager · `PUT /manager/hotel-setup/inventory/{item_id}`
- manager · `POST /manager/hotel-setup/inventory/{item_id}/restock`
- manager · `POST /manager/hotel-setup/inventory/{item_id}/adjust`
- manager · `POST /manager/hotel-setup/inventory/import/preview`
- manager · `POST /manager/hotel-setup/inventory/import/commit`
- manager · `GET /manager/hotel-setup/departments`
- manager · `PUT /manager/hotel-setup/departments`
- manager · `GET /manager/hotel-setup/approval-rules`
- manager · `PUT /manager/hotel-setup/approval-rules`
- manager · `GET /manager/hotel-setup/info`
- manager · `POST /manager/hotel-setup/info`
- manager · `PUT /manager/hotel-setup/info/{entry_id}`
- manager · `DELETE /manager/hotel-setup/info/{entry_id}`

### manager

- manager · `POST /manager/sandbox/reset`
- manager · `GET /manager/data/summary`
- manager · `GET /manager/data/{collection}`
- manager · `GET /manager/audit`
- manager · `GET /manager/audit/export`
- manager · `GET /manager/approvals`
- manager · `POST /manager/approvals/{approval_id}/approve`
- manager · `POST /manager/approvals/{approval_id}/reject`
- manager · `GET /manager/alerts`
- manager · `POST /manager/alerts/{alert_id}/acknowledge`
- manager · `GET /manager/security`
- manager · `POST /manager/pii/reveal`
- manager · `GET /manager/settings`
- manager · `PATCH /manager/settings`
- manager · `GET /manager/simulation`
- manager · `PATCH /manager/simulation`
- manager · `GET /manager/translations`
- manager · `POST /manager/translations/{translation_id}/rate`
- manager · `GET /manager/analytics`
- manager · `GET /manager/analytics/drilldown`
- manager · `GET /manager/agent-runs`
- manager · `GET /manager/eval/config`
- manager · `POST /manager/eval/run`
- manager · `GET /manager/eval/runs`
- manager · `GET /manager/eval/runs/{run_id}`
- manager · `GET /manager/stay-access`
- manager · `GET /manager/team`
- manager · `POST /manager/team`
- manager · `PATCH /manager/team/capacities`
- manager · `PATCH /manager/team/{staff_id}`
- manager · `POST /manager/team/{staff_id}/deactivate`
- manager · `POST /manager/team/{staff_id}/reactivate`
- manager · `POST /manager/team/{staff_id}/resend-invite`
- manager · `POST /manager/team/{staff_id}/reset-password`
- manager · `GET /manager/eval/runs/{run_id}/progress`
- manager · `PATCH /manager/hotel-location`
- manager · `POST /manager/reservations/{reservation_id}/checkout`
- manager · `GET /manager/voice/calls`
- manager · `GET /manager/voice/settings`
- manager · `PUT /manager/voice/settings`
- manager · `POST /manager/voice/settings/regenerate-token`
- manager · `POST /manager/voice/calls/{call_id}/callback`
- manager · `GET /manager/voice/outbox`
- manager · `POST /manager/voice/outbox/{outbox_id}/mark-sent`

### platform

- super admin · `GET /platform/overview`
- super admin · `GET /platform/hotels`
- super admin · `POST /platform/hotels`
- super admin · `GET /platform/hotels/{hotel_id}`
- super admin · `PATCH /platform/hotels/{hotel_id}`
- super admin · `PUT /platform/hotels/{hotel_id}/modules`
- super admin · `POST /platform/hotels/{hotel_id}/suspend`
- super admin · `POST /platform/hotels/{hotel_id}/reactivate`
- super admin · `POST /platform/hotels/{hotel_id}/managers`
- super admin · `POST /platform/hotels/{hotel_id}/managers/{manager_id}/deactivate`
- super admin · `POST /platform/hotels/{hotel_id}/managers/{manager_id}/reactivate`
- super admin · `POST /platform/hotels/{hotel_id}/managers/{manager_id}/resend-invite`
- super admin · `POST /platform/hotels/{hotel_id}/managers/{manager_id}/reset-password`
- super admin · `POST /platform/hotels/{hotel_id}/support-session`
- super admin · `GET /platform/usage`
- super admin · `GET /platform/audit`
- external · `GET /public/scorecard`
- external · `GET /public/hotels/{slug}/scorecard`

### public

- external · `GET /public/hotels`
- external · `GET /public/hotels/{slug}`
- external · `GET /public/photos/{photo_id}`
- external · `POST /public/hotels/{slug}/leads`
- external · `POST /public/hotels/{slug}/concierge`
- external · `GET /public/hotels/{slug}/availability`
- external · `POST /public/hotels/{slug}/holds`
- external · `GET /public/bookings/{token}`
- external · `POST /public/bookings/{token}/pay`
- external · `GET /public/bookings/{token}/payment-status`
- external · `POST /public/bookings/{token}/email-link`
- external · `GET /public/hotels/{slug}/concierge/session/{session_id}/booking`
- external · `POST /public/bookings/{token}/cancel`
- external · `GET /public/manage/{token}`
- external · `GET /public/manage/{token}/ics`
- external · `POST /public/manage/{token}/resend`
- external · `POST /public/manage/{token}/cancel`
- external · `GET /public/hotels/{slug}/tables/availability`
- external · `POST /public/hotels/{slug}/table-bookings`
- external · `GET /public/table-bookings/{token}`
- external · `POST /public/table-bookings/{token}/cancel`
- external · `GET /public/feedback/{token}`
- external · `POST /public/feedback/{token}`
- external · `POST /public/hotels/{slug}/callbacks`
- external · `GET /public/hotels/{slug}/callbacks/{callback_id}`
- external · `POST /public/hotels/{slug}/callbacks/{callback_id}/cancel`

### public_manager

- manager · `GET /manager/public-page`
- manager · `PUT /manager/public-page`
- manager · `POST /manager/public-page/photos`
- manager · `PUT /manager/public-page/photos/reorder`
- manager · `GET /manager/public-page/photos/{photo_id}`
- manager · `DELETE /manager/public-page/photos/{photo_id}`
- manager · `GET /manager/leads`
- manager · `POST /manager/leads/{lead_id}/reveal`
- manager · `PATCH /manager/leads/{lead_id}`
- manager · `GET /manager/concierge`
- manager · `GET /manager/booking-settings`
- manager · `PUT /manager/booking-settings`
- manager · `GET /manager/bookings`
- manager · `GET /manager/bookings/{booking_id}`
- manager · `POST /manager/bookings/{booking_id}/release`
- manager · `POST /manager/bookings/{booking_id}/cancel`
- manager · `POST /manager/bookings/{booking_id}/resend-confirmation`
- manager · `POST /manager/bookings/{booking_id}/regenerate-links`
- manager · `GET /manager/payment-settings`
- manager · `PUT /manager/payment-settings`
- manager · `GET /manager/payments`
- manager · `POST /manager/payments/{payment_id}/refund`
- manager · `GET /manager/table-bookings`
- manager · `POST /manager/table-bookings/walk-in`
- manager · `POST /manager/table-bookings/{booking_id}/{action}`
- manager · `POST /manager/table-bookings/{booking_id}/move`
- manager · `POST /manager/bookings/{booking_id}/checkout`
- manager · `POST /manager/bookings/{booking_id}/settle-balance`
- manager · `GET /manager/feedback-settings`
- manager · `PUT /manager/feedback-settings`
- manager · `GET /manager/feedback`
- manager · `GET /manager/feedback/{feedback_id}`
- manager · `POST /manager/feedback/{feedback_id}/handle`
- manager · `POST /manager/feedback/{feedback_id}/reveal`

### roles

- guest · `GET /guest/home`
- staff, manager · `GET /staff/tasks`
- staff · `GET /staff/availability`
- staff · `POST /staff/availability`
- staff · `GET /staff/notifications`
- staff · `POST /staff/notifications/{notification_id}/read`
- staff · `POST /staff/push-subscribe`
- manager · `GET /manager/overview`

### tasks

- manager · `POST /tasks`
- staff or manager · `GET /tasks`
- staff or manager · `GET /tasks/{task_id}`
- manager · `POST /tasks/{task_id}/assign`
- staff or manager · `POST /tasks/{task_id}/acknowledge`
- staff or manager · `POST /tasks/{task_id}/complete`
- manager · `POST /tasks/{task_id}/cancel`
- manager · `POST /tasks/{task_id}/reopen`
- staff or manager · `PATCH /tasks/rooms/{room_number}/status`

### voice

- external · `POST /voice/turn/{voice_token}`
- external · `POST /voice/events/{voice_token}`
- external · `POST /voice/turn`
- external · `POST /voice/events`

### webhooks

- external · `POST /webhooks/cashfree`
