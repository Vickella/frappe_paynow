import frappe

no_cache = 1


def get_context(context):
    token = (frappe.form_dict.get("token") or "").strip()
    tx_name = frappe.db.get_value("Paynow Transaction", {"access_token": token}, "name") if token else None
    tx = frappe.get_doc("Paynow Transaction", tx_name) if tx_name else None

    if tx and tx.status == "Pending" and tx.poll_url:
        try:
            from frappe_paynow.frappe_paynow.paynow_client import PaynowClient

            merchant = frappe.get_doc("Paynow Merchant", tx.merchant)
            client = PaynowClient(merchant.integration_id, merchant.get_password("integration_key"))
            data = client.poll_transaction(tx.poll_url)
            tx.process_paynow_payload(data, source="poll", verify_with_poll=False)
            frappe.db.commit()
            tx.reload()
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Paynow Status Page Poll Error: {tx.name}")

    context.tx = tx
    context.title = "Payment Status — Paynow"
