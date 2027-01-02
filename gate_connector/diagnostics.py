"""Local diagnostics never include raw exceptions, URLs or request fields."""
import json
import sys


REASONS = frozenset({
    "malformed_packet", "grant_unavailable", "signed_operation_rejected", "policy_denied",
    "credential_unavailable", "journal_unavailable", "conflict", "duplicate_unknown",
    "duplicate_completed", "quota_exhausted", "budget_missing_history", "budget_exhausted",
    "usd_per_request", "usd_per_24h", "usd_per_30d", "usd_total", "usd_history",
    "media_approval", "media_quote", "media_daily", "media_access",
})


def event(code, **counters):
    # One write per decision, including when several workers share stderr.
    try:
        sys.stderr.write(json.dumps({"event": code, **counters}, sort_keys=True) + "\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        # A broken log sink must never change a policy or delivery decision.
        pass


def rejected(reason):
    """Do not accept arbitrary metadata, even a request ID or exception message."""
    if type(reason) is not str or reason not in REASONS:
        reason = "denied"
    event("request_rejected", reason=reason)
