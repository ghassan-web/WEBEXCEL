"""
Authenticated actor/session dependency for user isolation.

Uses the verified RS256 HttpOnly cookie (or Bearer token) via get_current_user
and returns str(user_id) as the authoritative owner identifier for all DB queries.
"""
from fastapi import Depends

from ..core.security import get_current_user


def get_session_id(current_user: dict = Depends(get_current_user)) -> str:
    """
    FastAPI dependency — ensures request is authenticated and returns
    the authenticated user's ID as the session/owner scope.
    """
    return str(current_user["user_id"])
