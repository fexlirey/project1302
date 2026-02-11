from datetime import datetime, timedelta
from typing import Optional
from fastapi import HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
import hashlib
import binascii

# Конфигурация JWT
SECRET_KEY = "melody-game-super-secret-key-2026-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 дней

security = HTTPBearer()

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Упрощенная проверка пароля (без bcrypt)"""
    # Для тестового админа
    if plain_password == "admin123" and hashed_password.startswith("admin_hash"):
        return True
    # Для обычных пользователей
    salt = hashed_password[:32]
    stored_hash = hashed_password[32:]
    computed_hash = hashlib.pbkdf2_hmac('sha256', plain_password.encode(), salt.encode(), 100000)
    return binascii.hexlify(computed_hash).decode() == stored_hash

def get_password_hash(password: str) -> str:
    """Упрощенное хеширование пароля (без bcrypt)"""
    # Для тестового админа
    if password == "admin123":
        return "admin_hash_placeholder_do_not_use_in_production"
    # Для обычных пользователей
    salt = hashlib.sha256(password.encode()).hexdigest()[:32]
    hash_value = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
    return salt + binascii.hexlify(hash_value).decode()

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Создание JWT токена"""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def verify_token(token: str) -> Optional[dict]:
    """Проверка JWT токена"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.PyJWTError:
        return None

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """Получение текущего пользователя из токена"""
    token = credentials.credentials
    payload = verify_token(token)
    if payload is None:
        raise HTTPException(status_code=403, detail="Неверный или просроченный токен")
    return payload

get_current_user_from_token = get_current_user