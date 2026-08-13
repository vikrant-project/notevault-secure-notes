"""HTML-strip helpers for text fields (titles, tags).

V2 audit hardened (DEEP-01): note titles used to be stored verbatim and could
carry raw `<script>` payloads through to non-React clients (mobile apps,
direct API consumers, the public share JSON). We now strip ALL HTML from
titles server-side before persistence. Bodies remain untouched — Markdown
fidelity is a product requirement and rehype-sanitize handles the render
side (BUG-07).
"""
import bleach


def strip_html(value: str) -> str:
    """Remove every tag and attribute from `value`; keep the visible text.

    Uses `bleach.clean` with empty allow-lists and `strip=True`. HTML entities
    are NOT decoded — `&lt;script&gt;` stays literal. That's intentional: the
    field is treated as plain text, not markup.
    """
    if not value:
        return ""
    return bleach.clean(value, tags=[], attributes={}, strip=True, strip_comments=True)
