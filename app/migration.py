"""Database migrations. Runs on startup, detects what's needed."""

import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, select, text

from app.database import engine
from app.models import User, UserArtist  # noqa: F401 - registers models
import app.models  # noqa: F401

logger = logging.getLogger(__name__)

def run_migration():
    """Detect old schema and migrate if needed."""
    with Session(engine) as session:
        # Check if Artist table still has the old auto_score column
        try:
            result = session.exec(
                text("SELECT auto_score FROM artist LIMIT 1")
            )
            result.all()
        except Exception:
            # Column doesn't exist — already migrated or fresh DB
            pass
        else:
            logger.info("Detected old single-user schema. Running migration...")
            _migrate_to_multi_user(session)

        # Multi-city: backfill venue_location and recompute dedupe keys
        _migrate_dedupe_keys_for_city(session)

        # Add name_normalised column to Artist
        _add_artist_name_normalised(session)

        # Switch to email-based auth (wipes user-scoped data — see plan
        # docs/plans/2026-08-09-feat-open-signups-byo-spotify-plan.md)
        _migrate_to_email_auth(session)

        # Ensure user-scoped tables cascade on user delete
        _add_user_fk_cascade(session)

        # Genres removed from scoring (docs/plans/2026-12-31-refactor-remove-genres-plan.md)
        _drop_genres(session)

    # Rename old eventbrite venues file
    _rename_eventbrite_venue_file()


def _migrate_to_multi_user(session: Session):
    """Copy Artist score data to UserArtist records, then drop old columns."""
    try:
        # Ensure new tables exist before migrating data into them
        SQLModel.metadata.create_all(engine)

        # Create placeholder user
        user = session.exec(
            select(User).where(User.spotify_id == "original-user")
        ).first()

        if not user:
            user = User(spotify_id="original-user", display_name="Original User")
            session.add(user)
            session.commit()
            session.refresh(user)

        # Read old artist data and create UserArtist records
        rows = session.exec(
            text(
                "SELECT id, auto_score, manual_score, excluded, source_signals "
                "FROM artist "
                "WHERE auto_score > 0 OR manual_score IS NOT NULL OR excluded = 1"
            )
        ).all()

        for row in rows:
            artist_id, auto_score, manual_score, excluded, source_signals_raw = row

            # Parse source_signals JSON
            source_signals = {}
            if source_signals_raw:
                try:
                    source_signals = json.loads(source_signals_raw) if isinstance(source_signals_raw, str) else source_signals_raw
                except (json.JSONDecodeError, TypeError):
                    pass

            # Check if UserArtist already exists
            existing = session.exec(
                select(UserArtist).where(
                    UserArtist.user_id == user.id,
                    UserArtist.artist_id == artist_id,
                )
            ).first()

            if not existing:
                ua = UserArtist(
                    user_id=user.id,
                    artist_id=artist_id,
                    auto_score=auto_score or 0.0,
                    manual_score=manual_score,
                    excluded=bool(excluded),
                    source_signals=source_signals,
                )
                session.add(ua)

        session.commit()

        # Drop old columns from Artist
        for col in ("auto_score", "manual_score", "excluded", "source_signals"):
            try:
                session.exec(text(f"ALTER TABLE artist DROP COLUMN {col}"))
            except Exception as e:
                logger.warning(f"Could not drop column {col}: {e}")

        session.commit()

        # Clean up old cache file
        cache_path = "data/.spotify_cache"
        if os.path.exists(cache_path):
            os.remove(cache_path)
            logger.info("Removed old .spotify_cache file")

        migrated_count = len(rows)
        logger.info(f"Migration complete: {migrated_count} artist scores moved to UserArtist")

    except Exception as e:
        logger.error(f"Migration failed: {e}. You may need to delete data/wonderland.db and re-import.")
        raise


