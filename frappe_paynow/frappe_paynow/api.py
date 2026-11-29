import re

import frappe
from frappe.utils import flt

from frappe_paynow.frappe_paynow.paynow_client import PaynowError, PaynowHashError

CID_RE = re.compile(r"^[A-Z][0-9]{6}[A-Z]$")
ZW_MOBILE_RE = re.compile(r"^07[0-9]{8}$")
PAYMENT_METHODS = frozenset({"EcoCash", "OneMoney", "Bank / Card"})


@frappe.whitelist(allow_guest=True)
def submit_payment(
    customer_payment_id: str,
    amount: float,
    currency: str,
    payment_method: str,
    payer_phone: str = "",
    payer_email: str = "",
    description: str = "",
):
    cid = (customer_payment_id or "").strip().upper()
    if not CID_RE.fullmatch(cid):
        frappe.throw("Unable to process payment. Please verify your Customer Payment ID and payment details.")

    customer = frappe.db.get_value(
        "Customer", {"paynow_customer_id": cid, "disabled": 0}, ["name", "default_currency"], as_dict=True
    )
    if not customer:
        frappe.throw("Unable to process payment. Please verify your Customer Payment ID and payment details.")

    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw("Please enter a valid positive payment amount.")

    currency = (currency or "").strip().upper()
    payment_method = (payment_method or "").strip()
    if payment_method not in PAYMENT_METHODS:
        frappe.throw("Unsupported payment method.")

    phone = re.sub(r"\s+", "", payer_phone or "")
    if payment_method in ("EcoCash", "OneMoney"):
        if not ZW_MOBILE_RE.match(phone):
            frappe.throw("Mobile number must be exactly 10 digits starting with 07 (e.g. 0771234567).")

    mappings = frappe.get_all(
        "Paynow Journal Mapping",
        filters={"currency": currency, "payment_method": payment_method, "enabled": 1},
        fields=["name", "company", "merchant"],
        limit=1,
    )
    if not mappings:
        frappe.throw(f"Payment method {payment_method} ({currency}) is not currently configured.")

    m = mappings[0]
    tx = frappe.get_doc({
        "doctype": "Paynow Transaction",
        "company": m.company,
        "customer": customer.name,
        "customer_payment_id": cid,
        "merchant": m.merchant,
        "currency": currency,
        "payment_method": payment_method,
        "amount": amt,
        "payer_phone": phone,
        "payer_email": (payer_email or "").strip(),
        "description": (description or "")[:120],
    })
    tx.insert(ignore_permissions=True)
    tx.initiate_paynow()
    tx.reload()
    if payment_method == "Bank / Card" and not tx.redirect_url:
        frappe.throw("Paynow did not return a card checkout redirect URL. Please verify your Paynow Merchant credentials.")
    if payment_method in ("EcoCash", "OneMoney") and not tx.poll_url:
        frappe.throw("Paynow did not return a mobile checkout status URL. Please verify your Paynow Merchant configuration.")
    frappe.db.commit()

    return {
        "reference": tx.name,
        "access_token": tx.access_token,
        "redirect_url": tx.redirect_url if payment_method == "Bank / Card" else "",
        "status_url": f"/paynow/status?token={tx.access_token}",
    }


@frappe.whitelist(allow_guest=True)
def callback(**kwargs):
    raw_payload = dict(frappe.form_dict or kwargs)
    post = {
        str(key).lower(): value
        for key, value in raw_payload.items()
        if str(key).lower() not in {"cmd", "merchant"}
    }
    reference = (post.get("reference") or "").strip()
    tx_name = frappe.db.get_value("Paynow Transaction", {"gateway_reference": reference}, "name")
    if not tx_name and frappe.db.exists("Paynow Transaction", reference):
        tx_name = reference
    if not reference or not tx_name:
        frappe.local.response["http_status_code"] = 404
        return "Unknown transaction"

    tx = frappe.get_doc("Paynow Transaction", tx_name)
    try:
        tx.process_paynow_payload(post, source="callback", verify_with_poll=True)
        frappe.db.commit()
        return "OK"
    except PaynowHashError:
        frappe.local.response["http_status_code"] = 400
        return "Invalid hash"
    except (PaynowError, frappe.ValidationError):
        frappe.local.response["http_status_code"] = 400
        return "Validation failed"
