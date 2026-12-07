"""Place an outbound demo call from the Kapture voicebot.

Usage:
    .venv\\Scripts\\python scripts\\place_call.py
    .venv\\Scripts\\python scripts\\place_call.py --to +919999999999

The phone number dialed must match DEMO_CUSTOMER_PHONE in .env so the mock
backend resolves the demo account for verification.
"""

import argparse
import json
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
cfg = dotenv_values(ROOT / ".env")
key = (cfg.get("VAPI_API_KEY") or "").strip()
ids = json.loads((ROOT / "vapi" / "vapi-ids.json").read_text(encoding="utf-8"))

if not key:
    sys.exit("VAPI_API_KEY missing in .env")

args = argparse.ArgumentParser()
args.add_argument("--to", default=cfg.get("DEMO_CUSTOMER_PHONE", "").strip())
to = args.parse_args().to

if not to or "X" in to:
    sys.exit("Set DEMO_CUSTOMER_PHONE in .env (your phone with country code).")

body = {
    "assistantId": ids["assistant_id"],
    "phoneNumberId": ids["phone_number_id"],
    "customer": {"number": to},
}

r = httpx.post("https://api.vapi.ai/call", headers={
    "Authorization": f"Bearer {key}", "Content-Type": "application/json",
}, json=body, timeout=90)

if r.status_code not in (200, 201, 202):
    print(f"FAILED HTTP {r.status_code}: {r.text[:500]}")
    sys.exit(1)

call = r.json()
print(f"Call placed: {call['id']}")
print(f"Status: {call.get('status')}")
print(f"From: {call.get('phoneNumberId')}")
print(f"To: {call.get('customer', {}).get('number')}")
print("\nTrack it live: https://dashboard.vapi.ai/calls")