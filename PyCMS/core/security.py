# core/security.py
import bcrypt
import jwt
from datetime import datetime, timedelta, UTC
from typing import Any
from fastapi import Request, HTTPException, status

# Una clave secreta MUY segura (en producción, cárgala desde variables de entorno .env)
SECRET_KEY = "b3bcb26224d2c8ea49fd0292d802d9dddefacec7e0b518fc25ca1d479745a98ab5eb2bfdea5d67626a581a6bbd2aef4b2c9c9fa66cfaba1df7653cde06893bae"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7 # Sesión de 7 días

def get_password_hash(password: str) -> str:
    pwd_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    password_byte_enc = plain_password.encode('utf-8')
    hashed_password_bytes = hashed_password.encode('utf-8')
    return bcrypt.checkpw(password_byte_enc, hashed_password_bytes)

def create_access_token(data: dict[str, Any]) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def get_current_admin(request: Request) -> str:
    """
    Dependencia de FastAPI. Extrae el JWT de la cookie y verifica que sea válido.
    Si no hay token o es inválido, expulsa al usuario al login.
    """
    token = request.cookies.get("pycms_admin_session")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login"} # Redirigir al login
        )

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str | None = payload.get("sub")
        if username is None:
            raise ValueError()
        return username
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login"}
        )
