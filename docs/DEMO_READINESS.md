# River House readiness

Run from the repository root. Install [test prerequisites](E2E_REPORT.md#reproduce) first. Use the Python environment with pytest and the local mongod binary. In PowerShell use these commands.

```powershell
backend/.venv/Scripts/python.exe scripts/demo_reset
$env:APP_BASE_URL = "http://localhost:5173"
backend/.venv/Scripts/python.exe scripts/demo_readiness
```

The reset recreates only the local rehearsal data in `backend/.venv/river-demo`, database `tamam_e2e_river`. It starts its own loopback mongod, selects no user-provided database or cluster, clears this fixture and seeds the scenario in [DEMO_SCRIPT.md](DEMO_SCRIPT.md). It verifies Robin and Mira via login and /auth/me. Run again to start over. Do not run these commands concurrently against the same fixture.

The second command checks the saved state. Green means the check succeeded. Red means it failed. Any red check returns a nonzero exit status. The command starts the local database just for the check and drives FastAPI in process. It does not test an already deployed server. The heads-up about renaming a MongoDB log on Windows is normal.

- APP_BASE_URL can be supplied in the current shell. Otherwise it must be present in backend/.env. Use the origin of the local frontend. No env file edits are needed.
- Other config checks are presence tests against backend/.env. They print names only. Payment mode must explicitly be sandbox. The script never uses MONGODB_URI or DB_NAME from that file.
- SMTP opens a connection for the greeting, or negotiates TLS on 465. Cashfree uses a TLS handshake on sandbox.cashfree.com. Neither check authenticates, sends a message or starts a payment. These checks require network access. A green result says nothing about sender approval, payment credentials or webhook delivery.
- The hotel has five staff accounts with morning shift records on arrival day. Mira starts off shift for the queue demonstration. The checker verifies account linkage, languages and shift data. It also checks publication, modules, room and readable GridFS preview, availability of dining seats and hotel information. The preview uses the repository's existing landing image as synthetic demo content.
- The [walkthrough](DEMO_SCRIPT.md) uses the same seed in a fresh isolated database. Login passwords are random per rehearsal and never printed. The persistent reset and browser test do not share sessions or access tokens. Run the reset if dates have gone stale or a fixture check fails.
