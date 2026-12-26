# River House in three minutes

Use the [screenshots](screenshots/) in the order below for an exactly timed presentation. Advance at the start of each interval. The clicks describe the actual Playwright run. The harness performs API steps automatically, including payment simulation. No provider account, inbox, password or permanent stay link is required.

## Cast and setup

- River House, Mumbai, Asia/Kolkata, INR. One clean Garden room, 401. Two adults for two nights at INR 1,200 per night. Arrival is four days after the run's UTC date. Departure is six days after that UTC date.
- Guest Alex Vale, alex@example.com, 5550100000. Special request “Quiet room”. Consent checked. Use the generated stay link.
- Mira, mira@example.com, housekeeping, shift started, Hindi and English. Robin, robin@example.com, manager. Both accounts use /auth/login and /auth/me with a generated rehearsal password. Mira has a morning shift and starts off shift. Robin has manager access. The other staff are Leo (engineering), Aya (front desk), Sam (security) and Ravi (food and beverage), each at their lowercase first name plus @example.com. Orchid has 12 seats at 19:00 on both nights. Breakfast runs from 07:00 to 10:00.
- For a visible automated replay, run [reset and readiness](DEMO_READINESS.md) first. In backend, run the following in PowerShell. Replay speed depends on the machine. The browser pauses seven seconds at each screenshot. No manual clicks are needed. The virtual host only works inside the test.

```powershell
$env:TAMAM_BROWSER = "chrome"
$env:TAMAM_DEMO = "1"
.venv/Scripts/python.exe -m pytest -qs tests/test_ui.py
Remove-Item Env:TAMAM_DEMO
```

## Presentation cues

| Time | Show and do | Say | Fallback |
|---|---|---|---|
| 0:00–0:15 | [Hotel](screenshots/01-hotel.png) at /h/river. Show the hotel name. | “Alex needs two nights in Mumbai. River House has one Garden room left. Our test checks availability and places the hold through the booking API.” | Show 01-hotel and name the single Garden room. |
| 0:15–0:30 | [Hold](screenshots/00-hold.png). Point to the countdown. | “The room is held while Alex pays. We simulate the provider and deliver a signed confirmation twice. There’s still just one reservation.” | Use 00-hold. Do not open a real payment link. |
| 0:30–0:45 | [Manage](screenshots/02-manage.png). Open the manage link captured in the test mailbox. | “Here are the booking details. The same confirmation gives Alex a separate link for the stay.” | Show 02-manage if the local email capture is delayed. |
| 0:45–1:00 | [Pre-arrival](screenshots/03-prearrival.png). Open the stay link and click **My stay**. Advance four days and simulate arrival. | “Alex can already see the Garden booking. We now simulate the hotel marking Alex in house and reopen the stay link.” | Use 03-prearrival and explain the simulated arrival. |
| 1:00–1:20 | [Guest](screenshots/04-guest.png). Enter **Please bring 2 towels** and click **Send message**. | “One guest message creates one request. The agent here is scripted. With nobody available, the request waits until Mira starts her shift.” | Use 04-guest and read the single request aloud. |
| 1:20–1:40 | [Staff](screenshots/05-staff.png). Open /staff. Click **Acknowledge**, then **Undo**. | “Mira receives a housekeeping instruction in Hindi. The quantity stays at two. She can undo an accidental acknowledgement.” | Show 05-staff and point out the quantity in Hindi. |
| 1:40–2:00 | [Overview](screenshots/06-manager.png) at /manager, then **Task board** → [board](screenshots/07-board.png). | “Robin sees the hotel’s local time even on a London browser. Here is Deliver 2 towels on the board.” | Show 06-manager and 07-board side by side. |
| 2:00–2:20 | Mira clicks **Acknowledge**, types **2 तौलिए दिए** in the completion note, clicks **Done**. Alex opens **Requests** → **completed** → **Yes, resolved**. | “Mira records delivery. Alex confirms the result. The audit timeline records both actions separately.” | Point to the last two confirmation events in test_primary if polling lags. |
| 2:20–2:40 | **Concierge** → type **Check out now** → **Send message**. Show [checkout](screenshots/08-checkout.png), click **Confirm check out**, show [receipt](screenshots/09-receipt.png). | “Alex has the final click. Checkout starts turnover and the receipt keeps a link to feedback.” | Show 08-checkout, then 09-receipt. Do not click twice. |
| 2:40–3:00 | Advance three hours. **Share your feedback** → overall rating **2** → check contact consent → enter **Traffic noise. alex@example.com** → **Submit feedback**. Show [thank you](screenshots/10-feedback.png). | “Alex asked to be contacted. The hotel gets a recovery task. Our API checks also verify that the stored comment masks the email and that without consent there’s no follow-up task.” | Use 10-feedback and describe the follow-up consent check. |

The automated replay captures the hold before revisiting the public page. The presentation starts with the hotel for context. The API companion test verifies the audit sequence, translated note, cancellation of unfinished work and turnover. These checks run outside the slides.
