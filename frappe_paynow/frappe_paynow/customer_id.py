import re
import secrets
import string

import frappe

CID_PATTERN = re.compile(r"^[A-Z][0-9]{6}[A-Z]$")
UPPER_LETTERS = string.ascii_uppercase
DIGITS = string.digits


def generate_customer_payment_id() -> str:
    first = secrets.choice(UPPER_LETTERS)
    middle = "".join(secrets.choice(DIGITS) for _ in range(6))
    last = secrets.choice(UPPER_LETTERS)
    return f"{first}{middle}{last}"


def generate_unique_customer_payment_id(max_attempts: int = 50) -> str:
    for _ in range(max_attempts):
        candidate = generate_customer_payment_id()
        if not frappe.db.exists("Customer", {"paynow_customer_id": candidate}):
            return candidate
    frappe.throw("Unable to allocate a unique Customer Payment ID.")


def assign_customer_payment_id(doc, method=None):
    """Assign an eight-character Customer Payment ID before insertion."""
    if not doc.get("paynow_customer_id"):
        doc.paynow_customer_id = generate_unique_customer_payment_id()
    elif not CID_PATTERN.fullmatch(doc.paynow_customer_id):
        frappe.throw("Customer Payment ID must contain a letter, six digits, and a final letter (for example R127645T).")


def prevent_manual_id_change(doc, method=None):
    """Prevent non-managers from altering Customer Payment IDs after creation."""
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.get("allow_paynow_id_write"):
        return
    old = doc.get_doc_before_save()
    if old and old.get("paynow_customer_id") and (
        old.get("paynow_customer_id") != doc.get("paynow_customer_id")
    ):
        if "System Manager" not in frappe.get_roles():
            frappe.throw("Customer Payment ID is permanent and cannot be modified.")


def sync_student_customer_id(doc, method=None):
    """When school (frappe_learnflow) Student is created/updated, ensure linked Customer & sync ID."""
    if not frappe.db.exists("DocType", "Customer"):
        return

    customer_name = doc.get("customer")
    if not customer_name:
        # Try matching existing Customer by student_name or full_name or create one
        full_name = (
            doc.get("student_name")
            or doc.get("full_name")
            or f"{doc.get('first_name') or ''} {doc.get('last_name') or ''}".strip()
            or doc.name
        )
        existing = frappe.db.get_value("Customer", {"customer_name": full_name}, "name")
        if existing:
            customer_name = existing
        else:
            cust_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "Individual"
            territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
            cust_vals = {
                "doctype": "Customer",
                "customer_name": full_name,
                "customer_type": "Individual",
                "customer_group": cust_group,
            }
            if territory:
                cust_vals["territory"] = territory
            cust = frappe.get_doc(cust_vals)
            cust.insert(ignore_permissions=True)
            customer_name = cust.name
        if doc.meta.has_field("customer"):
            frappe.db.set_value(doc.doctype, doc.name, "customer", customer_name, update_modified=False)

    cid = frappe.db.get_value("Customer", customer_name, "paynow_customer_id")
    if not cid:
        cid = generate_unique_customer_payment_id()
        frappe.db.set_value("Customer", customer_name, "paynow_customer_id", cid, update_modified=False)

    if doc.meta.has_field("paynow_customer_id") and doc.get("paynow_customer_id") != cid:
        frappe.db.set_value(doc.doctype, doc.name, "paynow_customer_id", cid, update_modified=False)
