app_name = "frappe_paynow"
app_title = "Frappe Paynow"
app_publisher = "Frappe Paynow Contributors"
app_description = "Paynow Zimbabwe payment gateway for Frappe and ERPNext"
app_email = ""
app_license = "mit"
required_apps = ["frappe", "erpnext"]

web_include_js = ["/assets/frappe_paynow/js/paynow_login_button.js"]

after_install = "frappe_paynow.frappe_paynow.setup.after_install"
after_migrate = "frappe_paynow.frappe_paynow.setup.after_install"

doc_events = {
    "Customer": {
        "before_insert": "frappe_paynow.frappe_paynow.customer_id.assign_customer_payment_id",
        "on_update": "frappe_paynow.frappe_paynow.customer_id.prevent_manual_id_change",
    },
    "Student": {
        "after_insert": "frappe_paynow.frappe_paynow.customer_id.sync_student_customer_id",
        "on_update": "frappe_paynow.frappe_paynow.customer_id.sync_student_customer_id",
    },
}

scheduler_events = {
    "cron": {
        "*/5 * * * *": [
            "frappe_paynow.frappe_paynow.doctype.paynow_transaction.paynow_transaction.poll_pending_transactions"
        ]
    }
}
