import os
import time
from pathlib import Path
from typing import Optional, Tuple

import bcrypt
import jwt as pyjwt
from cryptography.hazmat.primitives import serialization
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from .auth_cookies import ACCESS_COOKIE

_BACKEND_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=_BACKEND_ENV)
load_dotenv()


def _format_pem_key(raw_key: str) -> str:
    """Normalisasi kunci PEM dari .env (menangani literal '\\n' maupun newline asli)."""
    if not raw_key:
        return ""
    cleaned = raw_key.replace("\\n", "\n").strip()
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (
        cleaned.startswith("'") and cleaned.endswith("'")
    ):
        cleaned = cleaned[1:-1].strip()
        cleaned = cleaned.replace("\\n", "\n").strip()
    return cleaned


PRIVATE_KEY = _format_pem_key(
    os.getenv("PRIVATE_KEY") or os.getenv("JWT_PRIVATE_KEY", "")
)
PUBLIC_KEY = _format_pem_key(
    os.getenv("PUBLIC_KEY")
    or os.getenv("AUTH_PUBLIC_KEY")
    or os.getenv("JWT_PUBLIC_KEY", "")
)
REFRESH_PRIVATE_KEY = _format_pem_key(
    os.getenv("REFRESH_PRIVATE_KEY") or os.getenv("JWT_REFRESH_PRIVATE_KEY", "")
)

REFRESH_PUBLIC_KEY = ""
if REFRESH_PRIVATE_KEY:
    try:
        _priv_obj = serialization.load_pem_private_key(
            REFRESH_PRIVATE_KEY.encode(), password=None
        )
        REFRESH_PUBLIC_KEY = (
            _priv_obj.public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode()
        )
    except Exception:
        pass

ACCESS_TOKEN_EXPIRATION = int(os.getenv("ACCESS_TOKEN_EXPIRATION", 18000))   # 5 jam
REFRESH_TOKEN_EXPIRATION = int(os.getenv("REFRESH_TOKEN_EXPIRATION", 86400)) # 24 jam
JWT_ALGORITHM = "RS256"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# ── Password Hashing (bcrypt standard matching indonesiare-api) ──────────────

def get_password_hash(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password=pwd_bytes, salt=salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password:
        return False
    try:
        if bcrypt.checkpw(
            password=plain_password.encode("utf-8"),
            hashed_password=hashed_password.encode("utf-8"),
        ):
            return True
    except Exception:
        pass

    if hashed_password.startswith("pbkdf2_sha256$"):
        try:
            import hashlib
            import hmac

            parts = hashed_password.split("$")
            if len(parts) == 3:
                salt = parts[1]
                key = hashlib.pbkdf2_hmac(
                    "sha256",
                    plain_password.encode("utf-8"),
                    salt.encode("utf-8"),
                    100000,
                )
                expected_hash = f"pbkdf2_sha256${salt}${key.hex()}"
                return hmac.compare_digest(expected_hash, hashed_password)
        except Exception:
            pass
    return False


# ── JWT Generation & Verification (RS256) ────────────────────────────────────

def generate_access_token(payload: dict) -> Tuple[str, int]:
    if not PRIVATE_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Konfigurasi PRIVATE_KEY RSA tidak ditemukan di server.",
        )
    current_time = int(time.time())
    expired_at = current_time + ACCESS_TOKEN_EXPIRATION
    token_data = dict(payload)
    token_data.update({
        "token_type": "access",
        "exp": expired_at,
        "iat": current_time,
    })
    access_token = pyjwt.encode(token_data, PRIVATE_KEY, algorithm=JWT_ALGORITHM)
    return access_token, expired_at


def generate_refresh_token(payload: dict) -> str:
    sign_key = REFRESH_PRIVATE_KEY or PRIVATE_KEY
    if not sign_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Konfigurasi REFRESH_PRIVATE_KEY RSA tidak ditemukan di server.",
        )
    current_time = int(time.time())
    expired_at = current_time + REFRESH_TOKEN_EXPIRATION
    token_data = dict(payload)
    token_data.update({
        "token_type": "refresh",
        "exp": expired_at,
        "iat": current_time,
    })
    return pyjwt.encode(token_data, sign_key, algorithm=JWT_ALGORITHM)


def get_payload(token: str, verify_exp: bool = True) -> dict:
    if not PUBLIC_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Konfigurasi PUBLIC_KEY RSA tidak ditemukan di server.",
        )
    decoded = pyjwt.decode(
        token,
        PUBLIC_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"verify_exp": verify_exp},
    )
    if decoded.get("token_type") == "refresh":
        raise pyjwt.InvalidTokenError("Refresh token cannot be used as an access token")
    return decoded


def decode_refresh_token(token: str) -> dict:
    verify_key = REFRESH_PUBLIC_KEY or PUBLIC_KEY
    if not verify_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Kunci verifikasi refresh token tidak tersedia di server.",
        )
    decoded = pyjwt.decode(
        token,
        verify_key,
        algorithms=[JWT_ALGORITHM],
        options={"verify_exp": True},
    )
    if decoded.get("token_type") != "refresh":
        raise pyjwt.InvalidTokenError("Expected a refresh token")
    return decoded


# ── FastAPI Dependencies: get_current_user & require_admin ───────────────────

def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
) -> dict:
    """
    Validasi autentikasi pengguna via HttpOnly cookie (`indore_access`)
    atau header `Authorization: Bearer <token>`.
    """
    resolved_token = (
        request.cookies.get(ACCESS_COOKIE)
        or request.cookies.get("access_token")
        or token
    )
    if not resolved_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autentikasi diperlukan. Silakan login terlebih dahulu.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = get_payload(resolved_token, verify_exp=True)
    except pyjwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Token expired", "code": 40100},
            headers={"WWW-Authenticate": "Bearer"},
        )
    except (pyjwt.DecodeError, pyjwt.InvalidTokenError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Token invalid", "code": 40101},
            headers={"WWW-Authenticate": "Bearer"},
        )

    uid = payload.get("uid")
    username = payload.get("username")
    role_code = str(payload.get("role_code") or "USER").upper()

    if uid is None or not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Klaim token tidak lengkap (uid atau username tidak ditemukan).",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return {
        "user_id": uid,
        "username": username,
        "role_code": role_code,
    }


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if str(current_user.get("role_code", "")).upper() != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak: Operasi ini membutuhkan hak akses Administrator.",
        )
    return current_user
