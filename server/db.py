"""
Mock customer datastore for the Kapture Finance collections voicebot.

This stands in for the lender's core-banking / collections system. In a real
build this would be a Postgres instance behind an internal API; here it is an
in-memory dict seeded with the demo personas described in the README.

Key design point: the *only* place account details (amount overdue, due date,
etc.) live is this module. The voice model never holds them in its prompt -
get_account_details()/verify_customer() return them only after authentication
succeeds. That is what makes auth "state-enforced" rather than prompt
discretionary.
"""

import os
from datetime import date, timedelta

# The demo customer's registered phone number. Set DEMO_CUSTOMER_PHONE in .env
# to your own number so Maya can be demo'd end-to-end on a real call.
DEMO_CUSTOMER_PHONE = os.environ.get("DEMO_CUSTOMER_PHONE", "PLEASE_SET_IN_ENV")

PAYMENT_METHODS = ("upi", "card", "netbanking")

# ---------------------------------------------------------------------------
# Customers
#
#   phone         : the number Maya dials (matched from the call context)
#   name          : account holder's full name
#   pan_last_4    : last 4 chars of PAN - auth factor 1
#   dob           : date of birth - auth factor 2
#   loan_type     : product type
#   overdue_amt   : outstanding EMI amount (the disclosure target)
#   due_date      : original EMI due date
#   days_past_due : derived on the fly (12 days for the demo persona)
#   emi           : regular EMI amount
#   payment_status: "due" | "paid" | "disputed"
#   do_not_call   : hard opt-out flag - the bot must not proceed if set
#   preferred_language: hint for first message
# ---------------------------------------------------------------------------

CUSTOMERS = {
    DEMO_CUSTOMER_PHONE: {
        "customer_id": "KAP-10021",
        "name": "Alex Morgan",
        "pan_last_4": "1234",
        "dob": "1988-01-15",
        "loan_type": "Personal Loan",
        "overdue_amt": 8499.0,
        "due_date": date.today() - timedelta(days=12),
        "emi": 8499.0,
        "payment_status": "due",
        "do_not_call": False,
        "preferred_language": "en",
        "payment_history": [],
    },
    "9999999991": {  # DNC-flagged: the bot must detect and end immediately
        "customer_id": "KAP-10022",
        "name": "Sunita Verma",
        "pan_last_4": "7788",
        "dob": "1985-07-22",
        "loan_type": "Two-Wheeler Loan",
        "overdue_amt": 3200.0,
        "due_date": date.today() - timedelta(days=21),
        "emi": 3200.0,
        "payment_status": "due",
        "do_not_call": True,
        "preferred_language": "hi",
        "payment_history": [],
    },
    "9999999992": {  # Wrong-number test: caller is NOT the account holder
        "customer_id": "KAP-10023",
        "name": "Manish Gupta",
        "pan_last_4": "9045",
        "dob": "1978-11-02",
        "loan_type": "Personal Loan",
        "overdue_amt": 12400.0,
        "due_date": date.today() - timedelta(days=34),
        "emi": 6200.0,
        "payment_status": "due",
        "do_not_call": False,
        "preferred_language": "en",
        "payment_history": [],
    },
    "9999999993": {  # Dispute: customer contests the amount -> escalation path
        "customer_id": "KAP-10024",
        "name": "Arjun Mehta",
        "pan_last_4": "3341",
        "dob": "1992-05-30",
        "loan_type": "Consumer Durable Loan",
        "overdue_amt": 5600.0,
        "due_date": date.today() - timedelta(days=9),
        "emi": 2800.0,
        "payment_status": "disputed",
        "do_not_call": False,
        "preferred_language": "en",
        "payment_history": [],
    },
}

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------

# call_id -> number of failed verification attempts (server-side limit = 2)
verify_attempts = {}

# call_id -> session state. Authentication is a server-side, per-call state:
# a call starts unauthenticated and only verify_customer (on success) marks
# it authenticated. Every sensitive tool re-checks this before acting, so a
# caller can never skip verification just by sending a customer_id.
sessions = {}

# customer_id -> list of PTP records
ptp_log = {}

# customer_id -> list of disposition records
disposition_log = {}

# escalations
escalation_log = {}

# mock payment provider events (SMS/WhatsApp link sends)
payment_link_log = []


def get_customer_by_phone(phone):
    """Match the number being called to a known account. Returns None when the
    number is not a known customer -> "wrong number" path."""
    if phone is None:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
    for key, cust in CUSTOMERS.items():
        key_digits = "".join(ch for ch in key if ch.isdigit())[-10:]
        if digits and key_digits and digits == key_digits:
            return cust
    return None


def get_customer_by_id(customer_id):
    for cust in CUSTOMERS.values():
        if cust["customer_id"] == customer_id:
            return cust
    return None


def record_verify_attempt(call_id):
    verify_attempts.setdefault(call_id, 0)
    verify_attempts[call_id] += 1
    return verify_attempts[call_id]


def reset_verify_attempts(call_id):
    verify_attempts.pop(call_id, None)


def get_session(call_id):
    """Per-call auth session; None when the call has not been authenticated."""
    if not call_id:
        return None
    return sessions.get(call_id)


def mark_authenticated(call_id, customer_id):
    """Called by verify_customer ONLY on a successful two-factor match."""
    if call_id:
        sessions[call_id] = {"authenticated": True, "customer_id": customer_id}


def require_auth(call_id, customer_id=None):
    """Gate for sensitive tools. Returns an error dict to send back to the
    model, or None when the call is authenticated.

    The customer_id sent in the tool call is NOT trusted on its own: the call
    must first be authenticated, and (when provided) the id must match the one
    bound to this call by verification.
    """
    session = get_session(call_id)
    if session is None or not session.get("authenticated"):
        return {"success": False,
                "message": "Authentication required: verify_customer must succeed on this call before account data can be accessed or changed."}
    if customer_id and session.get("customer_id") and customer_id != session["customer_id"]:
        return {"success": False,
                "message": "Customer ID does not match the verified account on this call."}
    return None


def log_ptp(customer_id, ptp_date, amount, payment_method):
    entry = {
        "customer_id": customer_id,
        "ptp_date": ptp_date,
        "amount": amount,
        "payment_method": payment_method,
        "logged_at": date.today().isoformat(),
    }
    ptp_log.setdefault(customer_id, []).append(entry)
    return entry


def log_disposition(disposition, notes="", customer_id=None, call_id=None):
    """Dispositions are logged for EVERY call, including unauthenticated ones
    (wrong person, no input, do-not-call, ...). customer_id is optional."""
    entry = {
        "customer_id": customer_id,
        "disposition": disposition,
        "notes": notes or None,
        "logged_at": date.today().isoformat(),
        "call_id": call_id,
    }
    disposition_log.setdefault(customer_id or "unknown", []).append(entry)
    return entry


def log_escalation(customer_id, reason, priority="medium"):
    ticket = {
        "ticket_id": f"ESC-{len(escalation_log) + 1001}",
        "customer_id": customer_id,
        "reason": reason,
        "priority": priority,
        "created_at": date.today().isoformat(),
    }
    escalation_log.setdefault(customer_id, []).append(ticket)
    return ticket


def send_payment_link(customer_id, channel):
    event = {
        "customer_id": customer_id,
        "channel": channel,
        "link_ref": f"PL-{len(payment_link_log) + 5001}",
        "status": "delivered",
        "sent_at": date.today().isoformat(),
        "provider": "mock-sms-gateway",
    }
    payment_link_log.append(event)
    return event
