import re
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from frappe_paynow.frappe_paynow.paynow_client import (
    PAYNOW_INITIATE_URL,
    PAYNOW_REMOTE_URL,
    PaynowClient,
    PaynowError,
    PaynowHashError,
    compute_paynow_hash,
)

CID_RE = re.compile(r"^[A-Z][0-9]{6}[A-Z]$")


class TestPaynowClient(TestCase):
    def test_checkout_endpoints_and_payloads_match_payment_journey(self):
        client = PaynowClient("12345", "test-key")
        with patch.object(client, "_post_form", return_value={"status": "Ok"}) as post:
            client.initiate_web_transaction(
                "R127645T-PNW-1", 10, "https://merchant.test/return", "https://merchant.test/result"
            )
            self.assertEqual(post.call_args.args[0], PAYNOW_INITIATE_URL)
            self.assertNotIn("method", post.call_args.args[1])

            client.initiate_mobile_transaction(
                "R127645T-PNW-2",
                10,
                "0771111111",
                "ecocash",
                "https://merchant.test/return",
                "https://merchant.test/result",
                auth_email="merchant@example.com",
            )
            self.assertEqual(post.call_args.args[0], PAYNOW_REMOTE_URL)
            self.assertEqual(post.call_args.args[1]["method"], "ecocash")
            self.assertEqual(post.call_args.args[1]["phone"], "0771111111")

    def test_poll_rejects_non_paynow_hosts(self):
        client = PaynowClient("12345", "test-key")
        with self.assertRaises(PaynowError):
            client.poll_transaction("https://example.com/not-paynow")


