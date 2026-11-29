from playwright.async_api import async_playwright
from langchain_core.tools import tool
from docx import Document
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

from urllib.parse import urlparse
import ipaddress
import socket
import re
import os
from pathlib import Path
from dotenv import load_dotenv

from ddgs import DDGS

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)


# =================================
# BROWSER MANAGER (used only for reading pages)
# =================================
class BrowserAgent:
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    async def start(self):
        try:
            self.playwright = await async_playwright().start()
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-translate",
                "--mute-audio",
                "--blink-settings=imagesEnabled=false",
            ]
            try:
                # First attempt to use system-installed Google Chrome
                self.browser = await self.playwright.chromium.launch(
                    channel="chrome",
                    headless=True,
                    args=launch_args,
                )
            except Exception:
                # Fallback to default Playwright chromium bundle
                self.browser = await self.playwright.chromium.launch(
                    headless=True,
                    args=launch_args,
                )
            self.context = await self.browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 720},
                locale="en-US",
                timezone_id="America/New_York",
                java_script_enabled=True,
            )

            # Block heavy assets (images, fonts, stylesheets, media) to speed up navigation by ~80%
            async def _block_heavy_assets(route):
                req = route.request
                if req.resource_type in ("image", "media", "font", "stylesheet"):
                    await route.abort()
                else:
                    await route.continue_()

            await self.context.route("**/*", _block_heavy_assets)
            await self.context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            self.page = await self.context.new_page()
            print("[BROWSER] Playwright Headless Browser (fast asset-blocked mode) started successfully")
        except Exception as e:
            print(f"[BROWSER] Playwright browser not available ({e}). Fast HTTP fallback active.")
            self.browser = None
            self.context = None
            self.page = None

    async def validate_url(self, url: str):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Only HTTP and HTTPS URLs are allowed")
        if not parsed.hostname:
            raise ValueError("Invalid URL")
        host = parsed.hostname.lower()
        if host == "localhost" or host.endswith(".local"):
            raise ValueError("Local addresses are blocked")
        try:
            addresses = socket.getaddrinfo(parsed.hostname, None, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise ValueError(f"Could not resolve host: {e}")
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_reserved or ip.is_multicast or not ip.is_global):
                raise ValueError(f"Blocked non-public address: {ip}")

    async def read_webpage(self, url: str):
        print(f"[BROWSER] Reading: {url}")
        try:
            await self.validate_url(url)
        except Exception as e:
            return f"READ_FAILED: {e}"

        # 1. FAST PATH: Lightweight async HTTP fetch (200-500ms vs 5-12s in Playwright)
        try:
            import aiohttp
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as session:
                headers = {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/122.0.0.0 Safari/537.36"
                    ),
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.5",
                }
                async with session.get(url, headers=headers) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        clean = re.sub(r"<(script|style|noscript|header|footer|nav|aside)[^>]*>.*?</\1>", "", html, flags=re.DOTALL | re.IGNORECASE)
                        clean = re.sub(r"<[^>]+>", " ", clean)
                        clean = re.sub(r"\s+", " ", clean).strip()
                        # If we extracted readable content and not an empty JS SPA shell, return immediately!
                        if len(clean) > 300 and not any(kw in clean.lower() for kw in ["enable javascript", "javascript required", "you need to enable javascript"]):
                            print(f"[BROWSER] Fast HTTP read complete for {url} ({len(clean)} chars)")
                            return {"url": url, "content": clean[:15000]}
        except Exception:
            pass  # Fallback to Playwright

        # 2. FALLBACK PATH: Optimized Playwright for dynamic / JS-rendered single-page apps
        if self.page:
            try:
                # 5s timeout instead of 12s, with fast domcontentloaded
                await self.page.goto(url, wait_until="domcontentloaded", timeout=5000)
                await self.validate_url(self.page.url)
                content = await self.page.evaluate(
                    """() => {
                        document.querySelectorAll('script,style,noscript,nav,footer,header,aside').forEach(e => e.remove());
                        return document.body ? document.body.innerText : '';
                    }"""
                )
                content = re.sub(r"\n{3,}", "\n\n", content).strip()
                if content:
                    print(f"[BROWSER] Playwright read complete for {url} ({len(content)} chars)")
                    return {"url": self.page.url, "content": content[:15000]}
            except Exception as e:
                print(f"[BROWSER] Playwright read warning ({e})")

        return f"READ_FAILED: Unable to extract content from {url}"

    async def close(self):
        if self.context:
            try:
                await self.context.close()
            except Exception:
                pass
            self.context = None
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass
            self.browser = None
        if self.playwright:
            try:
                await self.playwright.stop()
            except Exception:
                pass
            self.playwright = None
        print("[BROWSER] Closed")


