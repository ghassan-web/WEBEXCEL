"""Browser session cookie settings shared by auth endpoints and dependencies."""

import os

from fastapi import Response

ACCESS_COOKIE = "indore_access"
REFRESH_COOKIE = "indore_refresh"
ACCESS_PATH = "/api"
REFRESH_PATH = "/api/auth"


def _cookie_settings() -> dict:
    secure = os.getenv("AUTH_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
    same_site = os.getenv("AUTH_COOKIE_SAMESITE", "lax").lower()
    if same_site not in {"strict", "lax", "none"}:
        raise ValueError("AUTH_COOKIE_SAMESITE must be strict, lax, or none")
    if same_site == "none" and not secure:
        raise ValueError("AUTH_COOKIE_SAMESITE=none requires AUTH_COOKIE_SECURE=true")
    return {"httponly": True, "secure": secure, "samesite": same_site}


def set_session_cookies(
    response: Response,
    access_token: str,
    refresh_token: str,
    access_age: int,
    refresh_age: int,
) -> None:
    settings = _cookie_settings()
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        max_age=access_age,
        path=ACCESS_PATH,
        **settings,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=refresh_age,
        path=REFRESH_PATH,
        **settings,
    )
    response.headers["Cache-Control"] = "no-store"


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path=ACCESS_PATH)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    response.headers["Cache-Control"] = "no-store"
