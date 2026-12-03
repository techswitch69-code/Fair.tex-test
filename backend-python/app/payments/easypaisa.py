"""Easypaisa (Easypay) hosted checkout.

The Easypay hosted page lets the customer pay via Easypaisa mobile account, OTC
token or debit/credit card. We POST a signed form; Easypaisa posts the result to
our postBackURL.

Signature (`merchantHashedReq`): build the request parameters (excluding
merchantHashedReq and empty values), sort by key, join as `k=v&k=v…`, then
HMAC-SHA256 with the merchant Hash Key and base64-encode.

⚠️  Easypaisa's enabled modes and the exact hashing/encryption (some merchant
kits use AES, others HMAC-SHA256) differ by agreement. Confirm against YOUR
current Easypay integration guide and test in sandbox before going live.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timedelta

from .base import CallbackResult, Checkout, PaymentGateway

_STAGING = "https://easypaystg.easypaisa.com.pk/easypay/Index.jsf"
_LIVE = "https://easypay.easypaisa.com.pk/easypay/Index.jsf"


class EasypaisaGateway(PaymentGateway):
    code = "easypaisa"
    label = "Easypaisa"
    channels = ("Easypaisa mobile account", "Debit/Credit card", "OTC")

    def __init__(self, *, store_id: str | None, hash_key: str | None, live: bool = False):
        self._store = (store_id or "").strip()
        self._key = (hash_key or "").strip()
        self._url = _LIVE if live else _STAGING

    def is_configured(self) -> bool:
        return bool(self._store and self._key)

    def _hashed_req(self, params: dict[str, str]) -> str:
        items = sorted((k, v) for k, v in params.items()
                       if k != "merchantHashedReq" and v not in (None, ""))
        message = "&".join(f"{k}={v}" for k, v in items)
        digest = hmac.new(self._key.encode(), message.encode(), hashlib.sha256).digest()
        return base64.b64encode(digest).decode()

    def build_checkout(self, *, order_ref, amount_pkr, return_url, description,
                       customer_email=None, customer_mobile=None) -> Checkout:
        if not self.is_configured():
            raise RuntimeError("Easypaisa is not configured")
        params: dict[str, str] = {
            "storeId": self._store,
            "amount": f"{int(amount_pkr)}.0",
            "postBackURL": return_url,
            "orderRefNum": order_ref,
            "expiryDate": (datetime.now() + timedelta(hours=2)).strftime("%Y%m%d %H%M%S"),
            "autoRedirect": "1",
            "paymentMethod": "",  # blank = let the customer choose on the hosted page
            "emailAddr": (customer_email or "")[:100],
            "mobileNum": (customer_mobile or "")[:20],
        }
        params["merchantHashedReq"] = self._hashed_req(params)
        return Checkout(provider=self.code, action_url=self._url, fields=params)

    def verify_callback(self, data: dict[str, str]) -> CallbackResult:
        # Easypaisa posts back a status + its own signature; re-compute over the
        # returned fields (excluding the signature) and compare.
        received = data.get("merchantHashedReq") or data.get("hashKey") or ""
        expected = self._hashed_req(data)
        ok = bool(received) and hmac.compare_digest(str(received), expected)
        status = (data.get("status") or data.get("transactionStatus") or "").strip().upper()
        return CallbackResult(
            ok=ok,
            success=ok and status in {"PAID", "SUCCESS", "0000", "COMPLETED"},
            order_ref=data.get("orderRefNum") or data.get("orderRefNumber"),
            gateway_txn=data.get("transactionId") or data.get("paymentToken"),
            raw_status=status,
            message=data.get("desc") or data.get("transactionStatus"),
        )
