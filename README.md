# Frappe Paynow

An open-source Paynow Zimbabwe payment gateway for Frappe Framework and ERPNext 15.

It supports Paynow-hosted card and bank checkout, EcoCash and OneMoney mobile-money checkout, verified callbacks, status polling, and automatic ERPNext Payment Entries. Optional school integrations are detected at runtime; plain ERPNext is fully supported.

## Requirements

- Frappe Framework 15
- ERPNext 15
- Python 3.10 or newer
- A Paynow merchant integration configured for each payment method you enable

## Installation

```bash
bench get-app https://github.com/Vickella/frappe_paynow.git
bench --site your-site.local install-app frappe_paynow
bench --site your-site.local migrate
```

Create a **Paynow Merchant** and a **Paynow Journal Mapping** for every company, currency, and payment method you accept. For Paynow test-mode mobile payments, set **Test Mode Merchant Email** to an email address registered on the merchant account.

The public checkout is available at `/paynow/pay`. Customer Payment IDs use the format `A123456Z`.

## Payment journeys

- **EcoCash / OneMoney:** the payer supplies a Zimbabwean mobile number, receives Paynow's handset prompt, and follows progress on the status page.
- **Bank / Card:** the payer is redirected to Paynow's secure hosted checkout to enter card or bank details. This app never handles raw card data.

The Customer Payment ID is included in the Paynow merchant reference and additional information so it can appear in Paynow transaction records and customer-facing proof where supported by Paynow.

## Testing

```bash
bench --site your-site.local run-tests --app frappe_paynow
```

## Security

Paynow response hashes are verified with constant-time comparison. Callback transactions are confirmed by polling Paynow before accounting entries are posted. Do not commit merchant integration keys or real customer data.

## License

MIT
