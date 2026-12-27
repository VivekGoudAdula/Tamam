"""Route every browser request into a test build or the same in-process ASGI app."""

import os
import re
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from demo_data import login, seed_river
from playwright.async_api import async_playwright, expect
from test_journey import TOWELS, paid, wait_mail

from app.checkout_feedback_service import process_checkout_and_feedback_tick
from app.recovery import run_recovery_tick

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "frontend/node_modules/.tamam-test"
SHOTS = ROOT / "docs/screenshots"
HOST = "http://tamam.test"


@pytest.fixture(scope="session")
def ui_build(tmp_path_factory):
    assert (BUILD / "index.html").exists(), "Run node build-test.mjs in frontend"
    return shutil.copytree(BUILD, tmp_path_factory.mktemp("ui") / "build")


@pytest.mark.asyncio
async def test_ui(lab, scripted, iteration, ui_build):
    review = os.getenv("TAMAM_REVIEW") == "1"
    if not review:
        SHOTS.mkdir(exist_ok=True)
    errors = []

    async def dispatch(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "tamam.test":
            await route.abort()
        elif url.path.startswith("/api/"):
            headers = {
                k: v for k, v in req.headers.items() if k in {"authorization", "content-type"}
            }
            path = url.path[4:] + ("?" + url.query if url.query else "")
            res = await lab.api.request(
                req.method, path, headers=headers, content=req.post_data_buffer
            )
            if res.status_code >= 400:
                errors.append((url.path.split("/")[2], res.status_code))
            await route.fulfill(
                status=res.status_code,
                body=res.content,
                content_type=res.headers.get("content-type", "application/json"),
            )
        else:
            file = (ui_build / url.path.lstrip("/")).resolve()
            assert file.is_relative_to(ui_build.resolve())
            await route.fulfill(path=file if file.is_file() else ui_build / "index.html")

    async with async_playwright() as p:
        demo = review or os.getenv("TAMAM_DEMO") == "1"
        browser = await p.chromium.launch(
            channel=os.getenv("TAMAM_BROWSER") or None,
            headless=not demo,
            slow_mo=350 if demo else 0,
        )

        async def page_for(path, headers=None, mobile=False):
            page = await browser.new_page(
                viewport={"width": 390, "height": 844}
                if mobile
                else {"width": 1440, "height": 960},
                service_workers="block",
                timezone_id="Europe/London",
            )
            await page.clock.install(time=datetime.now(UTC))
            page.set_default_timeout(10000)
            await page.route("**/*", dispatch)
            if headers:
                token = headers["Authorization"].split()[1]
                await page.add_init_script(f"localStorage.setItem('tamam_access_token', '{token}')")
            await page.goto(HOST + path)
            return page

        async def shot(page, name, text):
            await expect(page.locator("body")).to_contain_text(text, timeout=15000)
            if review:
                return
            await page.evaluate("document.fonts.ready")
            if demo and not review:
                await page.bring_to_front()
                await page.wait_for_timeout(7000)
            # Publish complete captures without truncating the previous run's file.
            with tempfile.TemporaryDirectory(dir=SHOTS) as folder:
                capture = Path(folder) / (name + ".png")
                await page.screenshot(path=capture, animations="disabled")
                capture.replace(SHOTS / capture.name)

        async def countdown(token):
            page = await page_for("/bookings/" + token)
            await expect(page.locator("body")).to_contain_text("Room held for you")
            counter = page.get_by_text(re.compile(r"^\d{2}:\d{2}$"))
            initial = await counter.inner_text()
            await expect(counter).not_to_have_text(initial)
            await shot(page, "00-hold", "Room held for you")
            await page.close()

        await seed_river(lab)
        manage, stay = await paid(lab, before_payment=countdown)
        public = await page_for("/h/river")
        await shot(public, "01-hotel", "River House")
        await public.goto(HOST + "/b/" + manage)
        await shot(public, "02-manage", "River House")
        guest = await page_for("/s/" + stay, mobile=True)
        await guest.get_by_text("My stay", exact=True).click()
        await shot(guest, "03-prearrival", "Garden")
        await guest.close()
        lab.clock.shift(timedelta(days=4))
        await lab.db["reservations"].update_one({}, {"$set": {"status": "in_house"}})
        guest = await page_for("/s/" + stay, mobile=True)
        async def send_chat(message):
            await guest.locator("textarea[placeholder^=Message]").fill(message)
            async with guest.expect_response(
                lambda response: response.url.endswith("/guest/chat")
                and response.request.method == "POST",
                timeout=30000,
            ) as sent:
                await guest.get_by_label("Send message").click()
            assert (await sent.value).ok

        await send_chat(TOWELS)
        await shot(guest, "04-guest", "Please check your request.")
        await expect(guest.get_by_text(TOWELS, exact=True)).to_have_count(1)
        await run_recovery_tick(lab.db)
        await lab.db["staff"].update_one({"name": "Mira"}, {"$set": {"shift_toggle": "started"}})
        staff = await login(lab, "mira")
        await run_recovery_tick(lab.db)
        worker = await page_for("/staff", staff)
        await shot(worker, "05-staff", "Acknowledge")
        await worker.get_by_text("Acknowledge", exact=True).click()
        await worker.get_by_text("Undo", exact=True).click()
        await expect(worker.get_by_text("Acknowledge", exact=True)).to_be_visible()
        manager = await page_for("/manager", await login(lab, "robin"))
        await manager.get_by_text("Overview", exact=True).first.click()
        await expect(manager.locator("body")).to_contain_text("Open now")
        await shot(manager, "06-manager", "Asia/Kolkata")
        await manager.get_by_text("Task board", exact=True).click()
        await shot(manager, "07-board", "Deliver 2 towels")
        if review:
            # Keep Playwright's event loop running while the reviewer uses the
            # isolated, already authenticated guest, staff and manager contexts.
            import asyncio

            print("Explore the four windows. Press Enter in this terminal to exit.", flush=True)
            try:
                await asyncio.to_thread(input)
            finally:
                await browser.close()
            return
        assert (await lab.raw.hotels.find_one({}))["timezone"] == "Asia/Kolkata"
        for label, suffix in (("Acknowledge", "/acknowledge"), ("Done", "/complete")):
            if label == "Done":
                await worker.get_by_placeholder("Optional completion note (any language)").fill(
                    "2 तौलिए दिए"
                )
            async with worker.expect_response(
                lambda r, suffix=suffix: r.url.endswith(suffix), timeout=15000
            ) as saved:
                await worker.get_by_text(label, exact=True).click()
            assert (await saved.value).ok
        await guest.get_by_text("Requests", exact=True).click()
        await guest.get_by_role("button", name="completed", exact=True).click()
        async with guest.expect_response(lambda r: r.url.endswith("/confirm")) as verified:
            await guest.get_by_text("Yes, resolved", exact=True).click(timeout=12000)
        assert (await verified.value).ok
        await guest.get_by_text("Concierge", exact=True).click()
        await send_chat("Check out now")
        await shot(guest, "08-checkout", "Confirm check out")
        await guest.get_by_text("Confirm check out", exact=True).click()
        await shot(guest, "09-receipt", "Thank you for staying!")
        await worker.close()
        await manager.close()
        lab.clock.shift(timedelta(hours=3))
        await process_checkout_and_feedback_tick(lab.db, lab.hotel)
        await wait_mail(lab, "/f/")
        await guest.get_by_text("Share your feedback").click()
        await guest.get_by_label("Overall rating *: 2", exact=True).click()
        await guest.get_by_role("checkbox").check()
        await guest.locator("textarea").fill("Traffic noise. alex@example.com")
        await guest.get_by_text("Submit feedback", exact=True).click()
        await shot(guest, "10-feedback", "Thank you for your feedback")
        assert await lab.db["tasks"].find_one({"source": "feedback"})
        assert await lab.db["audit_events"].find_one({"action": "task.confirmed"})
        assert not errors
        await browser.close()
