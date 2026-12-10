"""Pictures of PDF pages, for files whose text cannot be extracted (scans and drawings)."""

import io

import pypdfium2

# Longest side in pixels: enough to read a title block or a form heading, small enough to send cheaply
MAX_SIDE = 1024


def render_first_page(data: bytes) -> bytes | None:
    """The first page as a PNG, or None if the file cannot be opened as a PDF."""
    try:
        document = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError:
        return None
    try:
        if len(document) == 0:
            return None
        page = document[0]
        width, height = page.get_size()  # in points (1/72 inch)
        image = page.render(scale=MAX_SIDE / max(width, height)).to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()
    finally:
        document.close()
