"""
Router: /api/auth
Authentication (RS256 JWT + HttpOnly Cookies), Portal Utama Token Handoff (?token=...),
Profile management, and Admin RBAC User Management.
"""
from datetime import datetime, timezone
from typing import List, Optional

import jwt as pyjwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..core.auth_cookies import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    clear_session_cookies,
    set_session_cookies,
)
from ..core.security import (
    ACCESS_TOKEN_EXPIRATION,
    REFRESH_TOKEN_EXPIRATION,
    decode_refresh_token,
    generate_access_token,
    generate_refresh_token,
    get_current_user,
    get_password_hash,
    get_payload,
    require_admin,
    verify_password,
)
from ..models import User, get_fsi_db

router = APIRouter(prefix="/api/auth", tags=["Authentication & User Management"])


# ── Pydantic Schemas ─────────────────────────────────────────────────────────

class ExternalSessionRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=8192)


class RefreshTokenRequest(BaseModel):
    refresh_token: Optional[str] = None


class ProfileUpdate(BaseModel):
    fullname: Optional[str] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6)
    confirm_password: Optional[str] = None


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=30)
    email: EmailStr
    password: str = Field(..., min_length=6)
    full_name: Optional[str] = Field(default=None, max_length=200)
    role: Optional[str] = Field(default="USER")


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=200)
    email: Optional[EmailStr] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=6)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _profile_data(user: User) -> dict:
    fullname = user.fullname or user.username
    role = (
        "ADMIN"
        if (user.role_code or "USER").upper() in {"ADMIN", "ADMINISTRATOR"}
        else "USER"
    )
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "fullname": fullname,
        "full_name": fullname,
        "role_code": role,
        "role": role,
        "is_active": user.is_active,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def _session_response(user: User) -> JSONResponse:
    profile = _profile_data(user)
    claims = {
        "uid": user.id,
        "username": user.username,
        "role_code": profile["role_code"],
    }
    access_token, expired_at = generate_access_token(claims)
    refresh_token = generate_refresh_token(claims)
    response = JSONResponse(
        content={"code": 200, "status": "OK", "data": {**profile, "expired_at": expired_at}},
        status_code=200,
    )
    set_session_cookies(
        response,
        access_token,
        refresh_token,
        ACCESS_TOKEN_EXPIRATION,
        REFRESH_TOKEN_EXPIRATION,
    )
    return response


# ── Auth Endpoints ───────────────────────────────────────────────────────────

@router.post("/login", summary="Login User (Username/Email + Password)")
async def login(request: Request, db: Session = Depends(get_fsi_db)):
    clean_cred = ""
    raw_password = ""

    content_type = request.headers.get("content-type", "").lower()
    if (
        "application/x-www-form-urlencoded" in content_type
        or "multipart/form-data" in content_type
    ):
        try:
            form = await request.form()
            clean_cred = (
                form.get("username_or_email") or form.get("username") or ""
            ).strip().lower()
            raw_password = form.get("password") or ""
        except Exception:
            pass
    else:
        try:
            raw_json = await request.json()
            if isinstance(raw_json, dict):
                clean_cred = (
                    raw_json.get("username_or_email")
                    or raw_json.get("username")
                    or ""
                ).strip().lower()
                raw_password = raw_json.get("password") or ""
        except Exception:
            pass

    if not clean_cred or not raw_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username/email dan password wajib diisi.",
        )

    user = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.username) == clean_cred,
                func.lower(User.email) == clean_cred,
            )
        )
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kredensial tidak valid. Periksa username/email dan password Anda.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Akun pengguna tidak aktif. Hubungi Administrator.",
        )
    if not verify_password(raw_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password salah.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return _session_response(user)


@router.post("/session", summary="Start Cookie Session from Portal Utama RS256 Token")
def start_session(payload: ExternalSessionRequest, db: Session = Depends(get_fsi_db)):
    try:
        claims = get_payload(payload.token, verify_exp=True)
    except pyjwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid atau sudah kedaluwarsa.",
        )
    uid, username = claims.get("uid"), claims.get("username")
    if uid is None or not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Klaim token tidak lengkap.",
        )
    user = db.query(User).filter(User.id == uid).first()
    if not user or not user.is_active or user.username != username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Pengguna token tidak valid atau tidak aktif.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return _session_response(user)


@router.post("/logout", summary="End Cookie Session")
def logout():
    response = JSONResponse(content={"status": "OK"})
    clear_session_cookies(response)
    return response


@router.post("/refresh", summary="Refresh Session Access Cookie")
def refresh_token(
    request: Request,
    payload: Optional[RefreshTokenRequest] = None,
    db: Session = Depends(get_fsi_db),
):
    try:
        supplied_token = request.cookies.get(REFRESH_COOKIE) or (
            payload.refresh_token if payload else None
        )
        if not supplied_token:
            raise ValueError("Missing refresh cookie")
        decoded = decode_refresh_token(supplied_token)
    except (pyjwt.InvalidTokenError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token tidak valid atau telah kedaluwarsa.",
        )

    uid = decoded.get("uid")
    if not uid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Payload token tidak lengkap.",
        )
    user = db.query(User).filter(User.id == uid).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User tidak ditemukan atau tidak aktif.",
        )
    if decoded.get("username") != user.username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Pengguna token tidak cocok.",
        )
    return _session_response(user)


