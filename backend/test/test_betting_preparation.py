from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import requests

from src.database import db_manager
from src.ibu_api import IbuResultRow, IbuResultsResponse
from src.models.athlete import Athlete
from src.models.bet import Bet
from src.models.event import Event
from src.models.event_type import EventType
from src.models.country import Country
from src.services.betting import prepare_betting
from src.services.disciplines import get_discipline_services


@pytest.fixture()
def betting_event(client, app, base_data):
    game_id = client.post("/api/game", json={
        "name": "Newcomer game", "password": "password", "discipline": "biathlon",
    }).get_json()["id"]
    with app.app_context():
        event_type = EventType("men", "Men", "biathlon", "athletes")
        event_type.save_to_db()
        event = Event(
            name="First race", game_id=game_id, event_type=event_type,
            dt=Event.current_time() + timedelta(hours=2), allow_partial_points=False,
            num_bets=1, source_provider="ibu", source_race_id="newcomer-race",
        )
        event.save_to_db()
        return event


def official_row(**overrides):
    return IbuResultRow(**{
        "rank": None, "first_name": "New", "last_name": "Participant",
        "athlete_id": "IBU-NEWCOMER", "nation_code": "GER", "country_name": "Germany",
        "time": None, "behind": None, **overrides,
    })


def mock_startlist(monkeypatch, rows):
    monkeypatch.setattr(
        "src.services.disciplines.biathlon.IbuApiClient.get_results",
        lambda self, race_id: IbuResultsResponse(kind="start_list", rows=rows),
    )


def test_prepare_imports_newcomer_and_first_bet_uses_persisted_id(
    client, app, base_data, betting_event, monkeypatch,
):
    mock_startlist(monkeypatch, [official_row()])
    response = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id})
    assert response.status_code == 200
    prepared = response.get_json()
    with app.app_context():
        athlete = Athlete.get_by_ibu_id("IBU-NEWCOMER")
        assert athlete is not None
        assert athlete.gender == "m"
        assert athlete.discipline == "biathlon"
        assert prepared["start_list"]["status"] == "available"
        assert prepared["start_list"]["participant_ids"] == [athlete.id]
        assert [choice["id"] for choice in prepared["choices"]] == [athlete.id]
        assert "New Participant" in prepared["choices"][0]["name"]

    saved = client.post("/api/event/save_bets", json={
        "event_id": betting_event.id,
        "predictions": [{"object_id": athlete.id, "object_name": "New Participant", "predicted_place": 1}],
    })
    assert saved.status_code == 200
    with app.app_context():
        bet = Bet.get_by_event_id_user_id(betting_event.id, base_data["user"].id)
        assert bet.predictions[0].object_id == athlete.id

    rejected = client.post("/api/event/save_bets", json={
        "event_id": betting_event.id,
        "predictions": [{"object_id": "athlete-1", "object_name": "Franz Fischer", "predicted_place": 1}],
    })
    assert rejected.status_code == 400


def test_preparation_persists_normalized_ibu_surname_before_generating_id(
    client, app, betting_event, monkeypatch,
):
    monkeypatch.setattr(
        "src.ibu_api.IbuApiClient._fetch_path_payload",
        lambda self, path, params: {"IsStartList": True, "IsResult": False, "Results": [{
            "GivenName": "New", "FamilyName": "PARTICIPANT", "IBUId": "IBU-CASING", "Nat": "GER",
        }]},
    )
    response = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id})
    assert response.status_code == 200
    with app.app_context():
        saved = Athlete.get_by_ibu_id("IBU-CASING")
        assert saved.last_name == "Participant"
        expected_id = Athlete(None, "New", "Participant", "GER", "m", "biathlon").id
        assert saved.id == expected_id
        assert response.get_json()["choices"] == [{"id": expected_id, "name": "GER  New Participant"}]


