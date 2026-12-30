"""Crawler: captura de pagina com evidencia verificavel.

O coletor produz um ``PageSnapshot`` - um retrato fiel da pagina com tudo que o
agente precisa para julgar:

* HTML renderizado (pos-JavaScript)
* elementos relevantes com seletor, papel, nome acessivel e caixa
* **ordem real de foco** (obtida pressionando Tab no navegador)
* capturas de tela (pagina inteira e viewport)
* resultado do axe-core (baseline deterministico)
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from aegis.collect.axe import AxeRunner
from aegis.collect.dom import clean_box, collect_script
from aegis.logging import get_logger
from aegis.utils import slugify, stable_id

log = get_logger(__name__)

MAX_FOCUS_STEPS = 40

_WaitUntil = Literal["commit", "domcontentloaded", "load", "networkidle"]

# Valores aceitos pelo Playwright para ``wait_until``.
_WAIT_UNTIL_BY_NAME: Final[dict[str, _WaitUntil]] = {
    "commit": "commit",
    "domcontentloaded": "domcontentloaded",
    "load": "load",
    "networkidle": "networkidle",
}


def _system_chromium_path() -> str | None:
    """Localiza um Chromium/Chrome do sistema (Cloud/Docker/Linux)."""
    override = os.environ.get("AEGIS_BROWSER_EXECUTABLE", "").strip()
    if override and Path(override).exists():
        return override
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def _looks_like_missing_browser(exc: Exception) -> bool:
    """True quando o Playwright acusa o binario do navegador ausente."""
    text = str(exc)
    return (
        "Executable doesn't exist" in text
        or "Please run the following command to download new browsers" in text
    )


def _install_playwright_chromium() -> bool:
    """Baixa o Chromium do Playwright uma vez (ex.: Streamlit Cloud)."""
    log.warning("playwright.browser_missing_installing")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:  # pragma: no cover - falha de rede/ambiente
        log.warning("playwright.browser_install_failed", error=str(exc))
        return False
    if proc.returncode != 0:  # pragma: no cover - falha de download
        log.warning(
            "playwright.browser_install_failed",
            returncode=proc.returncode,
            output=(proc.stderr or proc.stdout)[-500:],
        )
        return False
    log.info("playwright.browser_installed")
    return True


def _wait_until(value: str) -> _WaitUntil:
    """Converte o valor de configuracao no Literal aceito pelo Playwright.

    Valor fora da lista segue intacto: quem valida e rejeita e o proprio
    Playwright, com a mensagem de sempre.
    """
    if value in _WAIT_UNTIL_BY_NAME:
        return _WAIT_UNTIL_BY_NAME[value]
    # Fora da lista o valor original e repassado ao Playwright (que o rejeita).
    return cast("_WaitUntil", value)


class ElementNode(BaseModel):
    """Elemento relevante extraido do DOM."""

    model_config = ConfigDict(frozen=True)

    index: int
    selector: str
    tag: str
    role: str = ""
    text: str = ""
    accessible_name: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    html: str = ""
    box: list[float] | None = None
    visible: bool = True
    focusable: bool = False
    aria_hidden: bool = False
    in_main: bool = False
    headings: str = ""
    lang: str = ""
    document_lang: str = ""

    @property
    def is_image(self) -> bool:
        """E uma imagem?"""
        return self.tag == "img"

    @property
    def is_link(self) -> bool:
        """E um link?"""
        return self.tag == "a" and "href" in self.attributes

    @property
    def is_form_field(self) -> bool:
        """E um campo de formulario?"""
        return self.tag in {"input", "select", "textarea"}

    @property
    def is_heading(self) -> bool:
        """E um titulo?"""
        return self.tag.startswith("h") and len(self.tag) == 2


class FocusStep(BaseModel):
    """Um passo da ordem de foco."""

    model_config = ConfigDict(frozen=True)

    order: int
    selector: str
    tag: str
    name: str = ""
    box: list[float] | None = None


class PageSnapshot(BaseModel):
    """Retrato completo de uma pagina auditada."""

    url: str
    title: str = ""
    lang: str = ""
    html: str = ""
    elements: list[ElementNode] = Field(default_factory=list)
    focus_order: list[FocusStep] = Field(default_factory=list)
    axe: dict[str, Any] = Field(default_factory=dict)
    screenshots: dict[str, str] = Field(default_factory=dict)
    capture_dir: str = ""
    total_elements: int = 0
    interactive_count: int = 0
    duration_ms: int = 0

    def element_by_selector(self, selector: str) -> ElementNode | None:
        """Busca um elemento pelo seletor CSS."""
        for element in self.elements:
            if element.selector == selector:
                return element
        return None

    @property
    def images(self) -> list[ElementNode]:
        """Todas as imagens da pagina."""
        return [element for element in self.elements if element.is_image]

    @property
    def links(self) -> list[ElementNode]:
        """Todos os links da pagina."""
        return [element for element in self.elements if element.is_link]

    @property
    def form_fields(self) -> list[ElementNode]:
        """Todos os campos de formulario."""
        return [element for element in self.elements if element.is_form_field]

    @property
    def headings(self) -> list[ElementNode]:
        """Todos os titulos."""
        return [element for element in self.elements if element.is_heading]

    @property
    def buttons(self) -> list[ElementNode]:
        """Todos os botoes."""
        return [element for element in self.elements if element.tag == "button"]


@dataclass(slots=True)
class CaptureResult:
    """Resultado bruto da captura, antes de virar ``PageSnapshot``."""

    url: str
    title: str
    lang: str
    html: str
    raw_elements: list[dict[str, Any]] = field(default_factory=list)
    focus_order: list[dict[str, Any]] = field(default_factory=list)
    axe: dict[str, Any] = field(default_factory=dict)
    screenshots: dict[str, str] = field(default_factory=dict)
    capture_dir: str = ""
    total_elements: int = 0
    interactive_count: int = 0


class PageCollector:
    """Captura paginas web com Playwright."""

    def __init__(
        self,
        *,
        user_agent: str = "aegis-a11y/0.1",
        viewport: tuple[int, int] = (1280, 900),
        timeout_ms: int = 30_000,
        wait_until: str = "networkidle",
        artifacts_dir: Path | None = None,
        headless: bool = True,
    ) -> None:
        self.user_agent = user_agent
        self.viewport = viewport
        self.timeout_ms = timeout_ms
        self.wait_until = wait_until
        self.artifacts_dir = artifacts_dir
        self.headless = headless
        self._axe = AxeRunner()

    async def capture(self, url: str) -> PageSnapshot:
        """Captura uma pagina e devolve o snapshot."""
        from playwright.async_api import async_playwright

        started = asyncio.get_running_loop().time()
        timeout = self.timeout_ms

        async with async_playwright() as playwright:
            launch_kwargs: dict[str, Any] = {"headless": self.headless}
            system_chromium = _system_chromium_path()
            if system_chromium is not None:
                launch_kwargs["executable_path"] = system_chromium
                launch_kwargs["args"] = ["--no-sandbox", "--disable-dev-shm-usage"]
            try:
                browser = await playwright.chromium.launch(**launch_kwargs)
            except Exception as exc:
                if system_chromium is not None:
                    log.warning("capture.system_chromium_failed", error=str(exc))
                if system_chromium is not None or _looks_like_missing_browser(exc):
                    await asyncio.to_thread(_install_playwright_chromium)
                    browser = await playwright.chromium.launch(headless=self.headless)
                else:
                    raise
            context = await browser.new_context(
                user_agent=self.user_agent,
                viewport={"width": self.viewport[0], "height": self.viewport[1]},
                locale="pt-BR",
            )
            page = await context.new_page()
            page.set_default_timeout(timeout)
            try:
                await page.goto(url, wait_until=_wait_until(self.wait_until), timeout=timeout)
                result = await self._capture_page(page, url)
            finally:
                await context.close()
                await browser.close()

        duration_ms = int((asyncio.get_running_loop().time() - started) * 1000)
        return self._to_snapshot(result, duration_ms)

    def capture_sync(self, url: str) -> PageSnapshot:
        """Versao sincrona de :meth:`capture` (para CLI e endpoints sync)."""
        return asyncio.run(self.capture(url))

    async def capture_html(self, html: str, *, url: str = "https://exemplo.local/") -> PageSnapshot:
        """Captura uma pagina a partir de HTML local (usado nas evals).

        O HTML e gravado em um arquivo temporario e navigated via ``file://``,
        de modo que a pagina se comporta como uma pagina real (scripts, CSS,
        layout e foco) sem depender de rede.
        """
        import tempfile

        with tempfile.TemporaryDirectory(prefix="aegis-eval-") as tmp:
            path = Path(tmp) / "page.html"
            path.write_text(html, encoding="utf-8")
            return await self.capture(path.as_uri())

    def capture_html_sync(self, html: str, *, url: str = "https://exemplo.local/") -> PageSnapshot:
        """Versao sincrona de :meth:`capture_html`."""
        return asyncio.run(self.capture_html(html, url=url))

    async def _capture_page(self, page: Any, url: str) -> CaptureResult:
        """Executa a captura dentro de uma pagina ja carregada."""
        await page.wait_for_timeout(400)

        raw = await page.evaluate(collect_script())
        axe_result = await self._axe.run(page)
        focus_order = await self._capture_focus_order(page)

        html = await page.content()
        capture_dir = await asyncio.to_thread(self._artifact_dir, url)
        screenshots = await self._capture_screenshots(page, capture_dir)

        return CaptureResult(
            url=url,
            title=raw.get("title", ""),
            lang=raw.get("lang", ""),
            html=html,
            raw_elements=raw.get("elements", []),
            focus_order=focus_order,
            axe=axe_result,
            screenshots=screenshots,
            capture_dir=str(capture_dir),
            total_elements=int(raw.get("total_elements", 0)),
            interactive_count=int(raw.get("interactive_count", 0)),
        )

    async def _capture_focus_order(self, page: Any) -> list[dict[str, Any]]:
        """Descobre a ordem real de foco pressionando Tab."""
        await page.evaluate("() => document.body.focus()")
        order: list[dict[str, Any]] = []
        seen: set[str] = set()

        for _step in range(MAX_FOCUS_STEPS):
            try:
                await page.keyboard.press("Tab")
            except Exception:  # pragma: no cover - navegacao sem foco
                break
            active = await page.evaluate(
                """() => {
                    const el = document.activeElement;
                    if (!el || el === document.body) return null;
                    return { tag: el.tagName.toLowerCase(),
                             name: (el.getAttribute('aria-label') || el.innerText || el.value || '').trim().slice(0, 120) };
                }"""
            )
            if not active:
                continue
            selector = await self._active_selector(page)
            if not selector or selector in seen:
                continue
            seen.add(selector)
            order.append(
                {
                    "order": len(order),
                    "selector": selector,
                    "tag": active.get("tag", ""),
                    "name": active.get("name", ""),
                }
            )
        return order

    async def _active_selector(self, page: Any) -> str:
        """Seletor do elemento com foco no momento."""
        selector = await page.evaluate(
            """() => {
                const el = document.activeElement;
                if (!el || el === document.body) return null;
                const parts = [];
                let node = el;
                let depth = 0;
                while (node && node.nodeType === 1 && depth < 12) {
                    let part = node.tagName.toLowerCase();
                    if (node.id && document.querySelectorAll('#' + CSS.escape(node.id)).length === 1) {
                        parts.unshift('#' + CSS.escape(node.id));
                        break;
                    }
                    const parent = node.parentElement;
                    if (parent) {
                        const siblings = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
                        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
                    }
                    parts.unshift(part);
                    node = node.parentElement;
                    depth += 1;
                }
                return parts.join(' > ');
            }"""
        )
        # Sem elemento em foco o script devolve null: vazio nao tem seletor util.
        return selector if isinstance(selector, str) else ""

    async def _capture_screenshots(self, page: Any, capture_dir: Path) -> dict[str, str]:
        """Captura pagina inteira e viewport."""
        await asyncio.to_thread(capture_dir.mkdir, parents=True, exist_ok=True)
        shots: dict[str, str] = {}

        full_path = capture_dir / "page-full.png"
        try:
            await page.screenshot(path=str(full_path), full_page=True)
            shots["full_page"] = str(full_path)
        except Exception as exc:  # pragma: no cover - paginas muito longas
            log.warning("capture.full_screenshot_failed", error=str(exc))

        viewport_path = capture_dir / "page-viewport.png"
        try:
            await page.screenshot(path=str(viewport_path), full_page=False)
            shots["viewport"] = str(viewport_path)
        except Exception as exc:  # pragma: no cover
            log.warning("capture.viewport_screenshot_failed", error=str(exc))

        return shots

    def _artifact_dir(self, url: str) -> Path:
        """Diretorio de artefatos da captura."""
        base = self.artifacts_dir or Path(".aegis/artifacts")
        name = stable_id("capture", url, str(self.viewport))
        directory = base / name
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @staticmethod
    def _to_snapshot(result: CaptureResult, duration_ms: int) -> PageSnapshot:
        """Converte o resultado bruto no snapshot tipado."""
        elements: list[ElementNode] = []
        for raw in result.raw_elements:
            elements.append(
                ElementNode(
                    index=int(raw.get("index", 0)),
                    selector=str(raw.get("selector", "")),
                    tag=str(raw.get("tag", "")),
                    role=str(raw.get("role", "")),
                    text=str(raw.get("text", "")),
                    accessible_name=str(raw.get("accessible_name", "")),
                    attributes={str(k): str(v) for k, v in (raw.get("attributes") or {}).items()},
                    html=str(raw.get("html", "")),
                    box=clean_box(raw.get("box")),
                    visible=bool(raw.get("visible", True)),
                    focusable=bool(raw.get("focusable", False)),
                    aria_hidden=bool(raw.get("aria_hidden", False)),
                    in_main=bool(raw.get("in_main", False)),
                    headings=str(raw.get("headings", "")),
                    lang=str(raw.get("lang", "")),
                    document_lang=str(raw.get("document_lang", "")),
                )
            )

        focus_order = [
            FocusStep(
                order=int(step.get("order", 0)),
                selector=str(step.get("selector", "")),
                tag=str(step.get("tag", "")),
                name=str(step.get("name", "")),
                box=clean_box(step.get("box")),
            )
            for step in result.focus_order
        ]

        return PageSnapshot(
            url=result.url,
            title=result.title,
            lang=result.lang,
            html=result.html,
            elements=elements,
            focus_order=focus_order,
            axe=result.axe,
            screenshots=result.screenshots,
            capture_dir=result.capture_dir,
            total_elements=result.total_elements,
            interactive_count=result.interactive_count,
            duration_ms=duration_ms,
        )


def snapshot_name(url: str) -> str:
    """Nome legivel de uma captura."""
    return slugify(url)[:60]