def _fallback_ddg_html_search(query: str, max_results: int = 8) -> list[dict]:
    """Lightweight direct DuckDuckGo HTML fallback when API metasearch engines time out."""
    import urllib.request
    import urllib.parse
    import re
    from html import unescape

    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=12) as response:
        html = response.read().decode("utf-8", errors="ignore")

    results = []
    matches = re.finditer(
        r'<h2 class="result__title">\s*<a[^>]+href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?'
        r'<a[^>]+class="result__snippet"[^>]*>(?P<snippet>.*?)</a>',
        html,
        re.DOTALL,
    )
    for m in matches:
        raw_url = m.group("url")
        if "uddg=" in raw_url:
            actual_url = urllib.parse.unquote(raw_url.split("uddg=")[1].split("&")[0])
        else:
            actual_url = raw_url
        title = re.sub(r"<[^>]+>", "", m.group("title")).strip()
        snippet = re.sub(r"<[^>]+>", "", m.group("snippet")).strip()
        if actual_url and title:
            results.append({
                "title": unescape(title),
                "href": actual_url,
                "body": unescape(snippet),
            })
        if len(results) >= max_results:
            break
    return results


# =================================
# LANGCHAIN TOOLS
# =================================
def get_browser_tools(browser: BrowserAgent):

    @tool
    def search_web(query: str) -> str:
        """
        Search the internet for a query and return up to 8 results.
        Each result contains a title, URL, and snippet.
        Use this tool first, then use read_webpage on the URLs you want to read.
        """
        print(f"\n[TOOL:search_web] Searching for: '{query}'")
        clean_query = (query or "").strip()
        if not clean_query:
            return "SEARCH_FAILED: Empty search query provided"

        results = []
        last_error = None

        # Strategy 1: DDGS with DuckDuckGo backend specifically (avoids Yahoo timeout)
        try:
            results = DDGS(timeout=15).text(clean_query, max_results=8, backend="duckduckgo")
        except Exception as e:
            print(f"[TOOL:search_web] DuckDuckGo backend attempt failed ({e}). Trying alternatives...")
            last_error = e

        # Strategy 2: Fast alternative backends (brave, bing, google)
        if not results:
            try:
                results = DDGS(timeout=15).text(clean_query, max_results=8, backend="brave,bing,google")
            except Exception as e:
                print(f"[TOOL:search_web] Alternative backends failed ({e}). Trying auto backend...")
                last_error = e

        # Strategy 3: DDGS auto backend with longer 20s timeout
        if not results:
            try:
                results = DDGS(timeout=20).text(clean_query, max_results=8)
            except Exception as e:
                print(f"[TOOL:search_web] Auto backend failed ({e})...")
                last_error = e

        # Strategy 4: If query is long (> 7 words), try simplifying the query
        if not results and len(clean_query.split()) > 7:
            simplified = " ".join(clean_query.split()[:6])
            print(f"[TOOL:search_web] Retrying with simplified query: '{simplified}'")
            try:
                results = DDGS(timeout=15).text(simplified, max_results=8, backend="duckduckgo")
            except Exception as e:
                last_error = e

        # Strategy 5: Direct DuckDuckGo HTML fallback
        if not results:
            try:
                print("[TOOL:search_web] Trying direct HTML search fallback...")
                results = _fallback_ddg_html_search(clean_query, max_results=8)
            except Exception as e:
                print(f"[TOOL:search_web] Direct HTML search fallback failed: {e}")
                last_error = e

        if not results:
            print(f"[TOOL:search_web] No results found for: '{clean_query}' (Last error: {last_error})")
            return f"SEARCH_FAILED: {last_error or 'no results returned'}"

        print(f"[TOOL:search_web] Found {len(results)} search results")
        lines = []
        for i, r in enumerate(results, 1):
            lines.append(
                f"{i}. {r.get('title', 'Untitled')}\n"
                f"   URL: {r.get('href', '')}\n"
                f"   {r.get('body', '')}"
            )
        return "\n\n".join(lines)

    @tool
    async def read_webpage(url: str) -> str:
        """
        Visit a public webpage and return its readable text (first 15k chars).
        Use this after search_web returns URLs.
        """
        print(f"\n[TOOL:read_webpage] Ingesting: {url}")
        try:
            result = await browser.read_webpage(url)
            return str(result)
        except Exception as e:
            print(f"[TOOL:read_webpage] Error: {e}")
            return f"READ_FAILED: {e}"

    return [search_web, read_webpage]

