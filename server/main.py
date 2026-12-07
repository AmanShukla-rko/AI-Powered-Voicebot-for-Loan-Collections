"""
Kapture Finance - collections voicebot backend (mock).

A small FastAPI service that:
  1. Receives Vapi `function-call` webhooks and dispatches them to the tool
     handlers defined here.
  2. Exposes the same tools as plain REST endpoints so the logic can be
     exercised with curl during development (no phone call required).
  3. Acts as the "payment provider" that the payment-link SMS/WhatsApp send
     is funnelled through, so the flow mirrors a real integration.

Run locally:
    .venv\\Scripts\\python -m uvicorn server.main:app --port 8000

Expose publicly (Vapi requires a reachable HTTPS URL):
    cloudflared tunnel --url http://localhost:8000
"""

import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from . import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("kapture.voicebot")

# The mock "number being dialed" for plain-REST tests (no Vapi call context).
LOCAL_TEST_PHONE = os.environ.get("DEMO_CUSTOMER_PHONE", "PLEASE_SET_IN_ENV")

app = FastAPI(title="Kapture Finance - Collections Voicebot (mock)")

VAPI_SECRET = os.environ.get("VAPI_SECRET", "").strip()
if not VAPI_SECRET:
    raise RuntimeError("VAPI_SECRET must be set in .env before starting the server")

# ---------------------------------------------------------------------------
# Request models (also serve as the tool "schemas" in code)
# ---------------------------------------------------------------------------


class VerifyCustomerIn(BaseModel):
    dob: str = Field(description="Date of birth, YYYY-MM-DD")
    pan_last_4: str = Field(min_length=4, max_length=4, description="Last 4 characters of PAN")


class AccountIn(BaseModel):
    customer_id: str


class PTPIn(BaseModel):
    customer_id: str
    ptp_date: str = Field(description="Promised payment date, YYYY-MM-DD")
    amount: float = Field(gt=0)
    payment_method: str | None = Field(default=None, description="upi | card | netbanking")


class SendLinkIn(BaseModel):
    customer_id: str
    channel: str = Field(pattern="^(sms|whatsapp)$")


class EscalateIn(BaseModel):
    customer_id: str
    reason: str
    priority: str = Field(default="medium", pattern="^(low|medium|high)$")


class DispositionIn(BaseModel):
    customer_id: str | None = None
    disposition: str
    notes: str | None = None


class CallContext(BaseModel):
    customer_number: str | None = None
    call_id: str | None = None


# ---------------------------------------------------------------------------
# Tool implementations (core logic)
# ---------------------------------------------------------------------------


def verify_customer_logic(customer_number, call_id, dob, pan_last_4):
    """Two-factor check: DOB + last 4 of PAN. Success reveals the account
    summary; failure returns a generic message with retries capped server-side."""
    cust = db.get_customer_by_phone(customer_number)

    if cust is None:
        return {"verified": False, "reason": "unknown_number", "message": "This number is not on record."}

    if cust["do_not_call"]:
        return {"verified": False, "reason": "do_not_call",
                "message": "This customer has opted out of calls. End the call politely without disclosing anything."}

    attempts = db.record_verify_attempt(call_id or "unknown")

    if dob == cust["dob"] and pan_last_4.upper() == cust["pan_last_4"]:
        db.reset_verify_attempts(call_id)
        db.mark_authenticated(call_id, cust["customer_id"])  # server-side session
        return {
            "verified": True,
            "customer_id": cust["customer_id"],
            "name": cust["name"],
            "loan_type": cust["loan_type"],
            "overdue_amt": cust["overdue_amt"],
            "due_date": cust["due_date"].isoformat(),
            "days_past_due": (db.date.today() - cust["due_date"]).days,
            "payment_status": cust["payment_status"],
            "message": "Verification successful. You may now discuss this account only.",
        }

    if attempts >= 2:
        return {"verified": False, "reason": "attempts_exhausted",
                "message": "Two failed attempts. Do NOT disclose any account details. Thank the caller and end the call."}

    remaining = 2 - attempts
    return {"verified": False, "reason": "mismatch",
            "message": f"Details do not match. You may ask the caller to re-confirm once more. Attempts remaining: {remaining}."}


def account_details_logic(customer_id):
    cust = db.get_customer_by_id(customer_id)
    if cust is None:
        return {"found": False, "message": "Customer not found."}
    return {
        "found": True,
        "customer_id": cust["customer_id"],
        "name": cust["name"],
        "loan_type": cust["loan_type"],
        "overdue_amt": cust["overdue_amt"],
        "due_date": cust["due_date"].isoformat(),
        "days_past_due": (db.date.today() - cust["due_date"]).days,
        "payment_status": cust["payment_status"],
        "emi": cust["emi"],
        "payment_history": cust["payment_history"],
    }


