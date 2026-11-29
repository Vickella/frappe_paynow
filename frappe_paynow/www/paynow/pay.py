import json

import frappe

no_cache = 1


def get_context(context):
    context.title = "Make a Payment — Paynow"
    mappings = frappe.get_all(
        "Paynow Journal Mapping",
        filters={"enabled": 1},
        fields=["currency", "payment_method"],
    )
    context.currencies = sorted({m.currency for m in mappings}) or ["USD", "ZWG"]
    context.methods = sorted({m.payment_method for m in mappings}) or ["EcoCash", "OneMoney", "Bank / Card"]
    options = {}
    for mapping in mappings:
        options.setdefault(mapping.currency, []).append(mapping.payment_method)
    context.payment_options_json = json.dumps(
        {currency: sorted(set(methods)) for currency, methods in options.items()},
        separators=(",", ":"),
    )
