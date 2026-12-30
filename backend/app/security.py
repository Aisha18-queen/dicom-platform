from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from .config import settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def create_token(user_id: int, role: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_minutes)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, settings.secret_key, ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])


def create_viewer_token(study_uid: str, user_id: int, minutes: int | None = None) -> str:
    """A token that only opens ONE study (by its anonymized StudyInstanceUID) in the viewer."""
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.viewer_token_minutes if minutes is None else minutes)
    return jwt.encode({"sub": str(user_id), "scope": "viewer", "uid": study_uid, "exp": exp},
                      settings.secret_key, ALGORITHM)


def decode_viewer_token(token: str) -> dict:
    """Raises jwt.PyJWTError if the token is missing, expired, forged or not a viewer token."""
    claims = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    if claims.get("scope") != "viewer" or not claims.get("uid"):
        raise jwt.InvalidTokenError("Not a viewer token")
    return claims
