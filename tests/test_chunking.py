"""Tests for plain-text chunking (app/services/chunking.py)."""
from app.services.chunking import chunk_text


def test_empty_text_returns_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_short_text_returns_single_unchanged_chunk():
    text = "This is a short paragraph well under the chunk size."
    assert chunk_text(text, chunk_size=1000, overlap=150) == [text]


def test_multiple_paragraphs_pack_into_chunks_with_overlap():
    # Each paragraph is 60 chars; chunk_size=150 forces a split after ~2 paragraphs.
    paragraphs = [f"Paragraph number {i:02d}. " * 3 for i in range(6)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, chunk_size=150, overlap=30)

    assert len(chunks) >= 2
    # The overlap carried from the end of one chunk should reappear at the
    # start of the next, so a fact split across the boundary isn't lost.
    for prev_chunk, next_chunk in zip(chunks, chunks[1:]):
        carried = prev_chunk[-30:]
        assert carried in next_chunk


def test_oversized_paragraph_is_hard_split():
    # One paragraph with no blank lines at all, far bigger than chunk_size.
    huge_paragraph = "word " * 500  # ~2500 chars, no "\n\n" anywhere
    chunks = chunk_text(huge_paragraph, chunk_size=200, overlap=20)

    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)
    # Reassembling without overlap should recover the original content.
    assert chunks[0] in huge_paragraph


def test_long_text_with_no_paragraph_breaks_still_splits():
    text = "x" * 3000
    chunks = chunk_text(text, chunk_size=500, overlap=50)

    assert len(chunks) > 1
    assert all(len(c) <= 500 for c in chunks)