def log_ptp_logic(customer_id, ptp_date, amount, payment_method):
    cust = db.get_customer_by_id(customer_id)
    if cust is None:
        return {"success": False, "message": "Customer not found."}
    try:
        from datetime import date as _date
        d = _date.fromisoformat(ptp_date)
    except ValueError:
        return {"success": False, "message": "Invalid date format. Use YYYY-MM-DD."}

    delta = (d - db.date.today()).days
    if delta < 0 or delta > 30:
        return {"success": False,
                "message": "Promise date must be between today and 30 days from now."}

    entry = db.log_ptp(customer_id, ptp_date, amount, payment_method)
    return {
        "success": True,
        "message": f"Promise logged: {amount} on {ptp_date}.",
        "ptp_id": f"PTP-{len(db.ptp_log.get(customer_id, [])):04d}",
        "confirm": f"Please repeat the commitment to the customer: you will pay Rs. {amount} by {ptp_date}.",
    }


def send_link_logic(customer_id, channel):
    cust = db.get_customer_by_id(customer_id)
    if cust is None:
        return {"success": False, "message": "Customer not found."}
    event = db.send_payment_link(customer_id, channel)
    return {
        "success": True,
        "message": f"A payment link has been sent via {channel.upper()} to the number on record.",
        "link_ref": event["link_ref"],
        "status": event["status"],
    }


def escalate_logic(customer_id, reason, priority):
    cust = db.get_customer_by_id(customer_id)
    if cust is None:
        return {"success": False, "message": "Customer not found."}
    ticket = db.log_escalation(customer_id, reason, priority)
    return {
        "success": True,
        "message": "Escalated to a human collections agent.",
        "ticket_id": ticket["ticket_id"],
        "callback_eta_hours": 2,
    }


def disposition_logic(disposition, notes=None, customer_id=None, call_id=None):
    """Log the outcome of the call. Deliberately does NOT require auth or a
    known customer: dispositions must be logged for every call (wrong person,
    no input, do-not-call, ...). customer_id is used when available."""
    db.log_disposition(disposition, notes, customer_id=customer_id, call_id=call_id)
    who = customer_id or "unknown"
    return {"success": True, "message": f"Disposition '{disposition}' logged for {who}."}


# ---------------------------------------------------------------------------
# Vapi webhook
# ---------------------------------------------------------------------------

def _tool_handler(name, args: dict, ctx: CallContext):
    """Router: Vapi function name -> handler. Every handler must return a JSON-
    serialisable dict; the LLM sees it as the tool result.

    Sensitive tools (anything that reads or changes account data) are gated on
    the server-side per-call auth session: the call must have been verified
    with verify_customer first, and the customer_id in the arguments must match
    the one bound to the call. mark_disposition is deliberately NOT gated so
    every call ends with a logged outcome.
    """
    try:
        if name == "verify_customer":
            return verify_customer_logic(ctx.customer_number, ctx.call_id,
                                         args["dob"], args["pan_last_4"])
        if name == "get_account_details":
            denied = db.require_auth(ctx.call_id, args.get("customer_id"))
            if denied:
                return denied
            return account_details_logic(args["customer_id"])
        if name == "log_promise_to_pay":
            denied = db.require_auth(ctx.call_id, args.get("customer_id"))
            if denied:
                return denied
            return log_ptp_logic(args["customer_id"], args["ptp_date"],
                                 args["amount"], args.get("payment_method"))
        if name == "send_payment_link":
            denied = db.require_auth(ctx.call_id, args.get("customer_id"))
            if denied:
                return denied
            return send_link_logic(args["customer_id"], args["channel"])
        if name == "escalate_to_agent":
            denied = db.require_auth(ctx.call_id, args.get("customer_id"))
            if denied:
                return denied
            return escalate_logic(args["customer_id"], args["reason"], args.get("priority", "medium"))
        if name == "mark_disposition":
            return disposition_logic(args["disposition"], args.get("notes"),
                                     args.get("customer_id"), ctx.call_id)
    except KeyError as exc:
        return {"success": False, "message": f"Missing argument: {exc}"}
    return {"success": False, "message": f"Unknown function: {name}"}


def _authorize(x_vapi_secret, authorization) -> bool:
    """Accept either the legacy X-Vapi-Secret header or a Bearer token.
    Both come from the same secret value in this mock setup."""
    bearer = ""
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
    return bool(VAPI_SECRET) and (x_vapi_secret == VAPI_SECRET or bearer == VAPI_SECRET)


