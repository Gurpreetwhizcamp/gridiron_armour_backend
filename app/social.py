"""Checks the token sent by the mobile app / website with Google, Apple or GIU."""
import httpx
import jwt
from fastapi import HTTPException

from app.config import settings

OPENID = {
    "google": ("https://www.googleapis.com/oauth2/v3/certs",
               ["accounts.google.com", "https://accounts.google.com"]),
    "apple": ("https://appleid.apple.com/auth/keys", ["https://appleid.apple.com"]),
}
KEY_CLIENTS = {name: jwt.PyJWKClient(url) for name, (url, _) in OPENID.items()}


def _openid_claims(provider: str, token: str) -> dict:
    ids = settings.GOOGLE_CLIENT_IDS if provider == "google" else settings.APPLE_CLIENT_IDS
    audience = [i.strip() for i in ids.split(",") if i.strip()]
    if not audience:
        raise HTTPException(503, f"{provider.title()} login is not available right now.")
    try:
        key = KEY_CLIENTS[provider].get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=audience,
                            options={"require": ["exp", "iss", "aud", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(401, f"{provider.title()} sign-in failed. Please try again.")
    if claims["iss"] not in OPENID[provider][1]:
        raise HTTPException(401, f"{provider.title()} sign-in failed. Please try again.")
    return claims


def _giu_claims(token: str) -> dict:
    """ASSUMED contract, change it to match the real GIU API:
    POST {"token": "..."} -> {"id", "email", "email_verified", "full_name"}
    """
    if not settings.GIU_VERIFY_URL:
        raise HTTPException(503, "GIU login is not available right now.")
    try:
        response = httpx.post(settings.GIU_VERIFY_URL, json={"token": token}, timeout=10)
        response.raise_for_status()
        data = response.json()
        return {**data, "sub": str(data["id"]), "name": data.get("full_name")}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(401, "GIU sign-in failed. Please try again.")


def get_profile(provider: str, token: str) -> dict:
    claims = _giu_claims(token) if provider == "giu" else _openid_claims(provider, token)
    email = (claims.get("email") or "").lower()
    verified = str(claims.get("email_verified")).lower() == "true"
    # Google is the authority only for Gmail and Google Workspace addresses
    can_link = verified and (provider != "google" or email.endswith("@gmail.com") or bool(claims.get("hd")))
    return {"id": claims["sub"], "email": email, "verified": verified,
            "can_link": can_link, "full_name": claims.get("name")}
