import hashlib
import hmac
from urllib.parse import parse_qs, urlencode, urlparse

import requests

PAYNOW_INITIATE_URL = "https://www.paynow.co.zw/interface/initiatetransaction"
PAYNOW_REMOTE_URL = "https://www.paynow.co.zw/interface/remotetransaction"
PAYNOW_HOSTS = frozenset({"paynow.co.zw", "www.paynow.co.zw"})

PAID_STATUSES = frozenset({"paid", "awaiting delivery", "delivered"})
PENDING_STATUSES = frozenset({"created", "sent"})
CANCELLED_STATUSES = frozenset({"cancelled", "disputed"})
FAILED_STATUSES = frozenset({"failed", "error"})


class PaynowError(Exception):
    """Raised on Paynow API communication or validation errors."""


class PaynowHashError(PaynowError):
    """Raised when Paynow SHA-512 signature verification fails."""


def compute_paynow_hash(values: dict, integration_key: str) -> str:
    if not integration_key:
        raise PaynowError("Integration key is required to compute Paynow hash.")
    parts = [
        "" if v is None else str(v)
        for k, v in values.items()
        if str(k).lower() != "hash"
    ]
    parts.append(integration_key)
    return hashlib.sha512("".join(parts).encode("utf-8")).hexdigest().upper()


def verify_paynow_hash(values: dict, integration_key: str) -> bool:
    received = str(values.get("hash") or values.get("Hash") or "").strip().upper()
    if not received or not integration_key:
        return False
    expected = compute_paynow_hash(values, integration_key)
    return hmac.compare_digest(received, expected)


def parse_paynow_response(body: str) -> dict:
    if not body or not isinstance(body, str):
        return {}
    parsed = parse_qs(body.strip(), keep_blank_values=True)
    return {k.lower(): v[0] if v else "" for k, v in parsed.items()}


def normalize_paynow_status(raw_status: str) -> str:
    status = (raw_status or "").strip().lower()
    if status in PAID_STATUSES:
        return "paid"
    if status in PENDING_STATUSES:
        return "pending"
    if status in CANCELLED_STATUSES:
        return "cancelled"
    if status in FAILED_STATUSES:
        return "failed"
    return "unknown"


class PaynowClient:
    """Stateless HTTP client for Paynow Zimbabwe."""

    def __init__(self, integration_id: str, integration_key: str, timeout=(5, 20)):
        self.integration_id = str(integration_id or "").strip()
        self.integration_key = str(integration_key or "").strip()
        self.timeout = timeout
        if not self.integration_id or not self.integration_key:
            raise PaynowError("Paynow integration ID and key are required.")

    def initiate_web_transaction(
        self,
        reference: str,
        amount: float,
        return_url: str,
        result_url: str,
        additional_info: str = "",
        auth_email: str = "",
        auth_phone: str = "",
        auth_name: str = "",
    ) -> dict:
        payload = {
            "id": self.integration_id,
            "reference": reference,
            "amount": f"{amount:.2f}",
            "additionalinfo": additional_info or "",
            "returnurl": return_url,
            "resulturl": result_url,
            "authemail": auth_email or "",
            "authphone": auth_phone or "",
            "authname": auth_name or "",
            "status": "Message",
        }
        payload["hash"] = compute_paynow_hash(payload, self.integration_key)
        return self._post_form(PAYNOW_INITIATE_URL, payload)

    def initiate_mobile_transaction(
        self,
        reference: str,
        amount: float,
        phone: str,
        method: str,
        return_url: str,
        result_url: str,
        additional_info: str = "",
        auth_email: str = "",
    ) -> dict:
        payload = {
            "id": self.integration_id,
            "reference": reference,
            "amount": f"{amount:.2f}",
            "additionalinfo": additional_info or "",
            "returnurl": return_url,
            "resulturl": result_url,
            "authemail": auth_email or "",
            "phone": phone,
            "method": method,
            "status": "Message",
        }
        payload["hash"] = compute_paynow_hash(payload, self.integration_key)
        return self._post_form(PAYNOW_REMOTE_URL, payload)

    def poll_transaction(self, poll_url: str) -> dict:
        parsed_url = urlparse(poll_url or "")
        if parsed_url.scheme != "https" or (parsed_url.hostname or "").lower() not in PAYNOW_HOSTS:
            raise PaynowError("Invalid Paynow poll URL.")
        try:
            resp = requests.post(poll_url, data={}, timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise PaynowError(f"Paynow poll failed: {exc}") from exc

        data = parse_paynow_response(resp.text)
        if not data:
            raise PaynowError("Empty response from Paynow poll endpoint.")
        if not verify_paynow_hash(data, self.integration_key):
            raise PaynowHashError("Paynow poll response hash verification failed.")
        return data

    def _post_form(self, url: str, payload: dict) -> dict:
        try:
            resp = requests.post(
                url,
                data=urlencode(payload),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=self.timeout,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise PaynowError(f"Paynow connection error: {exc}") from exc

        data = parse_paynow_response(resp.text)
        if not data:
            raise PaynowError("Empty response received from Paynow.")
        response_status = (data.get("status") or "").strip().lower()
        if response_status == "error":
            raise PaynowError(f"Paynow rejected transaction: {data.get('error') or 'Unknown error'}")
        if not verify_paynow_hash(data, self.integration_key):
            raise PaynowHashError("Paynow initiation response hash verification failed.")
        if response_status != "ok":
            raise PaynowError(f"Unexpected Paynow response status: {data.get('status') or 'missing'}")
        return data
