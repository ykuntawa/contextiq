"""
Plain-text chunking for /ask's retrieval index (app/services/retrieval.py).

No tiktoken/langchain — neither is a dependency, and chars are a fine-enough
proxy for chunk size at this scale (same "chars/4" heuristic already used
for token estimation elsewhere in this codebase). Splits on paragraph
boundaries first so a chunk boundary rarely lands mid-sentence; a single
paragraph longer than chunk_size (e.g. a giant table dump from an .xlsx)
falls back to a hard character-window split.
"""

_DEFAULT_CHUNK_SIZE = 1000
_DEFAULT_OVERLAP = 150


def _split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.split("\n\n") if p.strip()]


def _hard_split(paragraph: str, chunk_size: int, overlap: int) -> list[str]:
    """Character-window split for a single paragraph too big to fit in one chunk."""
    chunks = []
    start = 0
    while start < len(paragraph):
        end = start + chunk_size
        chunks.append(paragraph[start:end])
        if end >= len(paragraph):
            break
        start = end - overlap
    return chunks


def chunk_text(
    text: str, chunk_size: int = _DEFAULT_CHUNK_SIZE, overlap: int = _DEFAULT_OVERLAP
) -> list[str]:
    """
    Greedily pack paragraphs into ~chunk_size-character chunks, carrying the
    last `overlap` characters of each chunk into the start of the next so a
    fact split across a paragraph boundary still appears whole in at least
    one chunk. Returns [] for empty/whitespace-only input.
    """
    paragraphs = _split_paragraphs(text)
    if not paragraphs:
        return []

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if len(paragraph) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_hard_split(paragraph, chunk_size, overlap))
            continue

        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            chunks.append(current)
            carry = current[-overlap:] if overlap > 0 else ""
            current = f"{carry}\n\n{paragraph}" if carry else paragraph

    if current:
        chunks.append(current)

    return chunks
