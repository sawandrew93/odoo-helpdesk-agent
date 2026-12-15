# jobs/drift_check.py
# CLI entry point for drift check job
import asyncio
import logging
import sys

from app.agent.drift import main as drift_main

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

if __name__ == "__main__":
    try:
        asyncio.run(drift_main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        logging.exception("Drift check job failed")
        sys.exit(1)