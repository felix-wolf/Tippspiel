"""Import IBU events and resolve shared participant identities for starts and results."""

from __future__ import annotations

import logging

import requests
from flask import current_app, has_app_context

from src.athlete_duplicates import resolve_existing_athlete
from src.database import db_manager
from src.ibu_api import IbuApiClient, IbuApiError, race_is_importable
from src.models.athlete import Athlete
from src.models.country import Country
from src.models.event import Event
from src.models.result import Result
from src.services.disciplines.base import OfficialResultsNotReady, StartList


logger = logging.getLogger(__name__)


def _logger():
    """Return the Flask application logger when an app context is available."""
    if has_app_context():
        return current_app.logger
    return logger


def _reload_persisted_athlete(athlete: Athlete | None, conn):
    """Reload an athlete by local ID, falling back to IBU ID after an ignored insert."""
    if athlete is None:
        return None
    persisted_athlete = Athlete.get_by_id(athlete.id, conn=conn)
    if persisted_athlete is not None:
        return persisted_athlete
    if athlete.ibu_id:
        return Athlete.get_by_ibu_id(athlete.ibu_id, conn=conn)
    return None


class BiathlonAthleteResolver:
    """Match imported athletes to canonical database rows and persist newcomers."""

    def resolve_athletes(self, athletes: list[Athlete]):
        """Resolve a batch in input order within a serialized write transaction.

        Preserve existing local IDs when matching by IBU ID or name, and roll
        back all athlete writes in the batch if resolution or persistence fails.
        """
        # Lock before reading identities so concurrent imports cannot make different
        # name-matching decisions against the same catalogue.
        conn = db_manager.start_transaction(immediate=True)
        try:
            resolved = self._resolve_athletes(athletes, conn)
            db_manager.commit_transaction(conn)
            return resolved
        except Exception:
            db_manager.rollback_transaction(conn)
            raise
        finally:
            conn.close()

    def _resolve_athletes(self, athletes, conn):
        """Resolve identities using the caller's transaction and infer unknown genders.

        Prefer IBU matches, attach source IDs to name matches, and create rows
        for unmatched athletes. Gender inference assumes a single-gender batch.
        """
        known_athletes = Athlete.get_all(conn=conn)
        inferred_gender = None

        for athlete in athletes:
            if athlete.ibu_id:
                athlete_from_db = Athlete.get_by_ibu_id(athlete.ibu_id, conn=conn)
                if athlete_from_db is not None and athlete_from_db.gender != "?":
                    inferred_gender = athlete_from_db.gender
                    break
            athlete_from_db, _ = resolve_existing_athlete(athlete, existing_athletes=known_athletes)
            if athlete_from_db is not None and athlete_from_db.gender != "?":
                inferred_gender = athlete_from_db.gender
                break

        resolved_athletes = []
        for athlete in athletes:
            if inferred_gender is not None and athlete.gender == "?":
                athlete.gender = inferred_gender

            athlete_from_db = Athlete.get_by_ibu_id(athlete.ibu_id, conn=conn) if athlete.ibu_id else None
            if athlete_from_db is not None:
                resolved_athletes.append(_reload_persisted_athlete(athlete_from_db, conn) or athlete_from_db)
                continue

            athlete_from_db, _ = resolve_existing_athlete(athlete, existing_athletes=known_athletes)
            if athlete_from_db is not None:
                if athlete.ibu_id and athlete_from_db.ibu_id != athlete.ibu_id:
                    athlete_from_db.set_ibu_id(athlete.ibu_id, conn=conn)
                    athlete_from_db = Athlete.get_by_id(athlete_from_db.id, conn=conn) or athlete_from_db
                _logger().info(
                    "Resolved imported athlete '%s %s' (%s/%s) to existing athlete '%s %s' [%s].",
                    athlete.first_name,
                    athlete.last_name,
                    athlete.country_code,
                    athlete.discipline,
                    athlete_from_db.first_name,
                    athlete_from_db.last_name,
                    athlete_from_db.id,
                )
                resolved_athletes.append(_reload_persisted_athlete(athlete_from_db, conn) or athlete_from_db)
                continue

            athlete.save_to_db(conn=conn)
            saved_athlete = _reload_persisted_athlete(athlete, conn)
            if saved_athlete is None:
                raise RuntimeError(
                    f"Imported athlete '{athlete.first_name} {athlete.last_name}' [{athlete.id}] could not be reloaded after save."
                )
            _logger().info(
                "Created new athlete '%s %s' [%s] for %s/%s.",
                saved_athlete.first_name,
                saved_athlete.last_name,
                saved_athlete.id,
                saved_athlete.country_code,
                saved_athlete.discipline,
            )
            known_athletes.append(saved_athlete)
            resolved_athletes.append(saved_athlete)

        return resolved_athletes


