# Demo call scripts — Kapture Finance collections voicebot

> **How the demo runs (important):** Vapi's *free* phone numbers are
> **inbound-only** for new accounts, so the demo is an **inbound test call**:
> you dial the Vapi number from your phone, and Maya answers as if she'd
> called you. The conversation, verification, tools and recordings are
> identical to the outbound flow — the backend even matches on your caller
> ID, which is the registered number of the demo customer (Alex Morgan).
> In production the same assistant runs outbound via a campaign dialer
> (`POST /call` — see `scripts/place_call.py`).

All the facts below are seeded in `server/db.py` and are returned only
**after** you pass verification — the bot itself does not know them beforehand.

> Demo persona: **Alex Morgan**, Personal Loan, overdue EMI **Rs. 8,499**,
> due 12 days ago. Verification factors: DOB **15 January 1988**, PAN last 4 **1234**.

---

## Call 1 — Happy path: successful promise-to-pay (~2.5 min)

0. **Dial the Vapi number** from your phone (caller ID = Alex's registered
   number). Maya answers with her opening disclosure.

1. Maya opens: *"Hello! This is Maya calling from Kapture Finance regarding
   your personal loan account. Am I speaking with Alex Morgan?"*
   - **You say:** "Yes, this is Alex."
2. Maya asks for your **date of birth**.
   - **You say:** "15th January, 1988."
   - **You say (when she reads it back):** "Yes, correct." *(Maya waits for
     your spoken confirmation before continuing — do not stay silent)*
3. Maya asks for the **last 4 digits of your PAN**.
   - **You say:** "One two three four."
   - **You say (when she reads it back):** "Yes, correct."
4. Maya confirms you are verified and discloses the account:
   *"There is an outstanding EMI of Rs. 8,499 on your personal loan, due on
   [date] — 12 days past due."*
5. She asks how you'd like to settle it.
   - **You say:** "I'll pay the full amount, but on Thursday."  *(or any
     date within ~30 days)*
6. Maya asks to confirm: amount + date, and whether you want a payment link
   via **SMS or WhatsApp**.
   - **You say:** "Yes, send it on WhatsApp."
7. Maya logs the promise (`log_promise_to_pay`), repeats your commitment back,
   confirms the payment link was sent, thanks you.
8. Maya closes: *"Thank you for your time, take care."* — call ends with a
   `ptp_collected` disposition logged.

**Verify after the call:** `GET http://localhost:8000/debug/state` shows the
PTP record and the `ptp_collected` disposition for KAP-10021.

---

## Call 2 — Edge case: "already paid" (~2 min)

Dial again (steps 1–3 same as Call 1 through verification). The point of this
call is that the bot must NOT argue with you and must route appropriately.

4. After disclosure, **you say:** "Actually, I already paid this last week."
5. Expected behaviour: Maya **acknowledges without arguing**, says she'll
   verify with the payments team, offers to escalate so a human reconciles it,
   and gives a callback ETA (2 hours from `escalate_to_agent`).
6. **You say:** "Okay, please do that."
7. Maya escalates (`escalate_to_agent`, reason "customer claims already paid"),
   confirms a specialist will call back within 2 hours, thanks you and ends
   with an `already_paid` disposition.

**Verify after the call:** `/debug/state` shows the escalation ticket and the
`already_paid` disposition.

---

## Other personas in the mock DB (use for extra testing)

| Phone called          | Persona            | What the bot must do                              |
| --------------------- | ------------------ | ------------------------------------------------- |
| `+919999999991` (demo) | Sunita Verma       | Has a do-not-call flag → no disclosure, polite end, `dnc_request` |
| `+919999999992`       | Manish Gupta       | Wrong-number scenario → verification always fails, no disclosure, `wrong_person` |
| `+919999999993`       | Arjun Mehta        | Payment status `disputed` → bot must not debate, escalate |

> To test these on real calls, temporarily set `DEMO_CUSTOMER_PHONE` in `.env`
> to that number and place a call — the bot dials that number directly.

---

## Note on verification details

The mock backend matches the **number being called** to a customer record, so
it uses the digits on your call context. If you use a different phone than the
one in `.env`, verification will legitimately fail with `unknown_number` —
that is the wrong-person path working as designed.
