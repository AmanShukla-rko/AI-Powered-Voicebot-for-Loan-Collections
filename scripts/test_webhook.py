"""End-to-end webhook test for the Kapture voicebot mock server.

Simulates exactly what Vapi posts to /vapi/webhook for both the current
(tool-calls) and legacy (function-call) message formats, and asserts the
expected outcomes. Run with:

    .venv\\Scripts\\python scripts\\test_webhook.py
"""

import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import dotenv_values

BASE = "http://localhost:8000"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SECRET = (os.environ.get("VAPI_SECRET")
          or dotenv_values(PROJECT_ROOT / ".env").get("VAPI_SECRET")
          or "").strip()
if not SECRET:
    sys.exit("VAPI_SECRET missing in environment or .env")
HEADERS = {"Content-Type": "application/json", "x-vapi-secret": SECRET}

# The demo customer's registered number comes from .env so tests survive
# whatever phone the demo is pointed at.
from dotenv import dotenv_values
PHONE = (dotenv_values(PROJECT_ROOT / ".env")
         .get("DEMO_CUSTOMER_PHONE", "+919999999990"))
DNCPHONE = "+919999999991"

passed = 0
failed = 0


def check(label, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}  {detail}")


def tool_call_payload(tool_id, name, args, call_id, customer_number):
    return {
        "message": {
            "type": "tool-calls",
            "toolCallList": [{"id": tool_id, "name": name, "arguments": args}],
            "call": {"id": call_id, "customer": {"number": customer_number}},
        }
    }


def function_call_payload(name, args_json, call_id, customer_number):
    return {
        "message": {
            "type": "function-call",
            "function": {"name": name, "arguments": args_json},
            "call": {"id": call_id, "customer": {"number": customer_number}},
        }
    }


def call(payload, headers=None):
    r = httpx.post(f"{BASE}/vapi/webhook", json=payload, headers=headers or HEADERS)
    return r.status_code, r.json()


def parse(result_str):
    return json.loads(result_str)


