"""Pluggable online payment gateways for Pakistan (JazzCash, Easypaisa, …).

Each gateway builds a *signed* hosted-checkout form that the browser auto-submits
to the provider's own secure page, and verifies the signed callback the provider
sends back. We never see card/wallet credentials and we never trust a result that
fails signature verification.

IMPORTANT: the exact hash/field formats and endpoint URLs for each provider can
differ by merchant agreement and change over time. Confirm them against your
provider's CURRENT integration guide and test in SANDBOX before going live.
"""
from .base import Checkout, CallbackResult, PaymentGateway
from .registry import enabled_gateways, get_gateway

__all__ = ["Checkout", "CallbackResult", "PaymentGateway", "enabled_gateways", "get_gateway"]
