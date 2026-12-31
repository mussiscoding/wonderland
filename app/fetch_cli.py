"""Daily fetch entrypoint invoked by the systemd timer.

Runs the same lifespan bootstrap as the FastAPI app (init_db + run_migration),
then scrapes events, matches lineups to artists, and resolves any new lineup
artist names against Spotify.
"""

import logging
import sys

from sqlmodel import Session

from app.cities import ALL_CITIES
from app.database import engine, init_db
from app.events import fetch_all_events
from app.matching import run_matching
from app.migration import run_migration
from app.spotify import resolve_lineup_artists

logger = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    init_db()
    run_migration()

    with Session(engine) as session:
        events_summary = fetch_all_events(session, user_id=None, cities=ALL_CITIES)
        logger.info("fetch_events: %s", events_summary)

        matching_summary = run_matching(session)
        logger.info("run_matching: %s", matching_summary)

        resolve_summary = resolve_lineup_artists(session)
        logger.info("resolve_lineup_artists: %s", resolve_summary)

    return 0


if __name__ == "__main__":
    sys.exit(main())
