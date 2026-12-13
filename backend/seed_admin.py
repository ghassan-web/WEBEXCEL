import os
import sys

from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core.security import get_password_hash
from app.models.database import SessionLocal
from app.models.user import User


def seed_default_admin():
    admin_username = os.getenv("ADMIN_USERNAME", "admin").strip()
    admin_password = os.getenv("ADMIN_PASSWORD", "admin123").strip()
    admin_email = os.getenv("ADMIN_EMAIL", "admin@indonesia-re.co.id").strip().lower()
    admin_fullname = os.getenv("ADMIN_FULLNAME", "Administrator IndonesiaRe").strip()

    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.username == admin_username).first()
        if existing:
            print(
                f"[SKIP] User '{admin_username}' sudah terdaftar di public.users. "
                "Proses dilewati untuk melindungi kredensial aktif."
            )
            return

        new_user = User(
            username=admin_username,
            email=admin_email,
            fullname=admin_fullname,
            hashed_password=get_password_hash(admin_password),
            role_code="ADMIN",
            is_active=True,
        )
        db.add(new_user)
        db.commit()
        print(
            f"[SUCCESS] Admin seeding selesai: username='{admin_username}', "
            f"email='{admin_email}', role='ADMIN'"
        )
    except Exception as exc:
        db.rollback()
        print(f"[ERROR] Gagal melakukan seeding akun admin: {exc}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_default_admin()
