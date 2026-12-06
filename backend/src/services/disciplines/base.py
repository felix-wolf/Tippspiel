from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class OfficialResultsNotReady:
    message: str
    kind: str = "start_list"


@dataclass(frozen=True)
class StartList:
    status: Literal["available", "unavailable", "unsupported"]
    choices: list[dict] = field(default_factory=list)
    entries: list[dict] = field(default_factory=list)
    message: str | None = None

    @property
    def participant_ids(self):
        return [choice["id"] for choice in self.choices]

    def to_dict(self):
        return {
            "status": self.status,
            "participant_ids": self.participant_ids,
            "entries": self.entries,
            "message": self.message,
        }


class DisciplineEventImporter(Protocol):
    def fetch_importable_events(self, discipline, game_id: str, now=None):
        ...


class DisciplineResultProcessor(Protocol):
    def process_official_results(self, discipline, event):
        ...


class DisciplineParticipantService(Protocol):
    def get_start_list(self, event) -> StartList:
        ...


class DisciplineAthleteResolver(Protocol):
    def resolve_athletes(self, athletes):
        ...


@dataclass(frozen=True)
class DisciplineServices:
    event_importer: DisciplineEventImporter
    result_processor: DisciplineResultProcessor
    athlete_resolver: DisciplineAthleteResolver
    participant_service: DisciplineParticipantService


class UnsupportedEventImporter:
    def fetch_importable_events(self, discipline, game_id: str, now=None):
        return [], "Disziplin nicht auswertbar"


class UnsupportedResultProcessor:
    def process_official_results(self, discipline, event):
        return [], "Disziplin nicht auswertbar"


class UnsupportedParticipantService:
    def get_start_list(self, event):
        return StartList("unsupported", message="Für diese Disziplin ist keine offizielle Startliste verfügbar.")


class PassthroughAthleteResolver:
    def resolve_athletes(self, athletes):
        return athletes
