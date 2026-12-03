"""Gateway interface + shared value objects."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field


@dataclass
class Checkout:
    """A ready-to-submit hosted-checkout form."""
    provider: str
    action_url: str               # provider page the browser POSTs to
    fields: dict[str, str]        # hidden form fields (already signed)
    method: str = "POST"


@dataclass
class CallbackResult:
    """Outcome of verifying a return/IPN from the provider."""
    ok: bool                      # signature verified (trustworthy)
    success: bool                 # payment actually succeeded
    order_ref: str | None = None  # OUR reference we sent (pp_TxnRefNo / orderRefNum)
    gateway_txn: str | None = None
    raw_status: str | None = None
    message: str | None = None


class PaymentGateway(abc.ABC):
    """A hosted-checkout payment provider."""

    code: str = ""
    label: str = ""
    #: payment channels this hosted page offers (for display only)
    channels: tuple[str, ...] = ()

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """True only when all required merchant credentials are present."""

    @abc.abstractmethod
    def build_checkout(
        self,
        *,
        order_ref: str,
        amount_pkr: int,
        return_url: str,
        description: str,
        customer_email: str | None = None,
        customer_mobile: str | None = None,
    ) -> Checkout:
        """Build a signed hosted-checkout form for `amount_pkr` rupees."""

    @abc.abstractmethod
    def verify_callback(self, data: dict[str, str]) -> CallbackResult:
        """Re-sign and verify a return/IPN payload; never trust it otherwise."""

    def info(self) -> dict:
        return {"code": self.code, "label": self.label, "channels": list(self.channels)}