@router.get("/profile", summary="Get Authenticated User Profile")
def get_profile(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_fsi_db),
):
    user = db.query(User).filter(User.id == current_user["user_id"]).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User tidak ditemukan atau tidak aktif.",
        )
    return JSONResponse(
        content={"code": 200, "status": "OK", "data": _profile_data(user)},
        status_code=200,
        headers={"Cache-Control": "no-store"},
    )


@router.put("/profile", summary="Update Authenticated User Profile")
def update_profile(
    payload: ProfileUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_fsi_db),
):
    uid = current_user["user_id"]
    user = db.query(User).filter(User.id == uid).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")

    if payload.password:
        if not payload.confirm_password:
            raise HTTPException(
                status_code=400,
                detail="confirm_password wajib diisi saat mengubah password.",
            )
        if payload.password != payload.confirm_password:
            raise HTTPException(
                status_code=400,
                detail="Password dan konfirmasi password tidak cocok.",
            )

    if payload.email and payload.email.strip().lower() != (user.email or "").lower():
        clean_email = payload.email.strip().lower()
        existing = (
            db.query(User)
            .filter(func.lower(User.email) == clean_email, User.id != uid)
            .first()
        )
        if existing:
            raise HTTPException(
                status_code=400, detail="Email sudah digunakan oleh pengguna lain."
            )
        user.email = clean_email

    if payload.fullname:
        user.fullname = payload.fullname.strip()
    if payload.password:
        user.hashed_password = get_password_hash(payload.password)

    db.commit()
    return JSONResponse(
        content={"code": 200, "status": "OK", "data": _profile_data(user)},
        status_code=200,
    )


@router.get("/me", summary="Get Current User")
def get_me(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_fsi_db),
):
    user = db.query(User).filter(User.id == current_user["user_id"]).first()
    if not user:
        raise HTTPException(status_code=404, detail="Pengguna tidak ditemukan.")
    return _profile_data(user)


# ── Admin RBAC: User Management ──────────────────────────────────────────────

@router.get("/list", summary="List Registered Users (Admin Only)")
def list_users(
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_fsi_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "full_name": u.fullname or u.username,
            "fullname": u.fullname or u.username,
            "role": u.role_code,
            "role_code": u.role_code,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        }
        for u in users
    ]


@router.post("/register", status_code=status.HTTP_201_CREATED, summary="Register User (Admin Only)")
def register_user(
    payload: UserCreate,
    db: Session = Depends(get_fsi_db),
    current_user: dict = Depends(require_admin),
):
    clean_username = payload.username.strip()
    clean_email = payload.email.strip().lower()

    if (
        db.query(User)
        .filter(func.lower(User.username) == clean_username.lower())
        .first()
    ):
        raise HTTPException(
            status_code=400, detail=f"Username '{clean_username}' sudah digunakan."
        )
    if db.query(User).filter(func.lower(User.email) == clean_email).first():
        raise HTTPException(
            status_code=400, detail=f"Email '{clean_email}' sudah terdaftar."
        )

    assigned_role = (payload.role or "USER").strip().upper()
    if assigned_role not in {"ADMIN", "USER"}:
        raise HTTPException(
            status_code=400, detail="Role harus bernilai 'ADMIN' atau 'USER'."
        )

    new_user = User(
        username=clean_username,
        email=clean_email,
        fullname=(payload.full_name or clean_username).strip(),
        hashed_password=get_password_hash(payload.password),
        role_code=assigned_role,
        is_active=True,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return {
        "status": "success",
        "message": f"Pengguna '{clean_username}' berhasil didaftarkan.",
        "data": _profile_data(new_user),
    }


@router.put("/{user_id}", summary="Update User (Admin Only)")
def update_user(
    user_id: int,
    payload: UserUpdate,
    current_user: dict = Depends(require_admin),
    db: Session = Depends(get_fsi_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Pengguna tidak ditemukan.")

    if payload.full_name is not None:
        user.fullname = payload.full_name.strip()
    if payload.email is not None:
        clean_email = payload.email.strip().lower()
        if clean_email != (user.email or "").lower():
            existing_email = (
                db.query(User)
                .filter(func.lower(User.email) == clean_email, User.id != user_id)
                .first()
            )
            if existing_email:
                raise HTTPException(
                    status_code=400,
                    detail=f"Email '{clean_email}' sudah digunakan oleh pengguna lain.",
                )
        user.email = clean_email
    if payload.role is not None:
        role_upper = payload.role.strip().upper()
        if role_upper not in {"ADMIN", "USER"}:
            raise HTTPException(
                status_code=400, detail="Role harus bernilai 'ADMIN' atau 'USER'."
            )
        user.role_code = role_upper
    if payload.is_active is not None:
        if user.id == current_user["user_id"] and not payload.is_active:
            raise HTTPException(
                status_code=400,
                detail="Tidak dapat menonaktifkan akun Anda sendiri.",
            )
        user.is_active = payload.is_active
    if payload.password:
        user.hashed_password = get_password_hash(payload.password)

    db.commit()
    return {
        "status": "success",
        "message": "Data pengguna berhasil diperbarui.",
        "data": _profile_data(user),
    }
