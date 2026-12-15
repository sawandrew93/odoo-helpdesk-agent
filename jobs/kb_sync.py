# jobs/kb_sync.py
# CLI entry point for KB sync job
import asyncio
import logging
import sys

from app.kb.sheets_sync import main as sync_main

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

if __name__ == "__main__":
    try:
        asyncio.run(sync_main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        logging.exception("KB sync job failed")
        sys.exit(1)