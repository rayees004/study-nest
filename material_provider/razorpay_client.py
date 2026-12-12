import base64
import hashlib
import hmac
import json
from urllib import error, request

from django.conf import settings


class RazorpayError(Exception):
    """Base error for Razorpay API and signature failures."""


class RazorpayConfigurationError(RazorpayError):
    """Raised when Razorpay API credentials are missing."""


def _auth_header():
    key_id = getattr(settings, "RAZORPAY_KEY_ID", "").strip()
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "").strip()
    if not key_id or not key_secret:
        raise RazorpayConfigurationError(
            "Razorpay test mode keys are not configured in .env."
        )
    token = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode(
        "ascii"
    )
    return f"Basic {token}"


def _razorpay_request(method, path, payload=None):
    url = f"https://api.razorpay.com/v1{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": _auth_header(),
            "Content-Type": "application/json",
        },
    )
    try:
        with request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
            message = err_json.get("error", {}).get("description") or body
        except json.JSONDecodeError:
            message = body or str(exc)
        raise RazorpayError(f"Razorpay API error ({exc.code}): {message}") from exc
    except error.URLError as exc:
        raise RazorpayError(f"Unable to reach Razorpay: {exc.reason}") from exc


def create_razorpay_order(*, amount_paise, receipt, notes=None, currency="INR"):
    """Create an order via Razorpay Orders API."""
    return _razorpay_request(
        "POST",
        "/orders",
        payload={
            "amount": int(amount_paise),
            "currency": currency,
            "receipt": receipt,
            "notes": notes or {},
        },
    )


def fetch_razorpay_payment(payment_id):
    """Fetch a payment resource from Razorpay Payments API."""
    return _razorpay_request("GET", f"/payments/{payment_id}")


def verify_razorpay_signature(*, order_id, payment_id, signature):
    """Verify Razorpay Checkout HMAC-SHA256 payment signature."""
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "").strip()
    if not key_secret or not order_id or not payment_id or not signature:
        return False
    expected = hmac.new(
        key_secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
