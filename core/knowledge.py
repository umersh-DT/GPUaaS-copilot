"""Knowledge base loader for price lists (.xlsx/.csv/.md), SOPs (.pdf/.docx/.md), and voice examples."""
from __future__ import annotations

from pathlib import Path
import pandas as pd
from docx import Document
from pypdf import PdfReader

from core.config import KNOWLEDGE_DIR

SUPPORTED_EXTENSIONS = {".md", ".txt", ".csv", ".pdf", ".xlsx", ".docx"}


def list_knowledge_files() -> list[Path]:
    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    files = [
        p for p in sorted(KNOWLEDGE_DIR.rglob("*"))
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    # Put .md/.txt SOPs, active partners & voice guides first so they are always prioritized
    files.sort(key=lambda p: (0 if p.suffix.lower() in {".md", ".txt"} else 1, str(p).lower()))
    return files


def read_knowledge_file(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(pages).strip()
    if suffix == ".xlsx":
        xl = pd.ExcelFile(path)
        parts: list[str] = []
        for sheet in xl.sheet_names:
            df = xl.parse(sheet).dropna(how="all").dropna(axis=1, how="all")
            if df.empty:
                continue
            parts.append(f"--- Sheet: {sheet} ---\n{df.to_csv(index=False).strip()}")
        return "\n\n".join(parts).strip()
    if suffix == ".docx":
        doc = Document(str(path))
        lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines).strip()
    return path.read_text(encoding="utf-8", errors="replace").strip()


def load_all_knowledge(max_chars: int = 250000) -> str:
    """Concatenate all knowledge files into a structured prompt block."""
    files = list_knowledge_files()
    if not files:
        return "No knowledge base files found."

    sections: list[str] = []
    total = 0
    for f in files:
        rel_name = str(f.relative_to(KNOWLEDGE_DIR))
        try:
            content = read_knowledge_file(f)
        except Exception as exc:
            content = f"[Error reading {rel_name}: {exc}]"
        block = f"=== FILE: {rel_name} ===\n{content}\n"
        if total + len(block) > max_chars:
            remaining = max_chars - total
            if remaining > 200:
                sections.append(block[:remaining] + "\n...[truncated]")
            break
        sections.append(block)
        total += len(block)

    return "\n".join(sections)


def save_text_file(filename: str, content: str) -> Path:
    safe_name = Path(filename).name
    target = KNOWLEDGE_DIR / safe_name
    target.write_text(content, encoding="utf-8")
    return target


def save_uploaded_bytes(filename: str, data: bytes) -> Path:
    safe_name = Path(filename).name
    target = KNOWLEDGE_DIR / safe_name
    target.write_bytes(data)
    return target


def delete_knowledge_file(path_or_name: str | Path) -> bool:
    target = Path(path_or_name)
    if not target.is_absolute():
        target = KNOWLEDGE_DIR / target.name
    if target.exists() and target.is_file() and KNOWLEDGE_DIR in target.parents:
        target.unlink()
        return True
    return False
