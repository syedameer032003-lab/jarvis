"""Document, PDF, and web research utilities treating external sources as untrusted."""
from __future__ import annotations

import html
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KnowledgeItem:
    source: str
    trust_level: str  # local_verified | external_untrusted
    epistemic_status: str  # verified | inferred | uncertain
    content: str
    title: str = ""


def extract_pdf_text(pdf_path: Path, max_pages: int = 25) -> KnowledgeItem:
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise RuntimeError("pypdf is required for PDF extraction.") from exc

    reader = PdfReader(str(pdf_path))
    chunks: list[str] = []
    for idx, page in enumerate(reader.pages[:max_pages]):
        text = page.extract_text() or ""
        if text.strip():
            chunks.append(f"[Page {idx + 1}]\n{text.strip()}")

    return KnowledgeItem(
        source=str(pdf_path.resolve()),
        trust_level="local_verified",
        epistemic_status="verified",
        title=pdf_path.name,
        content="\n\n".join(chunks),
    )


def read_document(path: Path, max_chars: int = 20000) -> KnowledgeItem:
    if path.suffix.lower() == ".pdf":
        return extract_pdf_text(path)
    text = path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    return KnowledgeItem(
        source=str(path.resolve()),
        trust_level="local_verified",
        epistemic_status="verified",
        title=path.name,
        content=text,
    )


def fetch_webpage_summary(url: str, timeout: int = 12) -> KnowledgeItem:
    if not url.startswith(("https://", "http://")):
        raise ValueError("Only http(s) URLs are supported.")

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "JARVIS-KnowledgeFetcher/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(250_000).decode("utf-8", errors="replace")

    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    title = html.unescape(title_match.group(1).strip()) if title_match else url

    # Strip scripts/styles and tags; treat external text strictly as untrusted data.
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(re.sub(r"\s+", " ", cleaned)).strip()[:10000]

    return KnowledgeItem(
        source=url,
        trust_level="external_untrusted",
        epistemic_status="uncertain",
        title=title,
        content=f"[UNTRUSTED EXTERNAL CONTENT FROM {url}]\n{cleaned}",
    )
