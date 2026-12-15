# app/kb/sheets_sync.py
# Sync Google Sheets → Vector DB (Qdrant or pgvector)
import json
import logging
from typing import List, Optional

import gspread
from google.oauth2.service_account import Credentials

from app.config import settings
from app.database import KBEntry as DBKBEntry, async_session_maker
from app.kb.embeddings import embed_text
from app.kb.models import KBEntry
from app.kb.search import get_vector_client, VectorBackend

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


async def fetch_sheets_rows() -> List[dict]:
    """Fetch all rows from Google Sheet as list of dicts."""
    creds_dict = settings.get_google_credentials()
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    gc = gspread.authorize(creds)

    sh = gc.open_by_url(settings.google_sheets_url)
    # Try to find "KB" worksheet, fallback to first
    try:
        ws = sh.worksheet("KB")
    except gspread.WorksheetNotFound:
        ws = sh.sheet1
        logger.warning(f"Worksheet 'KB' not found, using first sheet: {ws.title}")

    rows = ws.get_all_records()
    logger.info(f"Fetched {len(rows)} rows from Google Sheets")
    return rows


def row_to_kb_entry(row: dict, row_idx: int) -> Optional[KBEntry]:
    """Convert sheet row to KBEntry, skipping inactive."""
    if row.get("status", "active").lower() != "active":
        return None
    entry = KBEntry.from_sheets_row(row, row_idx)
    if not entry.title or not entry.problem or not entry.solution:
        logger.warning(f"Skipping row {row_idx}: missing required fields")
        return None
    return entry


async def sync_to_pgvector(entries: List[KBEntry]) -> int:
    """Upsert entries to PostgreSQL + pgvector."""
    async with async_session_maker() as session:
        count = 0
        for entry in entries:
            embedding = embed_text(entry.full_text)
            db_entry = DBKBEntry(
                id=entry.id,
                title=entry.title,
                problem=entry.problem,
                solution=entry.solution,
                category=entry.category,
                tags=entry.tags,
                assigned_team=entry.assigned_team,
                assigned_user=entry.assigned_user,
                status=entry.status,
                source_url=entry.source_url,
                source_row_id=entry.source_row_id,
                embedding=embedding,
            )
            await session.merge(db_entry)
            count += 1
        await session.commit()
        logger.info(f"Upserted {count} entries to pgvector")
        return count


async def sync_to_qdrant(entries: List[KBEntry]) -> int:
    """Upsert entries to Qdrant."""
    client = get_vector_client()
    if client.backend != VectorBackend.QDRANT:
        raise RuntimeError("Qdrant client not initialized")

    points = []
    for entry in entries:
        embedding = embed_text(entry.full_text)
        points.append({
            "id": entry.id,
            "vector": embedding,
            "payload": entry.to_dict(),
        })

    if points:
        client.client.upsert(collection_name="kb_entries", points=points)
        logger.info(f"Upserted {len(points)} entries to Qdrant")
    return len(points)


async def sync_kb() -> int:
    """Main sync function: Sheets → Vector DB."""
    logger.info("Starting KB sync from Google Sheets...")

    rows = await fetch_sheets_rows()
    entries = []
    for idx, row in enumerate(rows, 1):
        entry = row_to_kb_entry(row, idx)
        if entry:
            entries.append(entry)

    if not entries:
        logger.warning("No active KB entries found")
        return 0

    logger.info(f"Processing {len(entries)} active KB entries")

    if settings.vector_backend == "pgvector":
        return await sync_to_pgvector(entries)
    elif settings.vector_backend == "qdrant":
        return await sync_to_qdrant(entries)
    else:
        raise ValueError(f"Unknown vector backend: {settings.vector_backend}")


async def main():
    """CLI entry point."""
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        count = await sync_kb()
        logger.info(f"KB sync completed: {count} entries processed")
    except Exception as e:
        logger.exception("KB sync failed")
        sys.exit(1)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())