@pytest.mark.parametrize("gender,type_name", [("m", "men"), ("f", "women")])
def test_startlist_imports_gender_country_and_reuses_identity_for_results(
    client, app, betting_event, monkeypatch, gender, type_name,
):
    with app.app_context():
        event_type = EventType(type_name, type_name, "biathlon", "athletes")
        event_type.save_to_db()
        betting_event.update(
            name=betting_event.name, event_type_id=event_type.id, dt=betting_event.dt,
            num_bets=1, points_correct_bet=5, allow_partial_points=False,
        )
    row = official_row(nation_code="BRT", country_name="Belarus")
    mock_startlist(monkeypatch, [row])
    first = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    second = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    assert first == second
    with app.app_context():
        athlete = Athlete.get_by_ibu_id(row.athlete_id)
        assert athlete.gender == gender
        assert athlete.country_code == "BRT"
        assert Country.get_by_id("BRT").name == "Belarus"
        assert "🏴‍☠️" in first["choices"][0]["name"]
        persisted_event = Event.get_by_id(betting_event.id, process_unscored=False)
        monkeypatch.setattr(
            "src.services.disciplines.biathlon.IbuApiClient.get_results",
            lambda self, race_id: IbuResultsResponse(kind="results", rows=[row]),
        )
        results, error = get_discipline_services("biathlon").result_processor.process_official_results(None, persisted_event)
        assert error is None
        assert results[0].object_id == athlete.id
        assert len(db_manager.query("SELECT * FROM Athletes WHERE ibu_id = ?", [row.athlete_id])) == 1


def test_startlist_attaches_ibu_id_to_legacy_athlete_without_changing_local_id(
    client, app, betting_event, monkeypatch,
):
    with app.app_context():
        Athlete("legacy-id", "New", "Participant", "GER", "m", "biathlon").save_to_db()
    mock_startlist(monkeypatch, [official_row()])
    result = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    assert result["start_list"]["participant_ids"] == ["legacy-id"]
    with app.app_context():
        assert Athlete.get_by_ibu_id("IBU-NEWCOMER").id == "legacy-id"


def test_startlist_imports_valid_rows_without_ibu_ids_and_skips_malformed_rows(
    client, app, betting_event, monkeypatch,
):
    mock_startlist(monkeypatch, [
        official_row(athlete_id=None), official_row(athlete_id=None),
        official_row(first_name=None), official_row(nation_code=None),
        official_row(is_team=True),
    ])
    first = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    second = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    assert first == second
    assert first["start_list"]["status"] == "available"
    assert len(first["choices"]) == 1
    with app.app_context():
        assert Athlete.get_by_id(first["choices"][0]["id"]).first_name == "New"


@pytest.mark.parametrize("failure", ["empty", "malformed", "network"])
def test_unavailable_startlist_returns_filtered_catalogue(
    client, app, betting_event, monkeypatch, failure,
):
    with app.app_context():
        Athlete("woman", "Female", "Athlete", "GER", "f", "biathlon").save_to_db()
        db_manager.execute("INSERT INTO Disciplines (id, name) VALUES (?, ?)", ["other", "Other"])
        Athlete("other-sport", "Other", "Sport", "GER", "m", "other").save_to_db()
    if failure == "network":
        def fail(self, race_id):
            raise requests.Timeout("source unavailable")
        monkeypatch.setattr("src.services.disciplines.biathlon.IbuApiClient.get_results", fail)
    else:
        mock_startlist(monkeypatch, [] if failure == "empty" else [official_row(last_name=None)])
    result = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    assert result["start_list"]["status"] == "unavailable"
    assert result["start_list"]["message"]
    assert [choice["id"] for choice in result["choices"]] == ["athlete-1"]
    saved = client.post("/api/event/save_bets", json={
        "event_id": betting_event.id,
        "predictions": [{"object_id": "athlete-1", "object_name": "Franz Fischer", "predicted_place": 1}],
    })
    assert saved.status_code == 200


def test_custom_and_unsupported_events_use_catalogue_without_fetching_source(
    app, betting_event, monkeypatch,
):
    def unexpected_fetch(*args):
        raise AssertionError("unlinked or unsupported events must not call IBU")
    monkeypatch.setattr("src.services.disciplines.biathlon.IbuApiClient.get_results", unexpected_fetch)
    with app.app_context():
        betting_event.source_race_id = None
        result = prepare_betting(betting_event)
        assert result["start_list"]["status"] == "unsupported"
        assert [choice["id"] for choice in result["choices"]] == ["athlete-1"]
        betting_event.event_type.discipline_id = "unsupported"
        result = prepare_betting(betting_event)
        assert result["start_list"]["status"] == "unsupported"
        assert result["choices"] == []


