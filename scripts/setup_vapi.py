"""One-shot Vapi setup for the Kapture collections voicebot.

Reads .env (VAPI_API_KEY, VAPI_SECRET, TUNNEL_URL), then:
  1. Creates/updates the 6 server tools (webhooks point at TUNNEL_URL/vapi/webhook)
  2. Creates the assistant from vapi/assistant-config.json
  3. Tries to create a (free) phone number for outbound calling

Usage:
    .venv\\Scripts\\python scripts\\setup_vapi.py [--tunnel-url https://xxx.trycloudflare.com]
"""

import argparse
import json
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "vapi" / "assistant-config.json").read_text(encoding="utf-8"))
TOOLS = json.loads((ROOT / "vapi" / "tools.json").read_text(encoding="utf-8"))["tools"]
PROMPT = (ROOT / "vapi" / "system-prompt.md").read_text(encoding="utf-8")

BASE = "https://api.vapi.ai"

# Vapi can take 10-30s on create/patch; httpx's default 5s timeout caused
# spurious ReadTimeout failures during development.
HTTP_TIMEOUT = 90.0


def api(method, path, **kwargs):
    kwargs.setdefault("timeout", HTTP_TIMEOUT)
    r = httpx.request(method, f"{BASE}{path}", **kwargs)
    if r.status_code in (500, 502, 503, 504):
        raise RuntimeError(f"{method} {path} -> HTTP {r.status_code} {r.text[:300]}")
    return r


def main():
    cfg = dotenv_values(ROOT / ".env")
    key = (cfg.get("VAPI_API_KEY") or "").strip()
    secret = (cfg.get("VAPI_SECRET") or "").strip()

    if not key or key == "your_vapi_private_key_here":
        sys.exit("VAPI_API_KEY missing in .env - see .env.example")
    if not secret:
        sys.exit("VAPI_SECRET missing in .env - see .env.example")

    args = argparse.ArgumentParser()
    args.add_argument("--tunnel-url", default=cfg.get("TUNNEL_URL", "").strip())
    tunnel = args.parse_args().tunnel_url.rstrip("/")
    if not tunnel:
        sys.exit("TUNNEL_URL missing. Start a tunnel (cloudflared tunnel --url http://localhost:8000) and add TUNNEL_URL to .env or pass --tunnel-url.")

    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    webhook_url = f"{tunnel}/vapi/webhook"

    # --- 1. tools (idempotent: match by function name) ---------------------
    existing = {t["function"]["name"]: t for t in api("GET", "/tool", headers=h).json()}
    tool_ids = {}
    for tool in TOOLS:
        name = tool["function"]["name"]
        payload = {
            "type": "function",
            "function": tool["function"],
            "server": {"url": webhook_url, "secret": secret},
            "messages": [
                {"type": "request-start", "content": ""},
                {"type": "request-complete", "content": ""},
                {"type": "request-failed", "content": ""},
            ],
        }
        if name in existing:
            tid = existing[name]["id"]
            r = api("PATCH", f"/tool/{tid}", headers=h, json=payload)
            if r.status_code not in (200, 201, 202):
                print(f"  update tool {name}: HTTP {r.status_code} {r.text[:200]}"); sys.exit(1)
            print(f"  updated tool {name} -> {tid}")
        else:
            r = api("POST", "/tool", headers=h, json=payload)
            if r.status_code not in (200, 201, 202):
                print(f"  create tool {name}: HTTP {r.status_code} {r.text[:300]}"); sys.exit(1)
            tid = r.json()["id"]
            print(f"  created tool {name} -> {tid}")
        tool_ids[name] = tid

    # --- 2. assistant (create or update by name) ---------------------------
    config = json.loads(json.dumps(CONFIG))  # deep copy
    config["model"]["messages"][0]["content"] = PROMPT
    config["model"]["toolIds"] = list(tool_ids.values())
    config["server"] = {"url": webhook_url, "secret": secret}
    config.pop("__SERVER_URL__", None)
    config.pop("__VAPI_SECRET__", None)

    assistants = api("GET", "/assistant", headers=h).json()
    match = next((a for a in assistants if a.get("name") == config["name"]), None)
    if match:
        aid = match["id"]
        r = api("PATCH", f"/assistant/{aid}", headers=h, json=config)
        verb = "updated"
    else:
        r = api("POST", "/assistant", headers=h, json=config)
        aid = r.json().get("id")
        verb = "created"
    if r.status_code not in (200, 201, 202):
        print(f"  assistant {verb}: HTTP {r.status_code} {r.text[:500]}"); sys.exit(1)
    print(f"  assistant {verb} -> {aid}")

    # --- 3. phone number (best effort; free numbers may need the dashboard) --
    numbers = api("GET", "/phone-number", headers=h).json()
    if numbers:
        print(f"  phone number already present -> {numbers[0]['id']} {numbers[0].get('number', '')}")
        pnid = numbers[0]["id"]
    else:
        r = api("POST", "/phone-number", headers=h,
                json={"provider": "twilio", "number": ""})
        if r.status_code in (200, 202):
            pnid = r.json()["id"]
            print(f"  created phone number -> {pnid} {r.json().get('number', '')}")
        else:
            pnid = None
            print(f"  WARN could not create phone number via API ({r.status_code}):")
            print("       create one in the dashboard: Phone Numbers -> Create -> Free Vapi Number")

    summary = {"assistant_id": aid, "tool_ids": tool_ids, "phone_number_id": pnid}
    out = ROOT / "vapi" / "vapi-ids.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSaved IDs to {out}")


if __name__ == "__main__":
    main()

