# core/admin.py
import re
from fastapi import APIRouter, Depends, Form, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.crud import (
    create_post,
    delete_post,
    get_all_posts,
    get_post_by_id,
    update_post,
)
from core.i18n import _
from core.security import get_current_admin
from core.themes import theme_manager

EDITOR_TEMPLATES: frozendict[str, str] = frozendict({
    "post": "edit.html",         # Editor.js (artículos rápidos)
    "page": "page_builder.html", # Constructor Visual (Alpine.js + Tailwind)
})

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# 🚀 MAGIA: Protegemos TODO el enrutador admin de un solo golpe
admin_router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(get_current_admin)] # <-- ¡Esta línea bloquea el acceso público!
)

admin_templates = Jinja2Templates(directory="core/admin/templates")
admin_templates.env.globals["_"] = _

def normalize_slug(raw_slug: str) -> str:
    """Valida y normaliza slugs usando re.prefixmatch() de Python 3.15."""
    cleaned = raw_slug.strip().lower().replace(" ", "-")
    if not SLUG_PATTERN.prefixmatch(cleaned):
        cleaned = re.sub(r"[^a-z0-9-]", "", cleaned).strip("-") or "sin-titulo"
    return cleaned

@admin_router.get("")
@admin_router.get("/")
async def admin_index() -> RedirectResponse:
    """Redirige /admin y /admin/ al listado principal de entradas."""
    return RedirectResponse(url="/admin/posts", status_code=303)

@admin_router.get("/themes", response_class=HTMLResponse)
async def list_themes(request: Request) -> HTMLResponse:
    """Pantalla equivalente a Apariencia -> Temas en WordPress."""
    themes = theme_manager.list_themes()
    return admin_templates.TemplateResponse(
        request=request,
        name="themes.html",
        context={
            "themes": themes,
            "active_theme": theme_manager.active_theme_slug,
        },
    )

@admin_router.post("/themes/activate")
async def activate_theme(theme_slug: str = Form(...)) -> RedirectResponse:
    """Activa un tema en caliente."""
    success = await theme_manager.set_active_theme(theme_slug)
    if not success:
        raise HTTPException(status_code=404, detail="Tema no encontrado.")
    return RedirectResponse(url="/admin/themes", status_code=303)

@admin_router.get("/posts", response_class=HTMLResponse)
async def list_posts(request: Request) -> HTMLResponse:
    posts = await get_all_posts()
    return admin_templates.TemplateResponse(
        request=request,
        name="posts.html",
        context={"posts": posts}
    )

@admin_router.get("/post-create", response_class=HTMLResponse)
async def new_post_form(request: Request) -> HTMLResponse:
    """Crea una entrada rápida usando Editor.js."""
    return admin_templates.TemplateResponse(
        request=request,
        name=EDITOR_TEMPLATES["post"],
        context={"post": None},
    )

@admin_router.get("/page-builder", response_class=HTMLResponse)
async def new_page_builder(request: Request) -> HTMLResponse:
    """Crea una página tipo landing usando el Constructor Visual (Alpine.js + Tailwind)."""
    return admin_templates.TemplateResponse(
        request=request,
        name=EDITOR_TEMPLATES["page"],
        context={"post": None},
    )

@admin_router.post("/post-create")
async def save_new_post(
    request: Request,
    title: str = Form(...),
    slug: str = Form(...),
    content: str = Form(""),
    post_type: str = Form("post"),
    blocks_json: str = Form("{}")
) -> RedirectResponse:
    clean_slug = normalize_slug(slug)
    """Recibe los datos del formulario y los guarda en PostgreSQL."""

    # Podríamos usar TaskGroup si tuvieras más tareas paralelas aquí
    await create_post(title, slug, content, post_type, blocks_json)

    # Redirigimos al usuario a la página pública del post recién creado
    return RedirectResponse(url=f"/{slug}", status_code=303)

@admin_router.get("/post-edit/{post_id}", response_class=HTMLResponse)
async def edit_post_form(request: Request, post_id: int = Path(...)) -> HTMLResponse:
    """Carga el formulario pre-llenado con los datos del post."""
    post = await get_post_by_id(post_id)

    # Usando Pattern Matching para validar y extraer
    match post:
        case None:
            raise HTTPException(status_code=404, detail="El post no existe en la base de datos.")
        case valid_post:
            return admin_templates.TemplateResponse(
                request=request,
                name="edit.html",
                context={"post": valid_post}
            )

@admin_router.get("/post-edit/{post_id}", response_class=HTMLResponse)
async def edit_post_form(
    request: Request,
    post_id: int = Path(...),
    mode: str | None = Query(default=None),
) -> HTMLResponse:
    """Abre Editor.js para posts o el Constructor Visual para páginas."""
    post = await get_post_by_id(post_id)
    match post:
        case None:
            raise HTTPException(status_code=404, detail="El contenido no existe.")
        case valid_post:
            # Permite forzar ?mode=builder o ?mode=editor; si no, usa el tipo de post
            match mode:
                case "builder":
                    template_name = EDITOR_TEMPLATES["page"]
                case "editor":
                    template_name = EDITOR_TEMPLATES["post"]
                case _:
                    template_name = EDITOR_TEMPLATES.get(valid_post.post_type, "edit.html")

            return admin_templates.TemplateResponse(
                request=request,
                name=template_name,
                context={"post": valid_post},
            )

@admin_router.post("/post-delete/{post_id}")
async def handle_delete_post(post_id: int = Path(...)) -> RedirectResponse:
    """Recibe la orden de borrar desde un botón form y redirige a la lista"""
    success = await delete_post(post_id)

    match success:
        case False:
             raise HTTPException(status_code=404, detail="No se pudo eliminar el post.")
        case True:
            # Status 303 indica que la redirección POST a GET fue exitosa
            return RedirectResponse(url="/admin/posts", status_code=303)
