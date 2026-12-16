"""Turn a tailored resume into a PDF the ATS can accept.

The writer uses only the standard library. Helvetica covers Latin-1.
Characters outside that set are replaced, and the markdown file is never
the file we upload.
"""

from __future__ import annotations

from pathlib import Path


def markdown_to_pdf(text: str) -> bytes:
    """A multi-page text PDF. The bytes start with the PDF header."""
    lines = _lines(text)
    pages = [lines[index : index + 46] for index in range(0, max(len(lines), 1), 46)]
    if not pages:
        pages = [[""]]
    return _document(pages)


def uploadable_resume(directory: Path, resume_md: str, original_pdf: bytes | None = None) -> str:
    """Write resume.pdf from the tailored text, or from the original upload.

    Returns "" when neither source is a PDF we can attach. Never returns a
    markdown path.
    """
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "resume.pdf"
    body = (resume_md or "").strip()
    if body:
        target.write_bytes(markdown_to_pdf(body))
    elif original_pdf and original_pdf.startswith(b"%PDF"):
        target.write_bytes(original_pdf)
    else:
        return ""
    if target.suffix.casefold() != ".pdf" or not target.read_bytes().startswith(b"%PDF"):
        raise RuntimeError("refusing to upload a resume that is not a PDF")
    return str(target)


def _lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        cleaned = raw.replace("\t", "    ").rstrip()
        if cleaned.startswith("#"):
            cleaned = cleaned.lstrip("#").strip()
        if len(cleaned) <= 90:
            lines.append(cleaned)
            continue
        while cleaned:
            lines.append(cleaned[:90])
            cleaned = cleaned[90:]
    return lines or [""]


def _encode(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _page_stream(lines: list[str]) -> bytes:
    commands = ["BT", "/F1 11 Tf", "14 TL", "54 740 Td"]
    first = True
    for line in lines:
        encoded = _encode(line)
        if first:
            commands.append(f"({encoded}) Tj")
            first = False
        else:
            commands.append(f"T* ({encoded}) Tj")
    commands.append("ET")
    return "\n".join(commands).encode("latin-1", errors="replace")


def _document(pages: list[list[str]]) -> bytes:
    streams = [_page_stream(page) for page in pages]
    # Objects: 1 catalog, 2 pages, then for each page a page object and a contents object, then the font.
    objects: list[bytes] = []
    font_id = 3 + len(streams) * 2
    page_ids = [3 + index * 2 for index in range(len(streams))]
    content_ids = [page_id + 1 for page_id in page_ids]
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Count {len(streams)} /Kids [{kids}] >>".encode("ascii"))
    for page_id, content_id, stream in zip(page_ids, content_ids, streams, strict=True):
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
            ).encode("ascii")
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)