def _call_context_from(body: dict, message: dict) -> CallContext:
    # Live Vapi payloads carry the call object at the TOP level of the body;
    # some earlier formats place it under message. Handle both.
    call_obj = body.get("call") or message.get("call") or {}
    customer = call_obj.get("customer", {}) or {}
    number = customer.get("number") or call_obj.get("customerNumber")
    if not number and (call_obj.get("type") == "webCall" or not call_obj):
        # Web-widget calls carry no caller ID. For the demo, fall back to the
        # registered demo customer so the widget call works end-to-end.
        number = LOCAL_TEST_PHONE
    return CallContext(
        customer_number=number,
        call_id=call_obj.get("id") or message.get("callId"),
    )


@app.post("/vapi/webhook")
async def vapi_webhook(request: Request, x_vapi_secret: str | None = Header(default=None),
                       authorization: str | None = Header(default=None)):
    if not _authorize(x_vapi_secret, authorization):
        return JSONResponse(status_code=401, content={"error": "bad secret"})

    body = await request.json()
    message = body.get("message", {})
    mtype = message.get("type")

    # Debug aid: dump raw webhook bodies so payload-shape surprises are visible.
    try:
        with open("webhook-dump.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(body, ensure_ascii=False) + "\n")
    except OSError:
        pass

    # --- current format: tool-calls with a toolCallList ---
    if mtype == "tool-calls":
        results = []
        for tc in message.get("toolCallList", []):
            # Vapi nests function name/arguments inside `function` (OpenAI
            # style) in the live payload; the docs example is flat. Handle both.
            fn = tc.get("function") or {}
            name = tc.get("name") or fn.get("name")
            args = tc.get("arguments") if tc.get("arguments") is not None else fn.get("arguments")
            if args is None:
                args = {}
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError:
                    args = {}
            ctx = _call_context_from(body, message)
            logger.info("tool-call call_id=%s customer=%s fn=%s args=%s",
                        ctx.call_id, ctx.customer_number, name, args)
            result = _tool_handler(name, args, ctx)
            logger.info("tool-call result=%s", result)
            results.append({"toolCallId": tc.get("id"), "result": json.dumps(result)})
        return {"results": results}

    # --- legacy format: function-call with a single function ---
    if mtype == "function-call":
        fn = message.get("function", {})
        name = fn.get("name")
        try:
            args = json.loads(fn.get("arguments", "{}") or "{}")
        except json.JSONDecodeError:
            args = {}
        ctx = _call_context_from(body, message)
        logger.info("function-call call_id=%s customer=%s fn=%s args=%s",
                    ctx.call_id, ctx.customer_number, name, args)
        result = _tool_handler(name, args, ctx)
        logger.info("function-call result=%s", result)
        return {"result": json.dumps(result)}

    # --- other server messages (status-update, end-of-call-report, etc.) ---
    if mtype in ("status-update", "end-of-call-report", "conversation-update", "hang", "transcript"):
        logger.info("ignoring server message type=%s call_id=%s", mtype,
                    (message.get("call") or {}).get("id"))
        return {"result": "ok"}
    return {"result": "ignored"}


# ---------------------------------------------------------------------------
# Plain REST mirror of the tools (for local testing without Vapi)
# ---------------------------------------------------------------------------


@app.post("/tool/verify_customer")
def t_verify(body: VerifyCustomerIn):
    return verify_customer_logic(LOCAL_TEST_PHONE, "local-test", body.dob, body.pan_last_4)


@app.post("/tool/get_account_details")
def t_account(body: AccountIn):
    return account_details_logic(body.customer_id)


@app.post("/tool/log_promise_to_pay")
def t_ptp(body: PTPIn):
    return log_ptp_logic(body.customer_id, body.ptp_date, body.amount, body.payment_method)


@app.post("/tool/send_payment_link")
def t_link(body: SendLinkIn):
    return send_link_logic(body.customer_id, body.channel)


@app.post("/tool/escalate_to_agent")
def t_escalate(body: EscalateIn):
    return escalate_logic(body.customer_id, body.reason, body.priority)


@app.post("/tool/mark_disposition")
def t_disposition(body: DispositionIn):
    return disposition_logic(body.disposition, body.notes, body.customer_id, "local-test")


@app.get("/debug/state")
def debug_state():
    """Everything the bot logged this session - handy for verifying a call
    produced the right dispositions/PTPs."""
    return {
        "verify_attempts": db.verify_attempts,
        "sessions": db.sessions,
        "ptp_log": db.ptp_log,
        "disposition_log": db.disposition_log,
        "escalation_log": db.escalation_log,
        "payment_link_log": db.payment_link_log,
    }


@app.get("/health")
def health():
    return {"status": "ok"}