class BiathlonEventImporter:
    """Convert importable official IBU races into unsaved game events."""

    RESULT_PAGE_PREFIX = "https://www.biathlonworld.com/results/"

    def fetch_importable_events(self, discipline, game_id: str, now=None):
        """Return events with supported types and an optional source error message.

        Skip races outside the import window or without a matching event type.
        The optional clock value makes race eligibility deterministic for callers.
        """
        try:
            races = IbuApiClient().get_importable_races(now=now)
        except (IbuApiError, requests.RequestException):
            return [], "Die Events konnten nicht von der offiziellen IBU-Quelle geladen werden."

        events = []
        for race in races:
            if not race_is_importable(race, now=now):
                continue
            event_type = self._resolve_event_type_from_race(discipline.event_types, race)
            if event_type is None:
                continue
            event_name = f"{race.location} - {race.title}".strip(" -")
            events.append(
                Event(
                    name=event_name,
                    game_id=game_id,
                    event_type=event_type,
                    dt=race.starts_at,
                    allow_partial_points=True,
                    location=race.location,
                    race_format=race.race_format or race.title,
                    source_provider="ibu",
                    source_event_id=race.event_id,
                    source_race_id=race.race_id,
                    season_id=race.season_id,
                    source_level=race.level,
                    source_event_classification_id=race.event_classification_id,
                )
            )
        return events, None

    def _resolve_event_type_from_race(self, event_types, race):
        """Match relay, women's, or men's race metadata to a configured event type."""
        title = " ".join((race.title or "").lower().split())
        gender = (race.gender or "").lower()
        if "relay" in title:
            return next((event_type for event_type in event_types if event_type.name == "relay"), None)
        if gender in {"w", "women", "female", "ladies"} or "women" in title:
            return next((event_type for event_type in event_types if event_type.name == "women"), None)
        if gender in {"m", "men", "male"} or "men" in title:
            return next((event_type for event_type in event_types if event_type.name == "men"), None)
        return None


class BiathlonParticipantService:
    """Synchronize official starters and share participant conversion with results."""

    def __init__(self, athlete_resolver: BiathlonAthleteResolver):
        """Use the supplied resolver for canonical athlete identity and persistence."""
        self._athlete_resolver = athlete_resolver

    def resolve_individual_rows(self, rows, event):
        """Use the same conversion and canonical identities for starts and results."""
        athletes = []
        valid_rows = []
        gender = "f" if event.event_type.name == "women" else "m"
        for row in rows:
            if row.is_team or not row.first_name or not row.last_name or not row.nation_code:
                continue
            self.ensure_country(row.nation_code, row.country_name)
            athletes.append(Athlete(
                athlete_id=None, ibu_id=row.athlete_id,
                first_name=row.first_name, last_name=row.last_name,
                country_code=row.nation_code, gender=gender,
                discipline=event.event_type.discipline_id,
            ))
            valid_rows.append(row)
        return valid_rows, self._athlete_resolver.resolve_athletes(athletes)

    def get_start_list(self, event):
        """Fetch participants, persist betting objects, and return startlist availability.

        Individual races import athletes; relay races import countries and retain
        member details for display only. Result rows can also supply participants.
        Unlinked sources are unsupported, while failed fetches or unusable rows
        are unavailable. Persistence errors propagate instead of enabling fallback.
        """
        if event.source_provider != "ibu" or not event.source_race_id:
            return StartList("unsupported", message="Für dieses Event ist keine offizielle Startliste verknüpft.")
        try:
            response = IbuApiClient().get_results(event.source_race_id)
        except (IbuApiError, requests.RequestException):
            return StartList("unavailable", message="Die Startliste konnte nicht von der offiziellen IBU-Quelle geladen werden.")

        rows = response.rows if hasattr(response, "rows") else response
        if not rows:
            return StartList("unavailable", message="Die offizielle IBU-Quelle enthält keine Startliste.")

        choices = {}
        entries = []
        if event.event_type.betting_on == "countries":
            for row in rows:
                if not row.nation_code:
                    continue
                country = self.ensure_country(row.nation_code, row.country_name)
                choices[country.code] = {"id": country.code, "name": f"{country.flag}  {country.name}"}
            choices = dict(sorted(choices.items()))
            entries = self._country_entries(rows)
        elif event.event_type.betting_on == "athletes":
            _, athletes = self.resolve_individual_rows(rows, event)
            for athlete in athletes:
                country = Country.get_by_id(athlete.country_code)
                choices[athlete.id] = {
                    "id": athlete.id,
                    "name": f"{country.flag}  {athlete.first_name} {athlete.last_name}",
                }
        else:
            return StartList("unsupported", message="Wettobjekt nicht bekannt")

        if not choices:
            return StartList("unavailable", message="Die offizielle IBU-Quelle enthält keine verwendbaren Starter.")
        return StartList("available", choices=list(choices.values()), entries=entries)

    def _country_entries(self, rows):
        """Build country display entries with relay members ordered by leg.

        Countries must already exist in the database; team rows are excluded
        from the member lists.
        """
        countries = {}
        members = {}
        for row in rows:
            if not row.nation_code:
                continue
            countries[row.nation_code] = Country.get_by_id(row.nation_code)
            if not row.is_team:
                members.setdefault(row.nation_code, []).append(row)
        return [
            {
                "id": code, "name": country.name,
                "members": [
                    {"leg": row.leg, "name": " ".join(filter(None, [row.first_name, row.last_name])) or row.display_name or code}
                    for row in sorted(members.get(code, []), key=lambda row: row.leg or 0)
                ],
            }
            for code, country in sorted(countries.items())
        ]

    @staticmethod
    def ensure_country(nation_code, country_name):
        """Return the persisted country, creating a placeholder for an unknown code.

        Reload after insertion to return the canonical row even if a concurrent
        request created it first. Raise if no persisted row can be retrieved.
        """
        country = Country.get_by_id(nation_code)
        if country is None:
            Country(nation_code, country_name or nation_code, "🏴‍☠️").save_to_db()
            country = Country.get_by_id(nation_code)
        if country is None:
            raise RuntimeError(f"Imported country '{nation_code}' could not be reloaded after save.")
        return country