def _migrate_dedupe_keys_for_city(session: Session):
    """Backfill venue_location and recompute dedupe keys to include city."""
    from app.events import _dedupe_key

    # Early exit: check if any keys still use old format (no city component)
    # Old format has exactly one underscore: "venuename_2026-01-01"
    # New format has two: "venuename_london_2026-01-01"
    sample = session.exec(
        text("SELECT dedupe_key FROM event WHERE dedupe_key NOT LIKE '%_%_%' LIMIT 1")
    ).first()
    if sample is None:
        # Also check for NULL venue_location
        null_location = session.exec(
            text("SELECT id FROM event WHERE venue_location IS NULL LIMIT 1")
        ).first()
        if null_location is None:
            return

    rows = session.exec(text("SELECT id, venue_name, venue_location, date, dedupe_key FROM event")).all()
    if not rows:
        return

    migrated = 0
    for row_id, venue_name, venue_location, date_val, old_key in rows:
        location = venue_location or "London"

        # Parse date from SQLite string if needed
        if isinstance(date_val, str):
            dt = datetime.strptime(date_val[:19], "%Y-%m-%dT%H:%M:%S" if "T" in date_val else "%Y-%m-%d")
        else:
            dt = date_val

        new_key = _dedupe_key(venue_name, dt, location)

        if old_key != new_key or venue_location is None:
            session.exec(
                text("UPDATE event SET dedupe_key = :new_key, venue_location = :location WHERE id = :id"),
                params={"new_key": new_key, "location": location, "id": row_id},
            )
            migrated += 1

    if migrated > 0:
        session.commit()
        logger.info(f"  Migrated {migrated} event dedupe keys to include city")


def _add_artist_name_normalised(session: Session):
    """Add name_normalised column to Artist and populate it."""
    try:
        session.exec(text("SELECT name_normalised FROM artist LIMIT 1")).all()
        return  # Already exists
    except Exception:
        pass

    from app.matching import normalise_name

    logger.info("Adding name_normalised column to Artist table...")
    session.exec(text("ALTER TABLE artist ADD COLUMN name_normalised VARCHAR DEFAULT ''"))
    session.commit()

    rows = session.exec(text("SELECT id, name FROM artist")).all()
    for row_id, name in rows:
        norm = normalise_name(name)
        session.exec(
            text("UPDATE artist SET name_normalised = :norm WHERE id = :id"),
            params={"norm": norm, "id": row_id},
        )
    session.commit()
    logger.info(f"  Populated name_normalised for {len(rows)} artists")


def _rename_eventbrite_venue_file():
    """Rename old eventbrite_venues.json to city-specific name."""
    old_path = Path("data/eventbrite_venues.json")
    new_path = Path("data/eventbrite_venues_london.json")
    if old_path.exists() and not new_path.exists():
        shutil.move(str(old_path), str(new_path))
        logger.info("  Renamed eventbrite_venues.json → eventbrite_venues_london.json")


def _migrate_to_email_auth(session: Session):
    """Wipe user-scoped data and rebuild User table for email-based auth.

    Detects new schema via `email` column. Preserves Artist/Event/Match/etc.
    """
    try:
        session.exec(text("SELECT email FROM user LIMIT 1")).all()
        return
    except OperationalError:
        pass

    logger.info("Migrating to email-based auth (wipes user data)...")

    session.exec(text("DELETE FROM userevent"))
    session.exec(text("DELETE FROM userartist"))
    session.exec(text("DROP TABLE IF EXISTS accessrequest"))
    session.exec(text("DROP TABLE user"))
    session.commit()

    SQLModel.metadata.create_all(engine)
    logger.info("  Email-based auth migration complete")


def _add_user_fk_cascade(session: Session):
    """Rebuild user-scoped child tables with ON DELETE CASCADE on user_id.

    SQLite can't ALTER an existing FK, so we drop the tables and let
    SQLModel.metadata.create_all recreate them from the current model.
    Runs after _migrate_to_email_auth so we know user-scoped rows are
    already gone — no data loss.
    """
    row = session.exec(
        text("SELECT sql FROM sqlite_master WHERE name='userartist'")
    ).first()
    existing_sql = (row[0] if row else "") or ""
    if "ON DELETE CASCADE" in existing_sql:
        return

    logger.info("Rebuilding user-scoped tables with ON DELETE CASCADE...")
    session.exec(text("DROP TABLE IF EXISTS userevent"))
    session.exec(text("DROP TABLE IF EXISTS userartist"))
    session.commit()
    SQLModel.metadata.create_all(engine)
    logger.info("  User-scoped tables recreated with cascade")


def _drop_genres(session: Session):
    """Drop the genre tables and User.genre_profile, then rescore everyone on
    listening signals alone. Detects the old schema via the artistgenre table."""
    from app.scoring import rescore_all_users

    exists = session.exec(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='artistgenre'")
    ).first()
    if not exists:
        return

    logger.info("Removing genres: dropping genre tables and rescoring...")
    for table in ("usergenreclassification", "genreclassification", "artistgenre"):
        session.exec(text(f"DROP TABLE IF EXISTS {table}"))
    try:
        session.exec(text("ALTER TABLE user DROP COLUMN genre_profile"))
    except OperationalError:
        pass
    session.commit()

    rescore_all_users(session)
    logger.info("  Genres removed")
