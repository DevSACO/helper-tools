# __main__.py
import os
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from core.themes import theme_manager, THEMES_DIR
from core.admin import admin_router
from core.auth import auth_router
from core.plugins import plugin_manager # Usando nuestro nuevo gestor
from core.crud import get_post_by_slug
from core.i18n import _, current_lang
from core.hooks import hooks
from core.db import engine, Base
from core.logger import setup_logging, get_logger
from core.setup import ensure_directories_exist # Importamos la nueva función

# Configuramos el logging antes de hacer cualquier otra cosa
setup_logging()

# Obtenemos un logger para el archivo principal
logger = get_logger("Core")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Se ejecuta una sola vez al arrancar el servidor (y al apagarlo).
    Es el lugar perfecto para cargar los plugins en memoria y conectar servicios.
    """
    # Reemplazamos print por logger.info
    logger.info("🚀 Arrancando PyCMS...")
    # Aseguramos que la estructura de carpetas existe
    ensure_directories_exist()

    # Crear las tablas en PostgreSQL si no existen
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        print("✅ Tablas de base de datos verificadas/creadas.")

    await theme_manager.load_active_theme_from_db()

    # Cargamos todos los plugins activos. Ellos registrarán sus funciones en los hooks.
    plugin_manager.activate_all()

    # Ejecutamos un hook de inicio, por si algún plugin necesita hacer algo al arrancar
    hooks.do_action('cms_init')

    yield # Aquí el CMS se queda corriendo recibiendo peticiones

    logger.info("🛑 Apagando PyCMS...")
    # Hook de apagado (ej. para cerrar conexiones personalizadas de plugins)
    hooks.do_action('cms_shutdown')

# Inicializamos el framework
app = FastAPI(title="PyCMS", lifespan=lifespan)

@app.middleware("http")
async def language_middleware(request: Request, call_next):
    """
    Este middleware se ejecuta en CADA petición que recibe PyCMS.
    Detecta el idioma del visitante y lo guarda en su contexto local.
    """
    # 1. Estrategia 1: Parámetro en la URL (ej: misitio.com/?lang=en)
    lang = request.query_params.get("lang")

    # 2. Estrategia 2: Cabecera del navegador (Accept-Language)
    if not lang:
        accept_lang = request.headers.get("Accept-Language", "")
        if accept_lang:
            # Los navegadores envían algo como: "es-ES,es;q=0.9,en;q=0.8"
            # Extraemos el primer idioma principal ("es")
            lang = accept_lang.split(",")[0].split("-")[0]

    # 3. Si no detectamos nada, usamos español por defecto
    if not lang:
        lang = "es"

    # Establecemos el idioma para ESTA petición asíncrona
    token = current_lang.set(lang)

    # Procesamos la petición (FastAPI hace su magia aquí, llamando a rutas, Jinja, etc.)
    response = await call_next(request)

    # Limpiamos el contexto al terminar (Buena práctica de memoria)
    current_lang.reset(token)

    return response

# --- INCLUIMOS EL PANEL DE ADMINISTRACIÓN ---
app.include_router(auth_router)
app.include_router(admin_router)
app.mount("/themes", StaticFiles(directory=str(THEMES_DIR)), name="themes")

# Configuramos el motor de plantillas apuntando a nuestra carpeta de temas
templates = Jinja2Templates(directory="content/themes")
admin_templates = Jinja2Templates(directory="core/admin/templates")

# Inyectamos la función _() para que esté disponible en CUALQUIER plantilla HTML
templates.env.globals["_"] = _
admin_templates.env.globals["_"] = _

# Inyectar funciones globales al estilo WordPress ---
templates.env.globals["wp_head"] = lambda: hooks.do_action_to_string("wp_head")
templates.env.globals["wp_footer"] = lambda: hooks.do_action_to_string("wp_footer")

# Definimos una ruta que capture cualquier path, ej: midominio.com/mi-primer-post
# Usamos {slug:path} para que también capture URLs con subniveles (ej: /categoria/mi-post)
@app.get("/{slug:path}")
async def serve_page(request: Request, slug: str = "home"):
    target_slug = slug.strip("/") or "home"
    post_data = await get_post_by_slug(target_slug)
    if not post_data:
        raise HTTPException(status_code=404, detail="Página no encontrada")

    post_data = hooks.apply_filters("the_post_data", post_data)

    custom_tpl = post_data.get("meta", {}).get("template")
    template_name = theme_manager.resolve_template(
        post_type=post_data.get("post_type", "post"),
        custom_template=custom_tpl,
    )

    return theme_manager.templates.TemplateResponse(
        request=request,
        name=template_name,
        context={"post": post_data},
    )

def start():
    """Punto de entrada principal para ejecutar el servidor."""
    # Usamos "127.0.0.1" para que solo acepte conexiones locales (del proxy Apache)
    uvicorn.run(
        "__main__:app",
        host="127.0.0.1",
        port=9080,
        reload=False,
        proxy_headers=True, # Vital para que FastAPI entienda que está detrás de un proxy HTTPS
        forwarded_allow_ips="*" # Permite recibir la IP real del cliente desde Apache
    )

if __name__ == "__main__":
    start()
