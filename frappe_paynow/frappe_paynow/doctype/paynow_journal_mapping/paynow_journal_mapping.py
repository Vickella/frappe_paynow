import frappe
from frappe.model.document import Document


class PaynowJournalMapping(Document):
    def validate(self):
        if self.merchant and self.currency:
            m_curr = frappe.db.get_value("Paynow Merchant", self.merchant, "currency")
            if m_curr and m_curr != self.currency:
                frappe.throw(
                    f"Currency mismatch: Paynow Merchant '{self.merchant}' is configured for {m_curr}, "
                    f"not {self.currency}. Select a {self.currency} Paynow Merchant Integration."
                )
        if self.account and self.currency:
            acc_curr = frappe.db.get_value("Account", self.account, "account_currency")
            if acc_curr and acc_curr != self.currency:
                frappe.throw(
                    f"Account currency mismatch: Account '{self.account}' uses {acc_curr}, "
                    f"but mapping currency is {self.currency}."
                )
