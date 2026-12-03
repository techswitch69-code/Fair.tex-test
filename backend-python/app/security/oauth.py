"""Social login (OAuth 2.0 / OpenID Connect) — Google & Facebook.

Only the authorization-code flow is used: the browser authenticates with the
provider, we exchange the one-time code server-side (the client *secret* never
leaves the backend), read the verified email, and sign the user in with the same
session JWT as password login.

A provider is enabled only when BOTH its client id and secret are configured, so
an unconfigured provider is simply hidden.

⚠️ You must create the OAuth apps yourself (Google Cloud Console / Meta for
Developers) and set the redirect URI to <SITE_URL>/oauth/<provider>/callback.
Test the live round-trip before go-live.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from ..config import settings

_PROVIDERS = {
    "google": {
        "label": "Google",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "userinfo": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
    "facebook": {
        "label": "Facebook",
        "authorize": "https://www.facebook.com/v19.0/dialog/oauth",
        "token": "https://graph.facebook.com/v19.0/oauth/access_token",
        "userinfo": "https://graph.facebook.com/me?fields=id,name,email",
        "scope": "email public_profile",
    },
}


@dataclass
class OAuthProfile:
    sub: str
    email: str
    name: str | None


def _creds(provider: str) -> tuple[str | None, str | None]:
    if provider == "google":
        return settings.oauth_google_client_id, settings.oauth_google_client_secret
    if provider == "facebook":
        return settings.oauth_facebook_client_id, settings.oauth_facebook_client_secret
    return None, None


def is_enabled(provider: str) -> bool:
    cid, secret = _creds(provider)
    return bool(cid and secret and provider in _PROVIDERS)


def enabled_providers() -> list[dict]:
    return [{"code": p, "label": _PROVIDERS[p]["label"]} for p in _PROVIDERS if is_enabled(p)]


def authorize_url(provider: str, redirect_uri: str, state: str) -> str:
    if not is_enabled(provider):
        raise ValueError("provider not enabled")
    cid, _ = _creds(provider)
    cfg = _PROVIDERS[provider]
    params = {
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": cfg["scope"],
        "state": state,
    }
    if provider == "google":
        params["access_type"] = "online"
        params["prompt"] = "select_account"
    return cfg["authorize"] + "?" + httpx.QueryParams(params).__str__()


def exchange(provider: str, code: str, redirect_uri: str) -> OAuthProfile:
    """Exchange the auth code for the user's verified profile. Raises on failure."""
    if not is_enabled(provider):
        raise ValueError("provider not enabled")
    cid, secret = _creds(provider)
    cfg = _PROVIDERS[provider]
    with httpx.Client(timeout=15) as http:
        tok = http.post(cfg["token"], data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": cid,
            "client_secret": secret,
        }, headers={"Accept": "application/json"})
        tok.raise_for_status()
        access_token = tok.json().get("access_token")
        if not access_token:
            raise ValueError("no access_token from provider")
        ui = http.get(cfg["userinfo"], headers={"Authorization": f"Bearer {access_token}"})
        ui.raise_for_status()
        data = ui.json()

    email = (data.get("email") or "").strip().lower()
    if not email:
        raise ValueError("provider did not return an email")
    return OAuthProfile(
        sub=str(data.get("sub") or data.get("id") or email),
        email=email,
        name=(data.get("name") or "").strip() or None,
    )
