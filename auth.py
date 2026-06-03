import secrets
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from redis import Redis
from sqlalchemy import Boolean, DateTime, String, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import (
    DATABASE_URL,
    EMAIL_VERIFY_BASE_URL,
    EMAIL_VERIFY_TTL_SECONDS,
    REDIS_URL,
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_SECURE,
    SESSION_TTL_SECONDS,
)

try:
    from passlib.context import CryptContext
except ImportError:  # pragma: no cover
    CryptContext = None


router = APIRouter(prefix="/auth", tags=["auth"])
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
redis_client = Redis.from_url(REDIS_URL, decode_responses=True)
password_context = CryptContext(schemes=["bcrypt"], deprecated="auto") if CryptContext else None


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.utcnow()


class User(Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), primary_key=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now,
        nullable=False,
    )


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


def init_db() -> None:
    create_database_if_missing()
    Base.metadata.create_all(bind=engine)
    redis_client.ping()


def create_database_if_missing() -> None:
    url = make_url(DATABASE_URL)
    database_name = url.database

    if not database_name:
        return

    server_url = url.set(database=None)
    server_engine = create_engine(server_url, pool_pre_ping=True)

    with server_engine.connect() as connection:
        connection.execute(
            text(
                f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        )
        connection.commit()

    server_engine.dispose()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbSession = Annotated[Session, Depends(get_db)]


def hash_password(password: str) -> str:
    if not password_context:
        raise RuntimeError("passlib is not installed")
    return password_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if not password_context:
        raise RuntimeError("passlib is not installed")
    return password_context.verify(password, password_hash)


def send_verification_email(email: str, token: str) -> None:
    verify_url = f"{EMAIL_VERIFY_BASE_URL}?token={token}"
    print(f"[email verification] to={email} url={verify_url}")


def create_verification_token(email: str) -> str:
    token = secrets.token_urlsafe(48)
    redis_client.setex(
        f"email_verify:{token}",
        EMAIL_VERIFY_TTL_SECONDS,
        email,
    )
    return token


def create_session(email: str) -> str:
    session_id = secrets.token_urlsafe(48)
    redis_client.setex(f"session:{session_id}", SESSION_TTL_SECONDS, email)
    return session_id


def delete_session(session_id: str | None) -> None:
    if session_id:
        redis_client.delete(f"session:{session_id}")


def get_current_user(request: Request, db: DbSession) -> User:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    email = redis_client.get(f"session:{session_id}") if session_id else None

    if not email:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    user = db.get(User, email)
    if not user:
        delete_session(session_id)
        raise HTTPException(status_code=401, detail="다시 로그인해주세요.")

    redis_client.expire(f"session:{session_id}", SESSION_TTL_SECONDS)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@router.post("/signup")
def signup(payload: SignupRequest, db: DbSession):
    email = payload.email.lower()

    if db.get(User, email):
        raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다.")

    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)

    token = create_verification_token(email)
    db.commit()
    send_verification_email(email, token)

    return {
        "message": "회원가입 완료. 콘솔에 출력된 인증 링크로 이메일 인증을 완료하세요.",
        "email": email,
    }


@router.get("/verify-email")
def verify_email(token: str, db: DbSession):
    token_key = f"email_verify:{token}"
    email = redis_client.get(token_key)

    if not email:
        raise HTTPException(status_code=400, detail="유효하지 않거나 만료된 인증 토큰입니다.")

    user = db.get(User, email)
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")

    user.is_verified = True
    redis_client.delete(token_key)
    db.commit()

    return {"message": "이메일 인증이 완료되었습니다."}


@router.post("/login")
def login(payload: LoginRequest, response: Response, db: DbSession):
    email = payload.email.lower()
    user = db.get(User, email)

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")

    if not user.is_verified:
        raise HTTPException(status_code=403, detail="이메일 인증 후 로그인할 수 있습니다.")

    session_id = create_session(user.email)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=SESSION_COOKIE_SECURE,
    )
    return {"message": "로그인 완료", "email": user.email}


@router.post("/logout")
def logout(request: Request, response: Response):
    delete_session(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"message": "로그아웃 완료"}


@router.get("/me")
def me(user: CurrentUser):
    return {
        "email": user.email,
        "is_verified": user.is_verified,
        "created_at": user.created_at,
    }


@router.post("/change-password")
def change_password(payload: ChangePasswordRequest, user: CurrentUser, db: DbSession):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="현재 비밀번호가 올바르지 않습니다.")

    user.password_hash = hash_password(payload.new_password)
    db.commit()

    return {"message": "비밀번호가 변경되었습니다."}
