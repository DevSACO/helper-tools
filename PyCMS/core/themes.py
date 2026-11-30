# core/themes.py
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select

from core.db import AsyncSessionLocal
from core.hooks import hooks
from core.i18n import _
from core.logger import get_logger
from core.models import Option

logger = get_logger("Themes")

BASE_DIR = Path(__file__).resolve().parent.parent
THEMES_DIR = BASE_DIR / "content" / "themes"


@dataclass(slots=True, kw_only=True)
class ThemeInfo:
    slug: str
    name: str
    version: str = "1.0.0"
    author: str = "Anónimo"
    description: str = ""
    parent: str | None = "default"
    folder_path: Path
    external_css: list[str] = field(default_factory=list)
    internal_css: list[str] = field(default_factory=list)


class ThemeManager:
    """Gestor de temas con soporte de herencia, plantillas globales y CSS internos/externos."""

    def __init__(self, themes_dir: Path) -> None:
        self.themes_dir = themes_dir
        self.active_theme_slug: str = "default"
        self._registry: dict[str, ThemeInfo] = {}

        # Entorno Jinja2 dinámico que se actualiza al cambiar de tema
        self.env = Environment(
            loader=self._build_loader("default"),
            autoescape=select_autoescape(["html", "xml"]),
        )
        self._register_globals()
        self.templates = Jinja2Templates(env=self.env)

    def _register_globals(self) -> None:
        """Inyecta helpers globales disponibles en cualquier plantilla de cualquier tema."""
        self.env.globals["_"] = _
        self.env.globals["wp_head"] = lambda: hooks.do_action_to_string("wp_head")
        self.env.globals["wp_footer"] = lambda: hooks.do_action_to_string("wp_footer")
        self.env.globals["theme_asset"] = self.get_asset_url

    def discover_themes(self) -> dict[str, ThemeInfo]:
        """Escanea content/themes/ y lee el theme.json de cada carpeta."""
        self._registry.clear()
        if not self.themes_dir.exists():
            self.themes_dir.mkdir(parents=True, exist_ok=True)

        for folder in self.themes_dir.iterdir():
            if not folder.is_dir():
                continue

            slug = folder.name
            manifest_file = folder / "theme.json"
            data: dict[str, Any] = {}

            if manifest_file.is_file():
                try:
                    data = json.loads(manifest_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError as e:
                    logger.error(f"Error leyendo theme.json en '{slug}': {e}")

            styles = data.get("styles", {})
            self._registry[slug] = ThemeInfo(
                slug=slug,
                name=data.get("name", slug.replace("-", " ").title()),
                version=data.get("version", "1.0.0"),
                author=data.get("author", "Desconocido"),
                description=data.get("description", ""),
                parent=data.get("parent", "default") if slug != "default" else None,
                folder_path=folder,
                external_css=styles.get("external", []),
                internal_css=styles.get("internal", []),
            )

        logger.info(f"🎨 Temas descubiertos: {len(self._registry)}")
        return self._registry

    def _build_loader(self, theme_slug: str) -> ChoiceLoader:
        """
        Construye el orden de búsqueda de plantillas en cascada:
        1. Carpeta del tema activo
        2. Carpeta del tema padre (si existe)
        3. Carpeta global 'default'
        """
        search_paths: list[Path] = []
        active_path = self.themes_dir / theme_slug
        if active_path.exists():
            search_paths.append(active_path)

        theme_info = self._registry.get(theme_slug)
        if theme_info and theme_info.parent:
            parent_path = self.themes_dir / theme_info.parent
            if parent_path.exists() and parent_path not in search_paths:
                search_paths.append(parent_path)

        default_path = self.themes_dir / "default"
        if default_path.exists() and default_path not in search_paths:
            search_paths.append(default_path)

        return ChoiceLoader([FileSystemLoader(str(p)) for p in search_paths])

    async def load_active_theme_from_db(self) -> None:
        """Carga el tema activo guardado en PostgreSQL al iniciar el servidor."""
        self.discover_themes()
        async with AsyncSessionLocal() as session:
            opt = await session.get(Option, "active_theme")
            slug = opt.value if opt and opt.value in self._registry else "default"

        self.apply_theme(slug)
        # Registramos el inyector automático de CSS en wp_head
        hooks.add_action("wp_head", self.render_theme_styles, priority=5)

    def apply_theme(self, theme_slug: str) -> bool:
        """Cambia el loader de Jinja2 en caliente sin reiniciar el servidor."""
        if theme_slug not in self._registry:
            logger.warning(f"Tema '{theme_slug}' no encontrado. Usando 'default'.")
            theme_slug = "default"

        self.active_theme_slug = theme_slug
        self.env.loader = self._build_loader(theme_slug)
        if self.env.cache is not None:
            self.env.cache.clear()

        logger.info(f"🎨 Tema activo aplicado: {theme_slug}")
        return True

    async def set_active_theme(self, theme_slug: str) -> bool:
        """Guarda el nuevo tema activo en PostgreSQL y lo aplica al instante."""
        self.discover_themes()
        if theme_slug not in self._registry:
            return False

        async with AsyncSessionLocal() as session:
            opt = await session.get(Option, "active_theme")
            if opt:
                opt.value = theme_slug
            else:
                session.add(Option(key="active_theme", value=theme_slug))
            await session.commit()

        return self.apply_theme(theme_slug)

    def get_asset_url(self, relative_path: str) -> str:
        """
        Helper para plantillas HTML: {{ theme_asset('assets/logo.png') }}
        Si el archivo no existe en el tema activo, hace fallback al tema padre o default.
        """
        clean_path = relative_path.lstrip("/")
        candidates = [self.active_theme_slug]

        theme_info = self._registry.get(self.active_theme_slug)
        if theme_info and theme_info.parent:
            candidates.append(theme_info.parent)
        if "default" not in candidates:
            candidates.append("default")

        for slug in candidates:
            if (self.themes_dir / slug / clean_path).is_file():
                return f"/themes/{slug}/{clean_path}"

        return f"/themes/{self.active_theme_slug}/{clean_path}"

    def render_theme_styles(self) -> str:
        """Genera las etiquetas <link> de CSS externos e internos para wp_head."""
        theme = self._registry.get(self.active_theme_slug)
        if not theme:
            return ""

        tags: list[str] = []

        # 1. CSS Externos (CDNs, Google Fonts, etc.)
        for url in theme.external_css:
            tags.append(f'<link rel="stylesheet" href="{url}">')

        # 2. CSS Internos del tema activo
        for css_file in theme.internal_css:
            url = self.get_asset_url(css_file)
            tags.append(f'<link rel="stylesheet" href="{url}">')

        return "\n    ".join(tags)

    def resolve_template(self, post_type: str, custom_template: str | None = None) -> str:
        """
        Jerarquía de plantillas estilo WordPress:
        1. Plantilla personalizada asignada al post (si existe)
        2. page.html / single-{post_type}.html / single.html
        3. index.html (respaldo final)
        """
        candidates: list[str] = []
        if custom_template:
            candidates.append(custom_template)

        match post_type:
            case "page":
                candidates.extend(["page.html", "index.html"])
            case "post":
                candidates.extend(["single.html", "index.html"])
            case custom_type:
                candidates.extend([f"single-{custom_type}.html", "single.html", "index.html"])

        # Jinja2 busca cada candidato respetando la cascada: tema activo -> padre -> default
        for tpl in candidates:
            try:
                self.env.get_template(tpl)
                return tpl
            except Exception:
                continue

        return "index.html"

    def list_themes(self) -> list[ThemeInfo]:
        self.discover_themes()
        return list(self._registry.values())


# Instancia global
theme_manager = ThemeManager(THEMES_DIR)
