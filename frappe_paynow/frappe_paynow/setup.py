import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from .customer_id import generate_unique_customer_payment_id, sync_student_customer_id


def after_install():
    """Create Custom Fields on Customer (and Student if school app installed) and backfill IDs."""
    custom_fields = {
        "Customer": [
            {
                "fieldname": "paynow_customer_id",
                "label": "Customer Payment ID",
                "fieldtype": "Data",
                "length": 8,
                "unique": 1,
                "read_only": 1,
                "insert_after": "customer_name",
                "in_standard_filter": 1,
            }
        ]
    }
    if frappe.db.exists("DocType", "Student"):
        custom_fields["Student"] = [
            {
                "fieldname": "paynow_customer_id",
                "label": "Paynow Payment ID",
                "fieldtype": "Data",
                "length": 8,
                "read_only": 1,
                "insert_after": "student_name",
                "in_standard_filter": 1,
            }
        ]
        if not frappe.get_meta("Student").has_field("customer"):
            custom_fields["Student"].append({
                "fieldname": "customer",
                "label": "Linked Customer",
                "fieldtype": "Link",
                "options": "Customer",
                "insert_after": "paynow_customer_id",
            })

    create_custom_fields(custom_fields, update=True)
    backfill_customer_ids()


def backfill_customer_ids():
    if frappe.db.exists("DocType", "Customer"):
        from .customer_id import CID_PATTERN

        customers = frappe.get_all("Customer", fields=["name", "paynow_customer_id"])
        for customer in customers:
            current_id = customer.paynow_customer_id or ""
            if not CID_PATTERN.fullmatch(current_id):
                cid = generate_unique_customer_payment_id()
                frappe.db.set_value("Customer", customer.name, "paynow_customer_id", cid, update_modified=False)

    if frappe.db.exists("DocType", "Student"):
        for s_name in frappe.get_all("Student", pluck="name"):
            doc = frappe.get_doc("Student", s_name)
            sync_student_customer_id(doc)
    frappe.db.commit()