def get_document_tools(base_dir: str):
    """
    Create document generation tools that save files into base_dir.
    The agent chooses subdirectories and filenames itself.
    """
    from langchain_core.tools import tool

    @tool
    def save_as_markdown(content: str, relative_path: str) -> str:
        """
        Save text content as a Markdown (.md) file.
        relative_path is relative to the research directory, e.g. 'reports/python/latest.md'.
        The tool will create any missing parent directories automatically.
        """
        try:
            full_path = os.path.join(base_dir, relative_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            return f"SAVED: {full_path}"
        except Exception as e:
            import traceback
            traceback.print_exc()
            return f"SAVE_FAILED: {type(e).__name__}: {e}"

    @tool
    def save_as_docx(content: str, relative_path: str) -> str:
        """
        Save text content as a Word (.docx) file.
        relative_path is relative to the research directory, e.g. 'reports/python/latest.docx'.
        The tool will create any missing parent directories automatically.
        """
        try:
            full_path = os.path.join(base_dir, relative_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            doc = Document()
            for line in content.split("\n"):
                if line.startswith("# "):
                    doc.add_heading(line[2:], level=1)
                elif line.startswith("## "):
                    doc.add_heading(line[3:], level=2)
                elif line.startswith("### "):
                    doc.add_heading(line[4:], level=3)
                else:
                    doc.add_paragraph(line)
            doc.save(full_path)
            return f"SAVED: {full_path}"
        except Exception as e:
            import traceback
            traceback.print_exc()
            return f"SAVE_FAILED: {type(e).__name__}: {e}"

    @tool
    def save_as_pdf(content: str, relative_path: str) -> str:
        """
        Save text content as a PDF file.
        relative_path is relative to the research directory, e.g. 'reports/python/latest.pdf'.
        The tool will create any missing parent directories automatically.
        Use this whenever the user asks for a PDF.
        """
        try:
            full_path = os.path.join(base_dir, relative_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)

            doc = SimpleDocTemplate(full_path, pagesize=letter)
            styles = getSampleStyleSheet()
            story = []
            for raw in content.split("\n"):
                line = raw.rstrip()
                if not line.strip():
                    story.append(Spacer(1, 8))
                    continue
                # Strip Markdown markers so they don't render literally
                if line.startswith("### "):
                    story.append(Paragraph(line[4:], styles["Heading3"]))
                elif line.startswith("## "):
                    story.append(Paragraph(line[3:], styles["Heading2"]))
                elif line.startswith("# "):
                    story.append(Paragraph(line[2:], styles["Heading1"]))
                else:
                    safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    story.append(Paragraph(safe, styles["Normal"]))
                story.append(Spacer(1, 4))

            doc.build(story)
            return f"SAVED: {full_path}"
        except Exception as e:
            import traceback
            traceback.print_exc()
            return f"SAVE_FAILED: {type(e).__name__}: {e}"
    return [save_as_markdown, save_as_docx, save_as_pdf]