"""Clinic documents (Member C stores them; Member A's knowledge base searches them).

Public API for the brain:
    list_documents(business_id) -> [{"id", "filename", "text", "chars", "uploaded_at"}]
    get_document(doc_id) -> dict | None
"""

import io
import re

from . import db

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 200_000
ALLOWED = {".pdf", ".txt", ".md", ".csv"}


class DocumentError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> tuple[str, int | None]:
    """Return (plain text, page count or None)."""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        raise DocumentError(f"Unsupported file type '{ext or '?'}'. Upload PDF, TXT, MD or CSV.")
    if ext == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [(p.extract_text() or "") for p in reader.pages]
        except Exception as e:
            raise DocumentError(f"Could not read PDF: {e}")
        text = "\n\n".join(f"[page {i + 1}]\n{t.strip()}" for i, t in enumerate(pages) if t.strip())
        if not text.strip():
            raise DocumentError("This PDF has no selectable text (it may be a scanned image).")
        return text, len(pages)
    for enc in ("utf-8-sig", "utf-16", "cp1256", "latin-1"):  # cp1256 = Windows Urdu/Arabic
        try:
            return data.decode(enc), None
        except UnicodeDecodeError:
            continue
    raise DocumentError("Could not decode the text file.")


def add_document(filename: str, data: bytes, mime: str | None = None, business_id: str = "muskaan-dental") -> dict:
    filename = re.sub(r"[^\w.\- ()؀-ۿ]", "_", (filename or "document").strip())[:120]
    if not data:
        raise DocumentError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise DocumentError("File is larger than 5 MB.")
    text, pages = extract_text(filename, data)
    text = re.sub(r"[ \t]+\n", "\n", text).strip()[:MAX_CHARS]
    with db.connect() as c:
        cur = c.execute(
            "INSERT INTO documents(business_id, filename, mime, text, chars, pages) VALUES (?,?,?,?,?,?)",
            (business_id, filename, mime, text, len(text), pages),
        )
        row = c.execute("SELECT * FROM documents WHERE id=?", (cur.lastrowid,)).fetchone()
    return _public(row, with_text=False)


def _public(row, with_text: bool) -> dict:
    d = {k: row[k] for k in ("id", "filename", "mime", "chars", "pages", "uploaded_at")}
    if with_text:
        d["text"] = row["text"]
    else:
        d["preview"] = row["text"][:280]
    return d


def list_documents(business_id: str = "muskaan-dental", with_text: bool = True) -> list[dict]:
    with db.connect() as c:
        rows = c.execute("SELECT * FROM documents WHERE business_id=? ORDER BY id DESC", (business_id,)).fetchall()
    return [_public(r, with_text) for r in rows]


def get_document(doc_id: int) -> dict | None:
    with db.connect() as c:
        r = c.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    return _public(r, True) if r else None


def delete_document(doc_id: int) -> bool:
    with db.connect() as c:
        return c.execute("DELETE FROM documents WHERE id=?", (doc_id,)).rowcount > 0
