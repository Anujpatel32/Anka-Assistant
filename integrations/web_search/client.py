"""Lightweight web search and article extraction with source URLs."""
from __future__ import annotations

import html
import re
import urllib.parse

import httpx

_TAG_RE = re.compile(r"<[^>]+>")
_RESULT_LINK_RE = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)
_SNIPPET_RE = re.compile(
    r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)


def _strip_html(raw: str) -> str:
    txt = _TAG_RE.sub(" ", raw)
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def _decode_ddg_url(href: str) -> str:
    parsed = urllib.parse.urlparse(href)
    qs = urllib.parse.parse_qs(parsed.query)
    if "uddg" in qs and qs["uddg"]:
        return qs["uddg"][0]
    return href


def search_web(query: str = "", max_results: int = 5, **kwargs) -> str:
    """Search the web and return titles, snippets, and source URLs."""
    q = (query or kwargs.get("q") or "").strip()
    if not q:
        raise ValueError("Search query is required.")

    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(q)}"
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            timeout=12.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
    except httpx.RequestError as exc:
        raise RuntimeError(f"Web search failed: {exc}") from exc

    links = _RESULT_LINK_RE.findall(resp.text)
    snippets = _SNIPPET_RE.findall(resp.text)

    if not links:
        return f"No web results found for '{q}'."

    lines: list[str] = [f"Web search results for '{q}':"]
    for idx, (href, title_html) in enumerate(links[:max_results]):
        title = _strip_html(title_html)
        src_url = _decode_ddg_url(href)
        snip = _strip_html(snippets[idx]) if idx < len(snippets) else ""
        lines.append(f"{idx + 1}. {title}\n   Source: {src_url}\n   {snip}")
    return "\n".join(lines)


def read_article(url: str = "", max_chars: int = 3500, **kwargs) -> str:
    """Fetch an article/webpage and extract readable text."""
    target = (url or kwargs.get("link") or "").strip()
    if not target:
        raise ValueError("URL is required.")
    if not target.startswith(("http://", "https://")):
        target = f"https://{target}"

    try:
        resp = httpx.get(
            target,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            timeout=15.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
    except httpx.RequestError as exc:
        raise RuntimeError(f"Failed to read article: {exc}") from exc

    # Remove script/style blocks before stripping tags
    body = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", resp.text, flags=re.DOTALL | re.IGNORECASE)
    text = _strip_html(body)
    return f"Source: {target}\n\n{text[:max_chars]}"