class BiathlonResultProcessor:
    """Convert official IBU results into unsaved results with canonical object IDs."""

    NON_CLASSIFIED_PLACE = 9999

    def __init__(self, participant_service: BiathlonParticipantService):
        """Share country and athlete resolution with startlist synchronization."""
        self._participant_service = participant_service

    def process_official_results(self, discipline, event):
        """Return converted results and an optional source or readiness error.

        Reject startlist-only responses as unfinished results. Participant
        resolution may persist athletes and countries, but result rows are left
        for the caller to save. The discipline argument follows the adapter API.
        """
        try:
            response = IbuApiClient().get_results(event.source_race_id)
        except (IbuApiError, requests.RequestException):
            return [], "Die Ergebnisse konnten nicht von der offiziellen IBU-Quelle geladen werden."
        rows = response.rows if hasattr(response, "rows") else response
        if getattr(response, "kind", "results") == "start_list":
            return [], OfficialResultsNotReady(
                "Die offizielle IBU-Quelle liefert derzeit nur eine Startliste und noch keine Ergebnisse."
            )
        if not rows:
            return [], "Die offizielle IBU-Quelle enthält keine Ergebnisse."

        if event.event_type.betting_on == "countries":
            rows = self._dedupe_country_result_rows(rows)
            results = []
            for row in rows:
                if not row.nation_code:
                    continue
                country = self._participant_service.ensure_country(row.nation_code, row.country_name)
                results.append(
                    Result(
                        event_id=event.id,
                        place=self._resolve_official_result_place(row),
                        object_id=country.code,
                        object_name=country.name,
                        time=row.time,
                        behind=row.behind,
                        shooting=row.shooting,
                        shooting_time=row.shooting_time,
                        status=row.status,
                    )
                )
            return results, None

        if event.event_type.betting_on == "athletes":
            row_data, resolved_athletes = self._participant_service.resolve_individual_rows(rows, event)
            results = []
            for official_row, athlete in zip(row_data, resolved_athletes):
                results.append(
                    Result(
                        event_id=event.id,
                        place=self._resolve_official_result_place(official_row),
                        object_id=athlete.id,
                        object_name=f"{athlete.first_name} {athlete.last_name}",
                        time=official_row.time,
                        behind=official_row.behind,
                        shooting=official_row.shooting,
                        shooting_time=official_row.shooting_time,
                        status=official_row.status,
                    )
                )
            return results, None

        return [], "Wettobjekt nicht bekannt"

    def _resolve_official_result_place(self, row):
        """Use the official rank, or the non-classified sentinel when rank is absent."""
        if row.rank is not None:
            return row.rank
        if row.status is not None:
            return self.NON_CLASSIFIED_PLACE
        return self.NON_CLASSIFIED_PLACE

    def _dedupe_country_result_rows(self, rows):
        """Keep the best ranked row per nation and sort unranked nations last.

        Ignore rows without a nation code and retain the first row when ranks
        are tied or both absent.
        """
        deduped_rows = {}
        for row in rows:
            if not row.nation_code:
                continue

            existing_row = deduped_rows.get(row.nation_code)
            if existing_row is None:
                deduped_rows[row.nation_code] = row
                continue

            if existing_row.rank is None and row.rank is not None:
                deduped_rows[row.nation_code] = row
                continue

            if (
                row.rank is not None
                and existing_row.rank is not None
                and row.rank < existing_row.rank
            ):
                _logger().warning(
                    "Received multiple official country result rows for %s; keeping better rank %s over %s.",
                    row.nation_code,
                    row.rank,
                    existing_row.rank,
                )
                deduped_rows[row.nation_code] = row
                continue

            _logger().info(
                "Deduplicated repeated official country result row for %s at rank %s.",
                row.nation_code,
                row.rank,
            )

        return sorted(
            deduped_rows.values(),
            key=lambda row: (
                row.rank is None,
                row.rank if row.rank is not None else 9999,
                row.nation_code or "",
            ),
        )
