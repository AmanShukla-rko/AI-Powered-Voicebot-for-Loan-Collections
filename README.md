# Maya - Kapture Finance Collections Voicebot

Take-home assignment submission. A voice agent that calls customers with an
overdue loan EMI, verifies them before saying anything about the debt,
negotiates a payment commitment, and logs every call outcome. Built on Vapi
with a small FastAPI mock backend.

You can hear it live: dial **+1 580 448 9209** and follow the scripts in
`demos/demo-call-scripts.md`.

> Demo note: Vapi's free phone numbers are inbound-only for new accounts, so
> the demo works as an inbound test call. You dial the number, Maya answers as
> if she had called you. Same assistant, same conversation, same tools. The
> outbound path (`POST /call`) is wired in `scripts/place_call.py` and only
> needs an outbound-capable number.

## Structure

```
README.md, HLD_Collections_Voicebot.docx, architecture-diagram.png
vapi/            system prompt, tool schemas, assistant payload template
server/          FastAPI backend: webhook dispatcher + mock datastore
scripts/         Vapi setup, outbound call, recording fetch, regression tests
demos/           demo call scripts (recordings and transcripts are not published)
docs/            testing-at-scale plan
```

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env        # add VAPI_API_KEY, DEMO_CUSTOMER_PHONE, and VAPI_SECRET
```

Set `VAPI_SECRET` to a unique random value before starting the server. For
example, generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Run the backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn server.main:app --port 8000
```

Expose it publicly (Vapi needs HTTPS) and point Vapi at it:

```powershell
cloudflared tunnel --url http://localhost:8000   # copy the trycloudflare URL
.\.venv\Scripts\python.exe scripts\setup_vapi.py --tunnel-url <URL>
```

Create a free phone number in the Vapi dashboard (dashboard-only for free
tier) and assign this assistant to it under Inbound Settings. Call the number
and follow `demos/demo-call-scripts.md`.

## Tools (one webhook, `POST /vapi/webhook`)

| Tool | Purpose | Auth-gated |
|---|---|---|
| `verify_customer` | two-factor check (DOB + PAN last 4) | no (it IS the gate) |
| `get_account_details` | account summary | yes |
| `log_promise_to_pay` | log a payment commitment | yes |
| `send_payment_link` | mock SMS/WhatsApp link | yes |
| `escalate_to_agent` | handoff to a human | yes |
| `mark_disposition` | outcome of every call | no (must always work) |

Authentication is server-side and per call: a call starts unauthenticated,
`verify_customer` opens a session only on success, and the sensitive tools
reject the request when the current call is not authenticated (the
`customer_id` in the arguments is never trusted on its own).

## Demo calls
Use `demos/demo-call-scripts.md` to exercise the happy path and already-paid
edge case. Recordings and transcripts are not included in this public repository.

## What was tested

- `scripts/test_webhook.py`: 30 checks covering the happy path, the two-failed-
  attempts lockout, do-not-call, unknown number, both webhook payload formats,
  auth gating of sensitive tools (rejected before verification, accepted
  after, mismatched customer_id rejected), and disposition logging without
  auth. Run with `.venv\Scripts\python.exe scripts\test_webhook.py`.
- Two live calls on the Vapi number: happy path (PTP + payment link +
  `ptp_collected`) and already-paid edge case (no argument, escalation +
  `already_paid`).
- `docs/testing-at-scale.md`: how this extends to campaign volume (persona
  matrix, evals, monitoring).

## Known limitations

- Free-tier number is US-only and inbound-only; production needs a local
  outbound-capable number.
- `send_payment_link` uses a mock provider; the HLD notes the real swap.
- State (verification attempts, sessions, logs) is in memory and resets when
  the backend restarts.
- Web-widget calls carry no caller ID, so they fall back to the demo
  customer's registered number (documented in `server/main.py`).

## What I'd improve with more time

- Live transfer to a human agent queue instead of a callback promise.
- A real payment provider behind `send_payment_link` with delivery callbacks.
- OTP as a second verification channel for higher-risk accounts.
- Prompt versioning and Vapi evals against the persona battery in `docs/`.
- An Indian phone number and quiet-hours scheduling.