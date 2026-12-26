"""Standalone pytest process only. Never load application dotenv files."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from bson import ObjectId

from app.config import Settings, get_settings

demo_base = os.environ.get("APP_BASE_URL")
for key in tuple(os.environ):
    if key.lower() in Settings.model_fields:
        del os.environ[key]
Settings.model_config["env_file"] = None
cfg = get_settings()
if demo_base:
    os.environ["APP_BASE_URL"] = demo_base
cfg.jwt_secret = secrets.token_hex(32)
cfg.cashfree_secret_key = secrets.token_hex(32)
cfg.cashfree_app_id = "test"
cfg.voice_enabled = False
cfg.smtp_host = "sink.invalid"
cfg.seed_password = secrets.token_hex(16)
cfg.db_name = "tamam_e2e_" + secrets.token_hex(6)

from app.db import db_manager  # noqa: E402
from app.main import app  # noqa: E402
from app.payment_adapter import CashfreePaymentAdapter  # noqa: E402
from app.platform import ensure_all_indexes  # noqa: E402
from app.public_service import _RATE_WINDOWS  # noqa: E402
from app.tenant import tenant_db  # noqa: E402


@pytest.fixture(scope="session")
def mongo(tmp_path_factory, pytestconfig):
    binary = shutil.which("mongod") or str(Path(sys.prefix) / "mongod.exe")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if pytestconfig.getoption("--river-state"):
        path = Path(__file__).resolve().parents[1] / ".venv" / "river-demo"
        path.mkdir(parents=True, exist_ok=True)
        cfg.db_name = "tamam_e2e_river"
    else:
        path = tmp_path_factory.mktemp("mongo")
    proc = subprocess.Popen(
        [
            binary,
            "--bind_ip",
            "127.0.0.1",
            "--port",
            str(port),
            "--dbpath",
            str(path),
            "--logpath",
            str(path / "mongodb.log"),
        ]
    )
    try:
        for _ in range(150):
            assert proc.poll() is None
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        else:
            pytest.fail("Local mongod did not start")
        yield f"mongodb://127.0.0.1:{port}/?directConnection=true"
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)


@pytest_asyncio.fixture
async def lab(mongo, monkeypatch, caplog, time_machine, pytestconfig):
    from datetime import UTC, datetime

    time_machine.move_to(datetime.now(UTC), tick=True)
    assert cfg.db_name.startswith("tamam_e2e_") and mongo.startswith("mongodb://127.0.0.1:")
    from app.routes.auth import _code_attempts, _ip_attempts

    _ip_attempts.clear()
    _code_attempts.clear()
    _RATE_WINDOWS.clear()
    db_manager.__init__(mongo, cfg.db_name)
    db_manager.connect()
    raw = db_manager.get_database()
    mail, links, refunds = [], {}, []

    def sink(*args, **kwargs):
        mail.append(args)

    async def create(self, **kw):
        link = dict(kw, link_url="https://sandbox.invalid/pay", link_status="ACTIVE")
        links[kw["link_id"]] = link
        return link

    async def status(self, link_id):
        return links[link_id]

    async def refund(self, **kw):
        refunds.append(kw)
        return {"refund_status": "SUCCESS", "refund_id": kw["refund_id"]}

    async def offline(*args, **kwargs):
        pytest.fail("Unexpected external HTTP request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline)
    monkeypatch.setattr("app.email_service._send_smtp_sync", sink)
    monkeypatch.setattr(CashfreePaymentAdapter, "create_link", create)
    monkeypatch.setattr(CashfreePaymentAdapter, "get_status", status)
    monkeypatch.setattr(CashfreePaymentAdapter, "refund", refund)
    try:
        check = pytestconfig.getoption("--river-state") == "check"
        if check:
            pass
        elif "hotels" not in await raw.list_collection_names():
            await ensure_all_indexes(raw)
        else:
            for name in await raw.list_collection_names():
                await raw[name].delete_many({})
        hotel = dict(
            _id=ObjectId(),
            name="River House",
            slug="river",
            status="active",
            country="India",
            city="Mumbai",
            timezone="Asia/Kolkata",
            currency="INR",
            modules=dict(booking=True, tables=True, feedback=True, leads_concierge=True),
        )
        if check:
            hotel = await raw.hotels.find_one({"slug": "river"}) or {}
        else:
            await raw.hotels.insert_one(hotel)
        db = tenant_db(raw, str(hotel.get("_id", "missing")))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            yield SimpleNamespace(
                clock=time_machine,
                db=db,
                api=api,
                raw=raw,
                hotel=hotel,
                mail=mail,
                links=links,
                refunds=refunds,
                cfg=cfg,
            )
        for value in (cfg.jwt_secret, cfg.cashfree_secret_key, cfg.seed_password):
            assert value not in caplog.text
    finally:
        await db_manager.close()


@pytest.fixture
def scripted(lab, monkeypatch):
    from provider import Script

    script = Script()
    monkeypatch.setattr(cfg, "groq_api_key", secrets.token_hex(16))

    async def transport(self, request):
        return await script.respond(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", transport)
    return script


def pytest_addoption(parser):
    parser.addoption("--river-state", choices=["reset", "check"])
    parser.addoption("--journey-runs", type=int, default=1)


def pytest_generate_tests(metafunc):
    if metafunc.function.__name__ in {"test_primary", "test_ui"}:
        count = metafunc.config.getoption("--journey-runs")
        metafunc.parametrize("iteration", range(1, count + 1))
