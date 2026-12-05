# Tamam

Hotel guest-request AI agent (Phase 1: foundation, login, and roles).

## Local Setup & Run

### 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and set `MONGODB_URI`, `JWT_SECRET`, and `SEED_PASSWORD`.

Seed the demo users and sandbox hotel data (both safe to re-run):

```powershell
python -m app.seed
python -m app.seed_sandbox
```

Start the backend (Terminal 1):

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

```powershell
cd frontend
Copy-Item .env.example .env
npm install
```

Start the frontend (Terminal 2):

```powershell
npm run dev
```

- Frontend: `http://localhost:5173`
- Backend: `http://localhost:8000` (`GET /health`)

### Demo Logins

All 4 accounts use the password configured in `SEED_PASSWORD`:

- Guest: `guest@tamam.hotel`
- Staff (housekeeping): `housekeeping@tamam.hotel`
- Staff (engineering): `engineering@tamam.hotel`
- Manager: `manager@tamam.hotel`

## Environment Variables

### `backend/.env`

| Variable | Description |
| --- | --- |
| `MONGODB_URI` | MongoDB Atlas connection string |
| `DB_NAME` | Database name (default: `marhaba_ops`) |
| `FRONTEND_ORIGIN` | Allowed CORS origin (e.g. `http://localhost:5173`) |
| `JWT_SECRET` | Required secret key used to sign 8-hour JWTs |
| `SEED_PASSWORD` | Password applied when running `python -m app.seed` |
| `GROQ_API_KEY` | Placeholder for future AI phases (unused) |

### `frontend/.env`

| Variable | Description |
| --- | --- |
| `VITE_API_URL` | Backend base URL (e.g. `http://localhost:8000`) |
