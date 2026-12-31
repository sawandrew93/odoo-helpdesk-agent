# app/agent/poller.py
# Polling mechanism to fetch new tickets from Odoo (alternative to webhooks)
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

from app.config import settings
from app.database import ProcessedTicket, get_sync_session
from app.odoo_client import OdooClient

logger = logging.getLogger(__name__)


class TicketPoller:
    """Poll Odoo for new/updated helpdesk tickets and process them."""

    def __init__(self, interval_seconds: int = None, batch_size: int = None):
        self.interval_seconds = interval_seconds or settings.polling_interval_seconds
        self.batch_size = batch_size or settings.polling_batch_size
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_poll_time: Optional[datetime] = None
        self._processed_count = 0
        self._error_count = 0

    def start(self):
        """Start the polling loop in a background thread."""
        if self._running:
            logger.warning("Poller already running")
            return

        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        logger.info(f"Ticket poller started (interval: {self.interval_seconds}s, batch: {self.batch_size})")

    def stop(self):
        """Stop the polling loop."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        logger.info("Ticket poller stopped")

    def _poll_loop(self):
        """Main polling loop."""
        odoo = OdooClient.from_env()
        try:
            while self._running:
                try:
                    self._poll_once(odoo)
                except Exception as e:
                    self._error_count += 1
                    logger.exception(f"Poll cycle failed (errors: {self._error_count})")
                    if self._error_count >= 10:
                        logger.error("Too many consecutive errors, stopping poller")
                        break
                finally:
                    # Sleep until next poll
                    for _ in range(self.interval_seconds):
                        if not self._running:
                            break
                        time.sleep(1)
        finally:
            odoo.close()

    def _poll_once(self, odoo: OdooClient):
        """Single polling cycle."""
        # Determine since when to fetch tickets
        since = self._last_poll_time or (datetime.utcnow() - timedelta(hours=1))
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")

        logger.debug(f"Polling for tickets since {since_str}")

        # Fetch new/updated tickets
        tickets = odoo.get_new_tickets(since_str, limit=self.batch_size)

        if not tickets:
            logger.debug("No new tickets found")
            self._last_poll_time = datetime.utcnow()
            self._error_count = 0  # Reset error count on successful poll
            return

        logger.info(f"Found {len(tickets)} new/updated tickets")

        # Process each ticket
        for t_data in tickets:
            if not self._running:
                break

            ticket_id = t_data["id"]

            # Skip if already processed (idempotency)
            with get_sync_session() as session:
                from sqlalchemy import select
                existing = session.execute(
                    select(ProcessedTicket).where(ProcessedTicket.ticket_id == ticket_id)
                )
                if existing.scalar_one_or_none():
                    logger.debug(f"Ticket {ticket_id} already processed, skipping")
                    continue

            # Import here to avoid circular imports
            from app.agent.handler import process_ticket

            try:
                result = process_ticket(ticket_id)
                if result.success:
                    self._processed_count += 1
                    logger.info(f"Processed ticket {ticket_id}: matches={result.kb_matches}, assigned={result.assigned}")
                else:
                    logger.warning(f"Failed to process ticket {ticket_id}: {result.error}")
            except Exception as e:
                logger.exception(f"Error processing ticket {ticket_id}")

        self._last_poll_time = datetime.utcnow()
        self._error_count = 0  # Reset on success

    def get_stats(self) -> dict:
        """Get poller statistics."""
        return {
            "running": self._running,
            "last_poll_time": self._last_poll_time.isoformat() if self._last_poll_time else None,
            "processed_count": self._processed_count,
            "error_count": self._error_count,
            "interval_seconds": self.interval_seconds,
            "batch_size": self.batch_size,
        }


# Global poller instance
_poller: Optional[TicketPoller] = None


def get_poller() -> TicketPoller:
    """Get or create the global poller instance."""
    global _poller
    if _poller is None:
        _poller = TicketPoller()
    return _poller


def start_poller():
    """Start the global poller."""
    get_poller().start()


def stop_poller():
    """Stop the global poller."""
    global _poller
    if _poller:
        _poller.stop()
        _poller = None