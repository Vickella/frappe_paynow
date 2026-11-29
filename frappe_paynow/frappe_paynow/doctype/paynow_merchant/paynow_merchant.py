import frappe
from frappe.model.document import Document


class PaynowMerchant(Document):
    def validate(self):
        if (self.min_amount or 0) < 0:
            frappe.throw("Minimum amount cannot be negative.")
        if self.max_amount and self.max_amount < (self.min_amount or 0):
            frappe.throw("Maximum amount must be greater than or equal to minimum amount.")
