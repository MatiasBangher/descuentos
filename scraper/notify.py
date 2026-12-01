"""Notification seam for newly discovered promotions.

Telegram (or other alerting channels) plugs in here later without changing the
scraper orchestration in ``scraper.main``.
"""

from __future__ import annotations

import logging

from scraper.models import Promo

logger = logging.getLogger(__name__)


def notify(new_promos: list[Promo]) -> None:
    """No-op notifier hook invoked with newly discovered promotions.

    Future integration point for sending Telegram alerts filtered by the
    owner's favorite merchants and payment methods.
    """
    if new_promos:
        logger.info("Notifier seam received %d newly discovered promo(s) (no-op).", len(new_promos))
