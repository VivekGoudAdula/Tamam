# Tamam

Tamam turns a hotel guest's message into work that the hotel can track. It routes requests to staff, watches for delays and asks the guest whether the job was actually done.

[Explore the public hotel directory](https://tamam-ops.vercel.app/hotels) · [Run the local walkthrough](#run-the-local-walkthrough) · [Architecture](#architecture) · [Page guide](#page-guide) · [Verification](#verification)

The public directory is for browsing. Use the isolated walkthrough for role access and any actions that change bookings, tasks or payments.

![Tamam home page](docs/screenshots/home.png)

## The operational problem

A guest asks reception for towels. Reception messages housekeeping. The shift changes. The next person to notice the missing delivery may be the guest.

In a project survey of 49 hotel workers recruited via LinkedIn, X and personal contacts, 40 reported a delayed or missed request or repeated follow-up in the previous seven days. Twenty-six encountered it at least twice. Thirty-three selected extra staff follow-up time as a consequence of late work. These self-reports describe the sample. They do not measure savings or establish a market-wide rate.

Tamam keeps staff completion separate from guest confirmation. A guest who still needs help can reopen the original request. An unanswered verification can expire as unconfirmed. The manager can distinguish all three outcomes.

## Walk through a stay

| Guest asks | Staff handles the task | Guest verifies delivery |
|---|---|---|
| ![Two towels requested in room 401](docs/screenshots/04-guest.png) | ![Housekeeping receives the instruction in Hindi](docs/screenshots/05-staff.png) | ![Guest can confirm or reopen the task](docs/screenshots/verify.png) |

1. **Discovery.** A visitor searches dates and party size on a published property page. The public concierge can compare inventory. The guest chooses whether to hold a room.
2. **Booking.** The server checks capacity, dates and availability. Payment links use the Cashfree adapter. A verified payment event drives confirmation. The guest receives a booking link and a separate stay link.
3. **Before arrival.** A reservation scopes preferences, arrival information and guest access. The automated demonstration advances the stay into its in-house state to simulate arrival.
4. **In house.** The stay assistant can handle a message with multiple requests, check stock, inspect open work and propose dining or stay changes. Some outcomes are proposals. A table card still requires the guest to reserve it.
5. **Operations.** The worker assigns available staff by department, capacity, workload and language. The staff view supports acknowledgment, undo, completion notes and translation. Managers review exceptions, alerts, recorded tool calls, security events and operational metrics.
6. **Departure.** A guest confirms checkout. The hotel can track turnover and collect feedback. Low ratings create work for follow-up.

### What happens when nobody answers?

These two captures show the same synthetic task at River House. Noor missed the acknowledgement deadline. In the controlled-clock test, the worker recorded a reminder, checked availability and reassigned the task to Mira.

| Initial assignment | After the missed deadline |
|---|---|
| ![Noor assigned](docs/screenshots/before.png) | ![Mira reassigned](docs/screenshots/after.png) |

The worker checks the acknowledgement deadline, reminds the assignee and evaluates reassignment at 1.5 times the acknowledgement interval. It escalates if no replacement is available or the reassignment limit is reached. Acknowledged but unfinished work has a separate deadline. Urgent tasks can exceed normal capacity and notify a supervisor. See [recovery](backend/app/recovery.py) and [controlled-clock tests](backend/tests/test_recovery.py).

![River House operations overview with task counts and department breakdown](docs/screenshots/06-manager.png)

## Page guide

Expand a section and select a screenshot to inspect it at full size. The views use synthetic data from separate runs, so dates and queue counts can differ.

<details>
<summary><strong>Find a hotel and book a room</strong></summary>

Start at `/` or browse published properties at `/hotels`. The property slug selects the hotel. Review the dates, guest count and rate before starting a hold.

| Published hotels | Property and room search |
|---|---|
| [![Published hotels](docs/screenshots/directory.png)](docs/screenshots/directory.png) | [![Property and room search](docs/screenshots/01-hotel.png)](docs/screenshots/01-hotel.png) |

| Time-limited hold | Manage a confirmed booking |
|---|---|
| [![Time-limited hold](docs/screenshots/00-hold.png)](docs/screenshots/00-hold.png) | [![Manage a confirmed booking](docs/screenshots/02-manage.png)](docs/screenshots/02-manage.png) |

| Dining reservation |
|---|
| [![Dining reservation](docs/screenshots/table.png)](docs/screenshots/table.png) |

</details>

<details>
<summary><strong>Sign in or join the hotel</strong></summary>

Guests can use the booking code and last name or open their private stay link. Staff and managers use the team sign-in. An invited team member sets a password through a single-use link.

| Guest access | Staff and manager sign-in |
|---|---|
| [![Guest access](docs/screenshots/login.png)](docs/screenshots/login.png) | [![Staff and manager sign-in](docs/screenshots/staff-login.png)](docs/screenshots/staff-login.png) |

| Hotel-specific login | Accept an invitation |
|---|---|
| [![Hotel-specific login](docs/screenshots/property-login.png)](docs/screenshots/property-login.png) | [![Accept an invitation](docs/screenshots/invite.png)](docs/screenshots/invite.png) |

</details>

<details>
<summary><strong>Follow a stay through checkout</strong></summary>

The stay link opens the appropriate view for the reservation. After arrival the concierge and Requests tab share the same stay. At departure, check the details on the checkout card before confirming.

| Pre-arrival details | In-house concierge |
|---|---|
| [![Pre-arrival details](docs/screenshots/03-prearrival.png)](docs/screenshots/03-prearrival.png) | [![In-house concierge](docs/screenshots/04-guest.png)](docs/screenshots/04-guest.png) |

| Resolve or reopen | Checkout card |
|---|---|
| [![Resolve or reopen](docs/screenshots/verify.png)](docs/screenshots/verify.png) | [![Checkout card](docs/screenshots/08-checkout.png)](docs/screenshots/08-checkout.png) |

| Departure confirmation | Submitted feedback |
|---|---|
| [![Departure confirmation](docs/screenshots/09-receipt.png)](docs/screenshots/09-receipt.png) | [![Submitted feedback](docs/screenshots/10-feedback.png)](docs/screenshots/10-feedback.png) |

</details>

<details>
<summary><strong>Work a shift</strong></summary>

Staff open their own queue at `/staff`. Managers use `/manager` to find the assignee and deadline, inspect open work, review decisions and respond to alerts. Empty queues below are from a fresh property.

| Staff queue | Manager overview |
|---|---|
| [![Staff queue](docs/screenshots/05-staff.png)](docs/screenshots/05-staff.png) | [![Manager overview](docs/screenshots/06-manager.png)](docs/screenshots/06-manager.png) |

| Task board | Stay access |
|---|---|
| [![Task board](docs/screenshots/07-board.png)](docs/screenshots/07-board.png) | [![Stay access](docs/screenshots/manager-stay-access.png)](docs/screenshots/manager-stay-access.png) |

| Approvals | Emergency alerts |
|---|---|
| [![Approvals](docs/screenshots/manager-approvals.png)](docs/screenshots/manager-approvals.png) | [![Emergency alerts](docs/screenshots/manager-emergency-alerts.png)](docs/screenshots/manager-emergency-alerts.png) |

| Team | Hotel setup |
|---|---|
| [![Team](docs/screenshots/manager-team.png)](docs/screenshots/manager-team.png) | [![Hotel setup](docs/screenshots/manager-hotel-setup.png)](docs/screenshots/manager-hotel-setup.png) |

</details>

<details>
<summary><strong>Manage bookings and guest enquiries</strong></summary>

The manager controls the public profile and availability rules. The payment view tracks transactions separately from payment configuration. Visible sections depend on the modules enabled for the property.

| Public page | Bookings |
|---|---|
| [![Public page](docs/screenshots/manager-public-page.png)](docs/screenshots/manager-public-page.png) | [![Bookings](docs/screenshots/manager-bookings.png)](docs/screenshots/manager-bookings.png) |

| Booking settings | Payments |
|---|---|
| [![Booking settings](docs/screenshots/manager-booking-settings.png)](docs/screenshots/manager-booking-settings.png) | [![Payments](docs/screenshots/manager-payments.png)](docs/screenshots/manager-payments.png) |

| Payment settings | Restaurants |
|---|---|
| [![Payment settings](docs/screenshots/manager-payment-settings.png)](docs/screenshots/manager-payment-settings.png) | [![Restaurants](docs/screenshots/manager-restaurants.png)](docs/screenshots/manager-restaurants.png) |

| Leads inbox | Concierge |
|---|---|
| [![Leads inbox](docs/screenshots/manager-leads-inbox.png)](docs/screenshots/manager-leads-inbox.png) | [![Concierge](docs/screenshots/manager-concierge.png)](docs/screenshots/manager-concierge.png) |

</details>

<details>
<summary><strong>Review activity and administer properties</strong></summary>

Use the audit trail to reconstruct a change. Review scorecard scenarios separately from day-to-day operations. The ROI calculator depends on input assumptions. Platform administration at `/platform` requires a super administrator.

| Audit trail | Scorecard |
|---|---|
| [![Audit trail](docs/screenshots/manager-audit-trail.png)](docs/screenshots/manager-audit-trail.png) | [![Scorecard](docs/screenshots/manager-scorecard.png)](docs/screenshots/manager-scorecard.png) |

| ROI assumptions | Platform console |
|---|---|
| [![ROI assumptions](docs/screenshots/manager-roi.png)](docs/screenshots/manager-roi.png) | [![Platform console](docs/screenshots/platform.png)](docs/screenshots/platform.png) |

[![Hotel administration](docs/screenshots/platform-hotels.png)](docs/screenshots/platform-hotels.png)

</details>

### Routes and access

| Entry point | Who can open it | Scope |
|---|---|---|
| `/`, `/hotels`, `/h/:slug` | Visitor | Landing page, directory and public hotel profile |
| `/bookings/:token`, `/b/:token` | Booking link holder | A single booking and its available actions |
| `/t/:token`, `/f/:token` | Link holder | One table reservation or feedback invitation |
| `/login`, `/h/:slug/login` | Guest or team member | General or hotel-specific sign-in |
| `/accept-invite`, `/invite/:token` | Invited user | Password setup or reset |
| `/s/:token`, `/guest` | Stay link holder or authenticated guest | Reservation and stay requests |
| `/staff`, `/manager` | Assigned hotel role | Staff queue or hotel management |
| `/platform` | Super administrator | Property administration |

Treat booking, invitation and stay links as private. Never paste a working token into an issue, screenshot or shared log. The [React routes](frontend/src/App.tsx) control navigation. The [API routes](backend/app/routes) enforce access independently.

## Architecture

```mermaid
flowchart TD
    Web["React and TypeScript"] --> API["FastAPI route, role and hotel context"]
    API -->|Public slug| Public["Public concierge / up to 5 rounds"]
    API -->|Reservation| Filter{"Emergency or injection?"}
    Filter -->|Emergency| Alert["Urgent task and alert"]
    Filter -->|Injection| Block["Refusal and security event"]
    Filter -->|Clear| Stay["Stay agent / up to 8 rounds"]
    Stay --> Model["Model adapter / Groq"]
    Public --> Model
    Model -->|Tool request| Policy{"Allowed tool, arguments and policy"}
    Policy -->|Restricted| Approval["Manager review"]
    Policy -->|Proposal| Click["Guest decision"]
    Policy -->|Allowed| Tools["Inventory, tasks, dining and booking services"]
    Tools -->|Tool result for next decision| Model
    Click --> Tools
    Approval --> Tools
    Tools --> DB[("MongoDB / hotel scope")]
    Alert --> DB
    Block --> DB
    DB --> Worker["Deadline and assignment worker"]
    Worker --> Staff["Staff / acknowledge and complete"]
    Worker --> Manager["Manager alerts and escalation"]
    Staff --> Verify{"Guest outcome"}
    Verify -->|Reopen| Worker
    Verify -->|Confirmed or unconfirmed| DB
    DB --> History["Task history, agent runs and audit events"]
    Tools -->|Payment link| Pay["Cashfree sandbox"]
    Pay -->|Signed event| API
    Tools --> Email["SMTP"]
```

### What the model controls

The [public concierge](backend/app/concierge_agent.py) and [stay assistant](backend/app/agent.py) have different tool sets. They are bounded tool-calling loops. The model chooses a response, clarification or tool call. The server executes tools sequentially and returns the result for another decision. The assistants do not autonomously delegate to each other.

The [adapter](backend/app/llm.py) calls Groq's OpenAI-compatible endpoint with automatic tool choice and parallel tool calls disabled. Defaults are OpenAI gpt-oss-120b and gpt-oss-20b. A request has a 25-second timeout, with at most two adapter retries for selected failures. Agent-level correction and retry paths can extend total latency. Provider quotas remain a practical constraint.

| Recorded example | Observed tool sequence | Saved result |
|---|---|---|
| Towels | Open requests, stock, create task | Housekeeping |
| Blocked drain | Open requests, room status, create task | Engineering |
| Supplies, cleaning and bathroom leak | Open work, inventory, room checks and three task calls | Two housekeeping tasks and one engineering task |

### State, permissions and failure handling

- **Identity.** Hotel staff and managers use authenticated roles. Guest access is tied to the stay. Public pages use a property slug. Platform administration has separate privileges. Review [tenant scoping](backend/app/tenant.py) and [access tests](backend/tests/test_access.py) before adding routes.
- **Memory.** Conversation history, open work and pending booking details carry context across messages. MongoDB persists reservations, tasks, approvals and agent runs. This is application state. No online model training occurs.
- **Safety.** Emergency patterns trigger a direct escalation path. Detected injection attempts produce a refusal and security event before model invocation. Server policy can block a tool and request approval. Manager approval and payment verification are separate events.
- **Receipts.** Recognized dispatch claims without a write trigger correction. When only some work was saved, the reply can list recorded tasks and pending approval rather than repeat the entire claim. Detection is heuristic and incomplete, particularly across languages. Check task records when evaluating a response.
- **Failure.** A provider outage can lead to clarification, manager review or a deduplicated front-desk fallback. Guest-facing prose is insufficient proof of a write. Inspect the saved task, audit trail and tool results together.
- **Observability.** Agent runs include model, tool calls, latency, errors and task references. Treat logs and traces as sensitive. PII masking is best effort. Audit events record transitions. No cryptographic signing or tamper-proof storage is claimed.
- **Scale.** FastAPI starts background recovery in the application process. Before horizontal rollout, validate worker coordination, idempotency, index performance, distributed rate limits and per-property quotas under load. Current functional tests are not load tests.

## Run the local walkthrough

Use a disposable checkout with Python 3.12 or 3.13, Node.js 22, npm and MongoDB Community Server. Put the `mongod` executable on PATH. The test fixture launches its own loopback process on an ephemeral port. It never needs your normal database URI.

```sh
python -m venv backend/.venv
# macOS or Linux
. backend/.venv/bin/activate
# Windows PowerShell instead
# .\\backend\\.venv\\Scripts\\Activate.ps1
python -m pip install -r backend/requirements-test.txt
python -m playwright install chromium
python scripts/demo_walkthrough
```

The final command builds the test frontend and opens isolated browser windows. Allow the automated setup to reach the task board. Switch windows to explore Alex's stay, Mira's staff queue, Robin's manager board and the booking page. No shared password is required. The role sessions are temporary. Keep the terminal open, then press Enter there to end the session.

Try acknowledging the towel task as Mira, adding a note and completing it. Return to Alex's Requests tab and look under Completed. Confirm or report a problem. Reopen the manager board to inspect the status. The fixture uses a simulated clock, mock payment and email, and a scripted model with known prompts such as `Please bring 2 towels`. It is intended for workflow inspection, not unrestricted live AI conversation. Set `TAMAM_BROWSER=chrome` to use installed Chrome instead of bundled Chromium.

## Run the application with your own local configuration

From the repository root with the virtual environment active, use separate backend and frontend terminals. Create a new local configuration only if one does not already exist. Keep real credentials outside Git.

```sh
cd backend
python -m pip install -r requirements.txt
# Create .env using .env.example as a reference and the settings below.
python -m app.seed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`app.seed` provisions or updates the platform administrator. Use a new development database. Sign in with your local administrator and provision a property, manager, inventory and staff before attempting a stay. The seed command does not create the walkthrough accounts.

```sh
cd frontend
npm ci
npm run dev
```

Open [the local frontend](http://localhost:5173) and [API health](http://127.0.0.1:8000/health). Configure `VITE_API_URL` to point to the API origin, without an extra path prefix for a direct Uvicorn server.

| Configuration | Purpose |
|---|---|
| MONGODB_URI, DB_NAME | Use a local instance and a dedicated development database such as tamam_local_dev. |
| JWT_SECRET, JWT_EXPIRE_HOURS | Set a random private signing secret and session lifetime. |
| SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD | Local bootstrap identity for app.seed. |
| FRONTEND_ORIGIN, APP_BASE_URL | Allowed browser origin and base for links. Use http://localhost:5173 for development. |
| GROQ_API_KEY, MODEL_ORCHESTRATOR, MODEL_FAST | Live inference only. The walkthrough requires no external key. |
| DEMO_LOGIN_ENABLED, EVAL_ENABLED | Leave disabled on shared deployments unless deliberately configured. |
| CASHFREE_ENV, CASHFREE_APP_ID, CASHFREE_SECRET_KEY | Keep sandbox mode and test credentials for integration work. |
| SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM | Use a development email sink for testing. |
| VOICE_ENABLED | Set false unless explicitly configuring optional Bolna voice. Leave SMS and calling credentials unset for local tests. |

See [settings](backend/app/config.py) for the full list. Configure public-page publishing and booking, dining, feedback and concierge modules per property.

## Verification

From the root with the test dependencies installed, build the isolated frontend before running the complete suite.

```sh
(cd frontend && npm ci && node build-test.mjs)
cd backend
python -m pytest -q
python -m pytest -q tests/test_journey.py tests/test_ui.py --journey-runs=5
python -m pytest -q tests/test_recovery.py tests/test_access.py tests/test_scorecard.py
```

The UI suite writes screenshots to `docs/screenshots`. Offline tests disable application dotenv loading, use a fresh `tamam_e2e_*` database, block external HTTP and capture mail. The optional smoke test requires an explicitly supplied test key. The separate [live evaluator](backend/tests/live_scorecard.py) is opt-in, consumes provider quota and keeps local checkpoints under the virtual environment. Never publish raw checkpoints.

| Evidence | Scope |
|---|---|
| Browser and API journey | Five consecutive repetitions passed in a prior synthetic run. |
| Offline scorecard | 83 included cases passed. Another 50 require live evaluation. |
| Scenario evaluation | 109 of 133 passed on the first run. After targeted retests, 121 of 133 passed using the latest result for each case across builds. |
| Provider split | 88 of 100 cases with recorded Groq requests passed. All 33 without a provider request passed. |
| Remaining work | Twelve cases still need verification, including two safety flags on extension proposals in Arabic and Hindi. Local regression tests cover these flags. A live retest is outstanding. |

The table describes recorded results across revisions. It is not a fresh full-suite result for the current commit. Provider pacing and retries affect timings.

No measured reduction in costs, service time or staffing is claimed. A useful next step is a supervised pilot comparing repeat contacts, staff coordination minutes and guest-confirmed delivery within an agreed window across comparable shifts.

## Troubleshooting

| Symptom | What to check |
|---|---|
| No hotels appear | Check the API URL, property status and publication settings. A newly seeded platform account has no published properties by default. |
| Browser cannot launch | Install Playwright Chromium in the active environment or select installed Chrome with `TAMAM_BROWSER=chrome`. |
| Walkthrough cannot start MongoDB | Confirm `mongod --version` works in the same terminal. A client shell alone cannot start the isolated database. |
| A proposal appears without a reservation | Check whether the guest clicked the action and whether the server accepted it. Inspect payment status separately. |
| A task stays queued | Check department membership, shift, break status and active workload. Review the assignment history before changing capacity. |
| A message claims success but no work appears | Compare the tool result with the saved task, approval or booking. Preserve a redacted trace for diagnosis. |

## Implementation and credits

The frontend uses React, TypeScript, React Router, Tailwind CSS, Vite, Lucide, Recharts, qrcode.react and Fontsource. Backend dependencies include FastAPI, Uvicorn, Pydantic, PyMongo, HTTPX, PyJWT, bcrypt and Pillow. Providers include Groq serving OpenAI models, Cashfree, SMTP and optional Bolna. Test infrastructure uses pytest, Playwright and time-machine. AI-assisted development and generated hotel artwork were used. River House is fictional. Screenshots show synthetic records.
