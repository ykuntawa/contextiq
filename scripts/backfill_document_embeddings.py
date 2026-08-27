"""
One-off backfill: embed every ApplicationDocument uploaded before
/ask shipped (the upload-endpoint hook only fires for documents uploaded
*after* this deploy). Not a permanent endpoint — run manually once:

    python3 scripts/backfill_document_embeddings.py

Safe to re-run: embed_application_document deletes-then-inserts each
document's chunks, so running this twice never duplicates rows.
"""
import asyncio
import logging

from sqlalchemy import select

from app.db import async_session_factory
from app.models import ApplicationDocument
from app.services.embedding import embed_application_document

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("contextiq.backfill")


async def main():
    async with async_session_factory() as session:
        documents = (
            await session.execute(select(ApplicationDocument.id, ApplicationDocument.tenant_id))
        ).all()

    logger.info("backfill: found %d document(s)", len(documents))

    total_chunks = 0
    for document_id, tenant_id in documents:
        async with async_session_factory() as session:
            count = await embed_application_document(session, tenant_id, document_id)
        total_chunks += count
        logger.info("backfill: document=%s tenant=%s -> %d chunk(s)", document_id, tenant_id, count)

    logger.info("backfill: done — %d document(s), %d total chunk(s)", len(documents), total_chunks)


if __name__ == "__main__":
    asyncio.run(main())
