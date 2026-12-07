"""Download demo call recordings + transcripts from Vapi.

Usage:
    .venv\\Scripts\\python scripts\\fetch_recordings.py [call_id ...]

Without args, downloads the most recent N calls (default 5). Files land in
demos/ as <callid>.mp3 and <callid>.transcript.txt.
"""

import json
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
cfg = dotenv_values(ROOT / ".env")
key = (cfg.get("VAPI_API_KEY") or "").strip()
H = {"Authorization": f"Bearer {key}"}

DEMO_DIR = ROOT / "demos"
DEMO_DIR.mkdir(exist_ok=True)


def get_call(cid):
    r = httpx.get(f"https://api.vapi.ai/call/{cid}", headers=H, timeout=90)
    r.raise_for_status()
    return r.json()


def download(url, dest):
    # Presigned URLs must NOT carry the Vapi auth header; raw R2 URLs need it.
    for attempt_headers in ({}, H):
        try:
            r = httpx.get(url, headers=attempt_headers, timeout=180)
        except httpx.HTTPError:
            continue
        if r.status_code == 200 and "json" not in r.headers.get("content-type", ""):
            dest.write_bytes(r.content)
            return True
    return False


def main():
    ids = sys.argv[1:]
    if not ids:
        r = httpx.get("https://api.vapi.ai/call?limit=5", headers=H, timeout=90)
        calls = r.json().get("results", r.json()) if isinstance(r.json(), dict) else r.json()
        ids = [c["id"] for c in calls]
        if not ids:
            print("no calls found yet"); return

    links = []
    for cid in ids:
        c = get_call(cid)
        artifact = c.get("artifact") or {}
        rec = (artifact.get("presignedMonoUrl") or artifact.get("presignedStereoUrl")
               or artifact.get("recordingUrl") or artifact.get("stereoRecordingUrl"))
        status = c.get("status")
        print(f"\ncall {cid}  status={status}  started={c.get('startedAt')}")
        if rec:
            mp3 = DEMO_DIR / f"{cid}.mp3"
            ok = download(rec, mp3)
            print(f"  recording -> demos/{mp3.name} ({'ok' if ok else 'failed'})")
            if ok:
                links.append(f"- [{cid}]({rec})  ·  status: {status}")
        else:
            print("  no recording yet")

        transcript = artifact.get("transcript")
        if transcript:
            (DEMO_DIR / f"{cid}.transcript.txt").write_text(transcript, encoding="utf-8")
            print("  transcript saved")
        else:
            print("  no transcript yet")

    readme = DEMO_DIR / "README.md"
    body = "# Demo call recordings\n\n"
    body += "Shared links (anyone with the link can listen — download recordings\n"
    body += "locally with this script if they expire):\n\n"
    body += "\n".join(links) + "\n"
    body += "\n## Call summaries\n"
    body += "| Call | Path | Key moments |\n|---|---|---|\n"
    body += "| (happy path) | verification → disclosure → PTP → payment link |\n"
    body += "| (edge case) | already-paid → acknowledge → escalate |\n"
    readme.write_text(body, encoding="utf-8")
    print(f"\nwrote {readme}")


if __name__ == "__main__":
    main()
