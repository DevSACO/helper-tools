# core/auth.py
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from core.db import AsyncSessionLocal
from core.models import User
from core.security import verify_password, create_access_token

auth_router = APIRouter(tags=["auth"])
auth_templates = Jinja2Templates(directory="core/admin/templates")

@auth_router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Muestra la pantalla de inicio de sesión."""
    return auth_templates.TemplateResponse(request=request, name="login.html", context={})

@auth_router.post("/login")
async def process_login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):
    # Buscar usuario en la base de datos
    async with AsyncSessionLocal() as session:
        stmt = select(User).where(User.username == username)
        result = await session.execute(stmt)
        user = result.scalar_one_or_none()

    # Pattern matching (Python 3.15) para validar credenciales
    match user:
        case User() if verify_password(password, user.password_hash):
            # Login exitoso: Crear token
            access_token = create_access_token(data={"sub": user.username})

            # Redirigir al panel de control
            response = RedirectResponse(url="/admin/posts", status_code=303)

            # 🚀 GUARDAR EN COOKIE HTTPOnly (Seguridad máxima)
            response.set_cookie(
                key="pycms_admin_session",
                value=access_token,
                httponly=True,   # Evita ataques XSS
                max_age=60*60*24*7, # 7 días
                samesite="lax",
                secure=True     # PONER EN True SI USAS HTTPS EN PRODUCCIÓN
            )
            return response
        case _:
            # Falló
            return auth_templates.TemplateResponse(
                request=request,
                name="login.html",
                context={"error": "Usuario o contraseña incorrectos"}
            )

@auth_router.get("/logout")
async def logout():
    """Cierra la sesión destruyendo la cookie."""
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("pycms_admin_session")
    return response