def test_legacy_startlist_endpoint_uses_same_import_pipeline(client, app, betting_event, monkeypatch):
    mock_startlist(monkeypatch, [official_row()])
    response = client.get(f"/api/event/start_list?event_id={betting_event.id}")
    assert response.status_code == 200
    with app.app_context():
        athlete = Athlete.get_by_ibu_id("IBU-NEWCOMER")
        assert response.get_json() == {"start_list": [athlete.id], "entries": []}


def test_save_can_import_newcomer_even_without_preparation(client, app, betting_event, monkeypatch):
    row = official_row()
    mock_startlist(monkeypatch, [row])
    athlete_id = Athlete(None, row.first_name, row.last_name, row.nation_code, "m", "biathlon").id
    response = client.post("/api/event/save_bets", json={
        "event_id": betting_event.id,
        "predictions": [{"object_id": athlete_id, "object_name": "New Participant", "predicted_place": 1}],
    })
    assert response.status_code == 200
    with app.app_context():
        assert Athlete.get_by_ibu_id(row.athlete_id).id == athlete_id


def test_concurrent_preparations_return_one_canonical_athlete(app, betting_event, monkeypatch):
    barrier = Barrier(2)
    def fetch(self, race_id):
        barrier.wait(timeout=5)
        return IbuResultsResponse(kind="start_list", rows=[official_row()])
    monkeypatch.setattr("src.services.disciplines.biathlon.IbuApiClient.get_results", fetch)
    def prepare():
        with app.app_context():
            return prepare_betting(betting_event)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = list(executor.map(lambda _: prepare(), range(2)))
    assert first == second
    with app.app_context():
        assert len(db_manager.query("SELECT * FROM Athletes WHERE ibu_id = ?", ["IBU-NEWCOMER"])) == 1


def test_persistence_failure_rolls_back_athlete_batch_and_does_not_fall_back(
    client, app, betting_event, monkeypatch,
):
    mock_startlist(monkeypatch, [official_row(), official_row(first_name="Second", athlete_id="IBU-SECOND")])
    original_save = Athlete.save_to_db
    def fail_second(self, conn=None):
        if self.ibu_id == "IBU-SECOND":
            raise RuntimeError("write failed")
        return original_save(self, conn=conn)
    monkeypatch.setattr(Athlete, "save_to_db", fail_second)
    monkeypatch.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)
    response = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id})
    assert response.status_code == 500
    with app.app_context():
        assert Athlete.get_by_ibu_id("IBU-NEWCOMER") is None


def test_prepare_validates_request_and_authentication(client, app):
    assert client.post("/api/event/prepare_betting", json={}).status_code == 400
    assert client.post("/api/event/prepare_betting", json={"event_id": "missing"}).status_code == 404


def test_prepare_requires_authentication(app, base_data):
    assert app.test_client().post("/api/event/prepare_betting", json={"event_id": "missing"}).status_code == 401


def test_relay_preparation_imports_countries_and_displays_members_without_importing_them(
    client, app, betting_event, monkeypatch,
):
    with app.app_context():
        relay_type = EventType("relay", "Relay", "biathlon", "countries")
        relay_type.save_to_db()
        betting_event.update(
            name=betting_event.name, event_type_id=relay_type.id, dt=betting_event.dt,
            num_bets=1, points_correct_bet=5, allow_partial_points=False,
        )
    mock_startlist(monkeypatch, [
        official_row(first_name=None, last_name="FRANCE", athlete_id="TEAM-FRA", nation_code="FRA", country_name="France", is_team=True, leg=0),
        official_row(first_name="Second", athlete_id="FRA-2", nation_code="FRA", country_name="France", leg=2),
        official_row(first_name="First", athlete_id="FRA-1", nation_code="FRA", country_name="France", leg=1),
    ])
    result = client.post("/api/event/prepare_betting", json={"event_id": betting_event.id}).get_json()
    assert result["choices"] == [{"id": "FRA", "name": "🏴‍☠️  France"}]
    assert result["start_list"]["entries"] == [{
        "id": "FRA", "name": "France",
        "members": [{"leg": 1, "name": "First Participant"}, {"leg": 2, "name": "Second Participant"}],
    }]
    with app.app_context():
        assert Country.get_by_id("FRA") is not None
        assert Athlete.get_by_ibu_id("FRA-1") is None
        assert Athlete.get_by_ibu_id("FRA-2") is None