class TestFrappePaynow(FrappeTestCase):
    def _make_customer(self, name):
        cust_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "Individual"
        territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
        vals = {
            "doctype": "Customer",
            "customer_name": name,
            "customer_type": "Individual",
            "customer_group": cust_group,
        }
        if territory:
            vals["territory"] = territory
        return frappe.get_doc(vals).insert(ignore_permissions=True)

    def test_01_customer_id_auto_generated_and_format(self):
        cust = self._make_customer("Paynow Frappe Test Customer")
        self.assertRegex(cust.paynow_customer_id, CID_RE)

    def test_02_transaction_hash_and_idempotent_payment_entry(self):
        company = frappe.defaults.get_defaults().get("company") or frappe.get_all("Company", pluck="name")[0]
        currency = frappe.db.get_value("Company", company, "default_currency") or "USD"
        cash_acc = frappe.db.get_value("Company", company, "default_cash_account") or frappe.get_all(
            "Account", filters={"company": company, "account_type": "Cash", "is_group": 0}, pluck="name"
        )[0]

        cust = self._make_customer("Paynow Payment Customer")

        merchant = frappe.get_doc({
            "doctype": "Paynow Merchant",
            "merchant_name": f"Test Merchant {frappe.generate_hash(length=6)}",
            "company": company,
            "currency": currency,
            "mode": "Test",
            "test_auth_email": "merchant@example.com",
            "integration_id": "12345",
            "integration_key": "secret-key-frappe",
            "enabled": 1,
        }).insert(ignore_permissions=True)

        mapping_name = f"{company}-{currency}-EcoCash"
        if frappe.db.exists("Paynow Journal Mapping", mapping_name):
            frappe.db.set_value("Paynow Journal Mapping", mapping_name, "merchant", merchant.name)
            frappe.db.set_value("Paynow Journal Mapping", mapping_name, "account", cash_acc)
            frappe.db.set_value("Paynow Journal Mapping", mapping_name, "enabled", 1)
        else:
            frappe.get_doc({
                "doctype": "Paynow Journal Mapping",
                "company": company,
                "merchant": merchant.name,
                "currency": currency,
                "payment_method": "EcoCash",
                "account": cash_acc,
                "enabled": 1,
            }).insert(ignore_permissions=True)

        tx = frappe.get_doc({
            "doctype": "Paynow Transaction",
            "company": company,
            "customer": cust.name,
            "customer_payment_id": cust.paynow_customer_id,
            "merchant": merchant.name,
            "currency": currency,
            "payment_method": "EcoCash",
            "amount": 50.0,
            "payer_phone": "0771234567",
        }).insert(ignore_permissions=True)

        payload = {
            "reference": tx.name,
            "paynowreference": "PNFRAPPE01",
            "amount": "50.00",
            "status": "Paid",
        }
        payload["hash"] = compute_paynow_hash(payload, "secret-key-frappe")

        tx.process_paynow_payload(payload, source="poll", verify_with_poll=False)
        tx.reload()
        self.assertEqual(tx.status, "Posted", tx.failure_reason)
        self.assertTrue(tx.payment_entry)
        pe1 = tx.payment_entry

        # Duplicate callback must not create a second Payment Entry
        tx.process_paynow_payload(payload, source="callback", verify_with_poll=False)
        tx.reload()
        self.assertEqual(tx.payment_entry, pe1)

        # Forged hash rejected
        with self.assertRaises(PaynowHashError):
            tx.process_paynow_payload({"reference": tx.name, "status": "Paid", "hash": "BAD"}, source="callback", verify_with_poll=False)

    def test_03_school_student_sync_and_portal_payment(self):
        if not frappe.db.exists("DocType", "Student"):
            self.skipTest("school app not installed on this site")

        from frappe_paynow.frappe_paynow.api import submit_payment

        company = frappe.defaults.get_defaults().get("company") or frappe.get_all("Company", pluck="name")[0]
        currency = frappe.db.get_value("Company", company, "default_currency") or "USD"
        cash_acc = frappe.db.get_value("Company", company, "default_cash_account") or frappe.get_all(
            "Account", filters={"company": company, "account_type": "Cash", "is_group": 0}, pluck="name"
        )[0]

        cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
        if not cost_center:
            cost_center = frappe.get_doc({
                "doctype": "Cost Center",
                "cost_center_name": "Main School",
                "company": company,
                "is_group": 0,
            }).insert(ignore_permissions=True).name

        student_class = frappe.db.get_value("Student Class", {}, "name")
        if not student_class:
            student_class = frappe.get_doc({
                "doctype": "Student Class",
                "class_name": f"Form 1 {frappe.generate_hash(length=4)}",
            }).insert(ignore_permissions=True).name

        student = frappe.get_doc({
            "doctype": "Student",
            "first_name": "Tariro",
            "last_name": f"Moyo{frappe.generate_hash(length=4)}",
            "school": cost_center,
            "student_class": student_class,
        }).insert(ignore_permissions=True)

        student.reload()
        self.assertTrue(student.get("customer"), "Student should auto-link to a Customer")
        self.assertRegex(student.get("paynow_customer_id") or "", CID_RE)
        cust_cid = frappe.db.get_value("Customer", student.customer, "paynow_customer_id")
        self.assertEqual(student.paynow_customer_id, cust_cid)

        merchant = frappe.get_doc({
            "doctype": "Paynow Merchant",
            "merchant_name": f"School Merchant {frappe.generate_hash(length=6)}",
            "company": company,
            "currency": currency,
            "mode": "Test",
            "test_auth_email": "school@example.com",
            "integration_id": "12345",
            "integration_key": "secret-key-school",
            "enabled": 1,
        }).insert(ignore_permissions=True)

        if not frappe.db.exists("Paynow Journal Mapping", f"{company}-{currency}-OneMoney"):
            frappe.get_doc({
                "doctype": "Paynow Journal Mapping",
                "company": company,
                "merchant": merchant.name,
                "currency": currency,
                "payment_method": "OneMoney",
                "account": cash_acc,
                "enabled": 1,
            }).insert(ignore_permissions=True)

        with patch(
            "frappe_paynow.frappe_paynow.doctype.paynow_transaction.paynow_transaction.PaynowTransaction.initiate_paynow",
            autospec=True,
        ):
            from frappe_paynow.frappe_paynow.doctype.paynow_transaction.paynow_transaction import PaynowTransaction

            PaynowTransaction.initiate_paynow.side_effect = lambda tx: tx.db_set(
                {"status": "Pending", "poll_url": "https://www.paynow.co.zw/interface/checkpayment/test"}
            )
            res = submit_payment(
                customer_payment_id=student.paynow_customer_id,
                amount=120.0,
                currency=currency,
                payment_method="OneMoney",
                payer_phone="0771234567",
                description="Term 1 Tuition",
            )

        self.assertTrue(res.get("reference"))
        tx_cust = frappe.db.get_value("Paynow Transaction", res["reference"], "customer")
        self.assertEqual(tx_cust, student.customer)

    def test_04_duplicate_callback_idempotency_and_failed_status(self):
        from frappe_paynow.frappe_paynow.api import callback
        tx_name = frappe.db.get_value("Paynow Transaction", {"docstatus": ["!=", 2]}, "name")
        if not tx_name:
            return
        tx = frappe.get_doc("Paynow Transaction", tx_name)
        pe_before = frappe.db.count("Payment Entry", {"reference_no": tx.name})
        # Calling callback with invalid/missing hash must not create a duplicate Payment Entry
        try:
            callback(reference=tx.name, status="Failed", hash="invalid")
        except Exception:
            pass
        self.assertEqual(frappe.db.count("Payment Entry", {"reference_no": tx.name}), pe_before)

    def test_05_invalid_customer_id_is_rejected(self):
        from frappe_paynow.frappe_paynow.api import submit_payment
        with self.assertRaises(Exception):
            submit_payment(
                customer_payment_id="NOT-VALID",
                amount=50.0,
                currency="EUR",
                payment_method="OneMoney",
                payer_phone="0771234567",
            )