def main():
    global failed, passed
    print("== happy path: verify -> disclose -> ptp -> link -> disposition ==")
    _, r = call(tool_call_payload("t1", "verify_customer",
                                  {"dob": "1988-01-15", "pan_last_4": "1234"},
                                  "call-happy", PHONE))
    result = parse(r["results"][0]["result"])
    check("verified true", result.get("verified") is True)
    check("account revealed only now", result.get("overdue_amt") == 8499.0)
    check("customer id correct", result.get("customer_id") == "KAP-10021")
    check("toolCallId echoed", r["results"][0]["toolCallId"] == "t1")

    _, r = call(tool_call_payload("t2", "log_promise_to_pay",
                                  {"customer_id": "KAP-10021",
                                   "ptp_date": (date.today() + timedelta(days=4)).isoformat(),
                                   "amount": 8499, "payment_method": "upi"},
                                  "call-happy", PHONE))
    result = parse(r["results"][0]["result"])
    check("ptp logged", result.get("success") is True)

    _, r = call(tool_call_payload("t3", "send_payment_link",
                                  {"customer_id": "KAP-10021", "channel": "sms"},
                                  "call-happy", PHONE))
    result = parse(r["results"][0]["result"])
    check("payment link sent", result.get("success") is True and result.get("status") == "delivered")

    _, r = call(tool_call_payload("t4", "mark_disposition",
                                  {"customer_id": "KAP-10021", "disposition": "ptp_collected",
                                   "notes": "committed via phone"},
                                  "call-happy", PHONE))
    result = parse(r["results"][0]["result"])
    check("disposition logged", result.get("success") is True)

    print("== auth enforcement: 2 failed attempts, then exhausted ==")
    bad_call = f"call-bad-{time.time_ns()}"  # unique per run: attempts are stateful server-side
    _, r = call(tool_call_payload("t5", "verify_customer",
                                  {"dob": "1988-01-15", "pan_last_4": "0000"},
                                  bad_call, PHONE))
    result = parse(r["results"][0]["result"])
    check("attempt 1 rejected", result.get("verified") is False and result.get("reason") == "mismatch")
    check("no account data leaked", "overdue_amt" not in result)

    _, r = call(tool_call_payload("t6", "verify_customer",
                                  {"dob": "1988-01-15", "pan_last_4": "1111"},
                                  bad_call, PHONE))
    result = parse(r["results"][0]["result"])
    check("attempt 2 rejected (exhausted)", result.get("reason") == "attempts_exhausted")
    check("exhaustion instruction present", "do NOT disclose" in result.get("message", "").lower()
          or "end the call" in result.get("message", "").lower())

    print("== edge: do-not-call customer ==")
    _, r = call(tool_call_payload("t7", "verify_customer",
                                  {"dob": "1985-07-22", "pan_last_4": "7788"},
                                  "call-dnc", DNCPHONE))
    result = parse(r["results"][0]["result"])
    check("dnc flagged", result.get("reason") == "do_not_call" and result.get("verified") is False)
    check("no data leaked to dnc", "overdue_amt" not in result)

    print("== edge: unknown number (wrong person) ==")
    _, r = call(tool_call_payload("t8", "verify_customer",
                                  {"dob": "1988-01-15", "pan_last_4": "1234"},
                                  "call-unknown", "+919999999999"))
    result = parse(r["results"][0]["result"])
    check("unknown number rejected", result.get("reason") == "unknown_number")

    print("== legacy function-call format still works ==")
    _, r = call(function_call_payload("verify_customer",
                                      '{"dob": "1988-01-15", "pan_last_4": "1234"}',
                                      "call-legacy", PHONE))
    result = parse(r["result"])
    check("legacy verified", result.get("verified") is True)

    print("== live nested format (OpenAI-style function object) works ==")
    _, r = call({
        "message": {
            "type": "tool-calls",
            "toolCallList": [{
                "id": "t11",
                "type": "function",
                "function": {"name": "verify_customer",
                             "arguments": {"dob": "1988-01-15", "pan_last_4": "1234"}},
            }],
            "call": {"id": "call-nested", "customer": {"number": PHONE}},
        }
    })
    result = parse(r["results"][0]["result"])
    check("nested format verified", result.get("verified") is True)

    print("== sensitive tools require auth (server-side, per call) ==")
    ts = time.time_ns()  # unique call ids: sessions persist across runs
    _, r = call(tool_call_payload("t12", "get_account_details",
                                  {"customer_id": "KAP-10021"},
                                  f"call-noauth-{ts}", PHONE))
    result = parse(r["results"][0]["result"])
    check("account details rejected before auth",
          result.get("success") is False and "auth" in result.get("message", "").lower())
    check("account details not leaked before auth", "overdue_amt" not in result)

    _, r = call(tool_call_payload("t13", "log_promise_to_pay",
                                  {"customer_id": "KAP-10021",
                                   "ptp_date": (date.today() + timedelta(days=4)).isoformat(),
                                   "amount": 8499},
                                  f"call-noauth2-{ts}", PHONE))
    result = parse(r["results"][0]["result"])
    check("ptp rejected before auth", result.get("success") is False)

    _, r = call(tool_call_payload("t14", "send_payment_link",
                                  {"customer_id": "KAP-10021", "channel": "sms"},
                                  f"call-noauth3-{ts}", PHONE))
    result = parse(r["results"][0]["result"])
    check("payment link rejected before auth", result.get("success") is False)

    _, r = call(tool_call_payload("t15", "escalate_to_agent",
                                  {"customer_id": "KAP-10021", "reason": "test"},
                                  f"call-noauth4-{ts}", PHONE))
    result = parse(r["results"][0]["result"])
    check("escalation rejected before auth", result.get("success") is False)

    authed = f"call-authed-{ts}"
    _, r = call(tool_call_payload("t16", "get_account_details",
                                  {"customer_id": "KAP-10021"},
                                  authed, PHONE))
    result = parse(r["results"][0]["result"])
    check("account details rejected before auth (fresh call)", result.get("success") is False)

    _, r = call(tool_call_payload("t17", "verify_customer",
                                  {"dob": "1988-01-15", "pan_last_4": "1234"},
                                  authed, PHONE))
    result = parse(r["results"][0]["result"])
    check("verify succeeds on authed call", result.get("verified") is True)

    _, r = call(tool_call_payload("t18", "get_account_details",
                                  {"customer_id": "KAP-10021"},
                                  authed, PHONE))
    result = parse(r["results"][0]["result"])
    check("account details work after auth", result.get("found") is True
          and result.get("overdue_amt") == 8499.0)

    _, r = call(tool_call_payload("t19", "get_account_details",
                                  {"customer_id": "KAP-99999"},
                                  authed, PHONE))
    result = parse(r["results"][0]["result"])
    check("wrong customer_id rejected even when authed", result.get("success") is False)

    print("== mark_disposition works without auth ==")
    _, r = call(tool_call_payload("t20", "mark_disposition",
                                  {"disposition": "no_input", "notes": "caller silent"},
                                  "call-silent", PHONE))
    result = parse(r["results"][0]["result"])
    check("disposition logged without auth", result.get("success") is True)

    _, r = call(tool_call_payload("t21", "mark_disposition",
                                  {"disposition": "wrong_person"},
                                  "call-wrongperson", "+919999999999"))
    result = parse(r["results"][0]["result"])
    check("disposition logged for unknown number", result.get("success") is True)

    print("== auth: bad secret rejected ==")
    status, _ = call(tool_call_payload("t22", "verify_customer", {}, "call-x", PHONE),
                     headers={"Content-Type": "application/json", "x-vapi-secret": "wrong"})
    check("401 on bad secret", status == 401)

    print("== auth: bearer token accepted ==")
    status, r = call(tool_call_payload("t23", "verify_customer",
                                       {"dob": "1988-01-15", "pan_last_4": "1234"},
                                       "call-bearer", PHONE),
                     headers={"Content-Type": "application/json",
                              "Authorization": f"Bearer {SECRET}"})
    check("bearer accepted", status == 200 and "results" in r)

    print("== non-tool server messages ignored gracefully ==")
    status, r = call({"message": {"type": "status-update", "call": {"id": "call-s"}}})
    check("status-update ok", status == 200 and r.get("result") == "ok")

    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
