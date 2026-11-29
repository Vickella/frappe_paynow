import math
import re
import secrets

import frappe
from frappe.model.document import Document
from frappe.utils import flt, get_url, nowdate

from frappe_paynow.frappe_paynow.paynow_client import (
    PaynowClient,
    PaynowHashError,
    normalize_paynow_status,
    verify_paynow_hash,
)

ZW_MOBILE_RE = re.compile(r"^07[0-9]{8}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CID_RE = re.compile(r"^[A-Z][0-9]{6}[A-Z]$")
PAYMENT_METHODS = frozenset({"EcoCash", "OneMoney", "Bank / Card"})


class PaynowTransaction(Document):
    def before_insert(self):
        if not self.access_token:
            self.access_token = secrets.token_urlsafe(32)
        if not self.student and frappe.db.exists("DocType", "Student"):
            if frappe.get_meta("Student").has_field("customer"):
                student_name = frappe.db.get_value("Student", {"customer": self.customer}, "name")
                if student_name:
                    self.student = student_name

    def validate(self):
        if not math.isfinite(self.amount or 0) or (self.amount or 0) <= 0:
            frappe.throw("Payment amount must be a positive number.")
        if self.payment_method not in PAYMENT_METHODS:
            frappe.throw("Unsupported payment method.")
        if not CID_RE.fullmatch(self.customer_payment_id or ""):
            frappe.throw("Invalid Customer Payment ID.")
        if self.payer_phone and not ZW_MOBILE_RE.match(self.payer_phone):
            frappe.throw("Mobile number must be exactly 10 digits starting with 07 (e.g. 0771234567).")
        if self.payment_method in ("EcoCash", "OneMoney") and not self.payer_phone:
            frappe.throw(f"Mobile number is required for {self.payment_method}.")
        if self.payer_email and (len(self.payer_email) > 120 or not EMAIL_RE.match(self.payer_email)):
            frappe.throw("Invalid payer email address.")

    def initiate_paynow(self):
        merchant = frappe.get_doc("Paynow Merchant", self.merchant)
        if not merchant.enabled:
            frappe.throw("Selected Paynow Merchant is disabled.")
        if self.amount < (merchant.min_amount or 0) or (merchant.max_amount and self.amount > merchant.max_amount):
            frappe.throw(f"Amount must be between {merchant.min_amount} and {merchant.max_amount}.")

        client = PaynowClient(merchant.integration_id, merchant.get_password("integration_key"))
        return_url = get_url(f"/paynow/status?token={self.access_token}")
        result_url = get_url("/api/method/frappe_paynow.frappe_paynow.api.callback")
        gateway_reference = f"{self.customer_payment_id}-{self.name}"
        info = f"Customer Payment ID: {self.customer_payment_id}"
        if self.description:
            info = f"{info} | {self.description[:120]}"
        customer_name = frappe.db.get_value("Customer", self.customer, "customer_name") or ""

        cust_email = frappe.db.get_value("Customer", self.customer, "email_id") or ""
        comp_email = frappe.db.get_value("Company", self.company, "email") or ""
        auth_email = (
            (merchant.mode == "Test" and merchant.test_auth_email)
            or self.payer_email
            or cust_email
            or comp_email
            or ""
        )

        if self.payment_method in ("EcoCash", "OneMoney"):
            if not auth_email:
                frappe.throw("Email address (or Test Mode Merchant Email) is required for mobile checkout.")
            resp = client.initiate_mobile_transaction(
                reference=gateway_reference,
                amount=self.amount,
                phone=self.payer_phone,
                method=self.payment_method.lower(),
                return_url=return_url,
                result_url=result_url,
                additional_info=info,
                auth_email=auth_email,
            )
        else:
            resp = client.initiate_web_transaction(
                reference=gateway_reference,
                amount=self.amount,
                return_url=return_url,
                result_url=result_url,
                additional_info=info,
                auth_email=auth_email,
                auth_name=customer_name,
            )

        self.db_set({
            "status": "Pending",
            "gateway_reference": gateway_reference,
            "poll_url": resp.get("pollurl") or "",
            "redirect_url": resp.get("browserurl") or "",
            "instructions": resp.get("instructions") or "",
            "paynow_reference": resp.get("paynowreference") or "",
            "paynow_status": resp.get("status") or "Ok",
        })
        return resp

    def process_paynow_payload(self, payload: dict, source: str = "callback", verify_with_poll: bool = True):
        # Row lock for idempotent concurrent callback/poll handling
        frappe.db.sql("SELECT name FROM `tabPaynow Transaction` WHERE name=%s FOR UPDATE", (self.name,))
        self.reload()

        payload = {str(key).lower(): value for key, value in payload.items()}
        merchant = frappe.get_doc("Paynow Merchant", self.merchant)
        key = merchant.get_password("integration_key")
        if not verify_paynow_hash(payload, key):
            raise PaynowHashError("Invalid Paynow SHA-512 hash.")

        verified = dict(payload)
        if verify_with_poll and source == "callback" and self.poll_url:
            client = PaynowClient(merchant.integration_id, key)
            verified = client.poll_transaction(self.poll_url)

        ref = (verified.get("reference") or "").strip()
        expected_ref = self.gateway_reference or self.name
        if ref and ref != expected_ref:
            frappe.throw(f"Reference mismatch: expected {expected_ref}, got {ref}")

        if verified.get("amount") not in (None, ""):
            reported_amt = flt(verified.get("amount"), 2)
            if abs(reported_amt - flt(self.amount, 2)) > 0.01:
                self.db_set({"status": "Requires Review", "failure_reason": f"Amount mismatch: {reported_amt}"})
                frappe.throw(f"Amount mismatch: expected {self.amount}, got {reported_amt}")

        if self.status == "Posted" and self.payment_entry:
            return self.status

        raw_status = verified.get("status") or ""
        norm = normalize_paynow_status(raw_status)
        paynow_ref = verified.get("paynowreference") or self.paynow_reference

        if norm == "paid":
            self.db_set({"status": "Confirmed", "paynow_status": raw_status, "paynow_reference": paynow_ref})
            self._create_and_submit_payment_entry()
        elif norm == "cancelled":
            if self.status not in ("Confirmed", "Posted"):
                self.db_set({"status": "Cancelled", "paynow_status": raw_status, "paynow_reference": paynow_ref})
        elif norm == "failed":
            if self.status not in ("Confirmed", "Posted"):
                self.db_set({"status": "Failed", "paynow_status": raw_status, "paynow_reference": paynow_ref})
        else:
            self.db_set({"paynow_status": raw_status, "paynow_reference": paynow_ref})
        return self.status

    def _create_and_submit_payment_entry(self):
        if self.payment_entry:
            if frappe.db.get_value("Payment Entry", self.payment_entry, "docstatus") == 1:
                self.db_set({"status": "Posted", "failure_reason": ""})
                return self.payment_entry

        mapping_name = frappe.db.get_value(
            "Paynow Journal Mapping",
            {
                "company": self.company,
                "merchant": self.merchant,
                "currency": self.currency,
                "payment_method": self.payment_method,
                "enabled": 1,
            },
            "name",
        )
        if not mapping_name:
            self.db_set({"status": "Requires Review", "failure_reason": "Missing active Paynow Journal Mapping."})
            return None

        mapping = frappe.get_doc("Paynow Journal Mapping", mapping_name)
        from erpnext.accounts.party import get_party_account

        mop_name = mapping.mode_of_payment or f"Paynow {self.payment_method}"
        if not frappe.db.exists("Mode of Payment", mop_name):
            mop_doc = frappe.get_doc({
                "doctype": "Mode of Payment",
                "mode_of_payment": mop_name,
                "type": "Bank" if self.payment_method == "Bank / Card" else "General",
                "enabled": 1,
                "accounts": [{"company": self.company, "default_account": mapping.account}],
            })
            mop_doc.insert(ignore_permissions=True)
        if not mapping.mode_of_payment:
            frappe.db.set_value("Paynow Journal Mapping", mapping.name, "mode_of_payment", mop_name)

        receivable_account = get_party_account("Customer", self.customer, self.company)
        pe_dict = {
            "doctype": "Payment Entry",
            "payment_type": "Receive",
            "company": self.company,
            "posting_date": nowdate(),
            "mode_of_payment": mop_name,
            "party_type": "Customer",
            "party": self.customer,
            "paid_from": receivable_account,
            "paid_to": mapping.account,
            "paid_from_account_currency": self.currency,
            "paid_to_account_currency": self.currency,
            "paid_amount": self.amount,
            "received_amount": self.amount,
            "reference_no": self.paynow_reference or self.name,
            "reference_date": nowdate(),
            "custom_remarks": 1,
            "remarks": f"Paynow {self.name} ({self.customer_payment_id})",
        }
        if self.sales_invoice and frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") == 1:
            outstanding = flt(frappe.db.get_value("Sales Invoice", self.sales_invoice, "outstanding_amount"))
            alloc = min(flt(self.amount), outstanding)
            if alloc > 0:
                pe_dict["references"] = [{
                    "reference_doctype": "Sales Invoice",
                    "reference_name": self.sales_invoice,
                    "allocated_amount": alloc,
                }]

        try:
            pe = frappe.get_doc(pe_dict)
            pe.insert(ignore_permissions=True)
            pe.submit()
            self.db_set({
                "payment_entry": pe.name,
                "status": "Posted",
                "failure_reason": "",
            })
            self._sync_school_receipt(pe, mapping)
            return pe.name
        except Exception as exc:
            self.db_set({"status": "Requires Review", "failure_reason": str(exc)})
            frappe.log_error(frappe.get_traceback(), f"Paynow Payment Entry Failed: {self.name}")
            return None

    def _sync_school_receipt(self, pe, mapping):
        """If school (frappe_learnflow) Receipting exists, record a linked Receipting entry without duplicate PE."""
        if not (frappe.db.exists("DocType", "Receipting") and frappe.db.exists("DocType", "Student")):
            return None
        student_id = frappe.db.get_value("Student", {"customer": self.customer}, "name")
        if not student_id:
            return None
        try:
            student_doc = frappe.db.get_value(
                "Student", student_id, ["full_name", "student_class", "section"], as_dict=True
            )
            rec = frappe.get_doc({
                "doctype": "Receipting",
                "student_name": student_id,
                "student_full_name": (student_doc or {}).get("full_name") or "",
                "student_class": (student_doc or {}).get("student_class"),
                "section": (student_doc or {}).get("section"),
                "date": nowdate(),
                "account": mapping.account,
                "currency": self.currency,
                "exchange_rate": 1.0,
                "invoice": [{
                    "invoice_number": self.sales_invoice or "",
                    "invoice_currency": self.currency,
                    "outstanding": flt(self.amount),
                    "allocated": flt(self.amount),
                    "fee_item": f"Paynow {self.payment_method} ({pe.name})",
                }],
            })
            rec.flags.ignore_permissions = True
            rec.flags.skip_payment_entry = True
            rec.insert()
            rec.submit()
            return rec.name
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Paynow Receipting Sync Warning: {self.name}")
            return None


def poll_pending_transactions():
    pending = frappe.get_all(
        "Paynow Transaction",
        filters={"status": "Pending", "poll_url": ["!=", ""]},
        pluck="name",
        limit=50,
    )
    for name in pending:
        try:
            tx = frappe.get_doc("Paynow Transaction", name)
            merchant = frappe.get_doc("Paynow Merchant", tx.merchant)
            client = PaynowClient(merchant.integration_id, merchant.get_password("integration_key"))
            data = client.poll_transaction(tx.poll_url)
            tx.process_paynow_payload(data, source="poll", verify_with_poll=False)
            frappe.db.commit()
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Paynow Cron Poll Error: {name}")
