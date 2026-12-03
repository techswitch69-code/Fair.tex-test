"""JazzCash hosted checkout (Page Redirection).

One JazzCash page lets the customer pay by JazzCash wallet, debit/credit card or
OTC voucher. We POST a signed form; JazzCash redirects the customer back to our
ReturnURL and also POSTs an IPN, both carrying pp_SecureHash which we re-compute.

Secure hash (per JazzCash guide): take every non-empty request field whose name
starts with `pp_`/`ppmpf_` EXCEPT pp_SecureHash, sort by field name, join the
VALUES with '&', prepend the Integrity Salt, and HMAC-SHA256 that string using
the Integrity Salt as the key (lower-case hex).

⚠️  Confirm this formula, the field set, pp_TxnType and the endpoints against your
current JazzCash merchant integration guide, and test in sandbox first.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta

from .base import CallbackResult, Checkout, PaymentGateway

_SANDBOX = "https://sandbox.jazzcash.com.pk/CustomerPortal/transactionmanagement/merchantform/"
_LIVE = "https://payments.jazzcash.com.pk/CustomerPortal/transactionmanagement/merchantform/"


class JazzCashGateway(PaymentGateway):
    code = "jazzcash"
    label = "JazzCash"
    channels = ("JazzCash wallet", "Debit/Credit card", "OTC")

    def __init__(self, *, merchant_id: str | None, password: str | None,
                 integrity_salt: str | None, live: bool = False):
        self._mid = (merchant_id or "").strip()
        self._pwd = (password or "").strip()
        self._salt = (integrity_salt or "").strip()
        self._url = _LIVE if live else _SANDBOX

    def is_configured(self) -> bool:
        return bool(self._mid and self._pwd and self._salt)

    def _secure_hash(self, fields: dict[str, str]) -> str:
        # non-empty pp_/ppmpf_ fields, excluding the hash itself, sorted by key
        items = sorted(
            (k, v) for k, v in fields.items()
            if k != "pp_SecureHash" and v not in (None, "")
            and (k.startswith("pp_") or k.startswith("ppmpf_"))
        )
        message = self._salt + "".join("&" + str(v) for _, v in items)
        return hmac.new(self._salt.encode(), message.encode(), hashlib.sha256).hexdigest()

    def build_checkout(self, *, order_ref, amount_pkr, return_url, description,
                       customer_email=None, customer_mobile=None) -> Checkout:
        if not self.is_configured():
            raise RuntimeError("JazzCash is not configured")
        now = datetime.now()
        fields: dict[str, str] = {
            "pp_Version": "1.1",
            "pp_TxnType": "MPAY",          # hosted page (wallet/card/OTC)
            "pp_Language": "EN",
            "pp_MerchantID": self._mid,
            "pp_Password": self._pwd,
            "pp_TxnRefNo": order_ref,
            "pp_Amount": str(int(amount_pkr) * 100),  # paisa, integer
            "pp_TxnCurrency": "PKR",
            "pp_TxnDateTime": now.strftime("%Y%m%d%H%M%S"),
            "pp_BillReference": order_ref,
            "pp_Description": (description or "FairTax payment")[:200],
            "pp_TxnExpiryDateTime": (now + timedelta(hours=2)).strftime("%Y%m%d%H%M%S"),
            "pp_ReturnURL": return_url,
            "ppmpf_1": (customer_mobile or "")[:50],
            "ppmpf_2": (customer_email or "")[:100],
        }
        fields["pp_SecureHash"] = self._secure_hash(fields)
        return Checkout(provider=self.code, action_url=self._url, fields=fields)

    def verify_callback(self, data: dict[str, str]) -> CallbackResult:
        received = data.get("pp_SecureHash", "")
        expected = self._secure_hash(data)
        ok = bool(received) and hmac.compare_digest(received.lower(), expected.lower())
        code = (data.get("pp_ResponseCode") or "").strip()
        return CallbackResult(
            ok=ok,
            success=ok and code == "000",
            order_ref=data.get("pp_TxnRefNo"),
            gateway_txn=data.get("pp_RetreivalReferenceNo") or data.get("pp_AuthCode"),
            raw_status=code,
            message=data.get("pp_ResponseMessage"),
        )
