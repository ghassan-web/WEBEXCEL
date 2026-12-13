from sqlalchemy import Column, Integer, String, Boolean, DateTime, func

from .database import Base


class User(Base):
    """
    Tabel pengguna utama (shared dengan Portal Utama / indonesiare-api di schema public).
    Digunakan untuk autentikasi RS256, portal token handoff (?token=...),
    manajemen profil, dan otorisasi RBAC (ADMIN / USER).
    """
    __tablename__ = "users"
    __table_args__ = {"schema": "public"}

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(30), unique=True, nullable=False, index=True)
    email = Column(String(200), unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    fullname = Column(String(200), nullable=True, index=True)
    role_code = Column(String(100), nullable=False, default="USER")  # "ADMIN" | "USER"
    is_active = Column(Boolean, nullable=False, default=True)
    folder_id = Column(String(255), nullable=True)
    oauth_token_path = Column(String(255), nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
    last_login_at = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<User(id={self.id}, username='{self.username}', role='{self.role_code}')>"
