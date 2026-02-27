"""Global event-filter service.

Currently this is a thin delegation layer on top of each connector's
``should_process`` method.  It exists as a seam so that cross-cutting global
filters (e.g. maintenance-mode, feature flags, rate limits) can be added in
one place without touching every connector.
"""

from __future__ import annotations

import structlog

from ..connectors.base import BaseConnector, ParsedSourceEvent

logger = structlog.get_logger(__name__)


class EventFilterService:
    """Decide whether a parsed event should be forwarded downstream."""

    def should_process(self, connector: BaseConnector, event: ParsedSourceEvent) -> bool:
        """Return ``True`` when the event passes all filters.

        Currently delegates entirely to the connector-specific logic.  Global
        overrides can be inserted here in the future.
        """
        # ------------------------------------------------------------------
        # Global pre-filter hooks (add future logic here)
        # ------------------------------------------------------------------
        # e.g. if maintenance_mode_enabled():
        #          logger.info("global_filter_maintenance_mode")
        #          return False

        should = connector.should_process(event)

        if not should:
            logger.info(
                "event_filtered_out",
                source=connector.source,
                event_type=event.source_event_type,
                delivery_id=event.source_delivery_id,
            )

        return should
