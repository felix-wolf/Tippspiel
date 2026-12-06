import sqlite3

import pytest

from normalize_athlete_surnames import main, normalize_database


@pytest.fixture()
def database(tmp_path):
    path = tmp_path / "athletes.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE Athletes (id TEXT PRIMARY KEY, ibu_id TEXT, first_name TEXT, last_name TEXT);
            CREATE TABLE Predictions (object_id TEXT);
            CREATE TABLE Results (object_id TEXT);
            INSERT INTO Athletes VALUES ('a', 'IBU-A', 'Test', 'KIREYEV');
            INSERT INTO Athletes VALUES ('b', 'IBU-B', 'Test', 'MÜLLER');
            INSERT INTO Athletes VALUES ('c', 'IBU-C', 'Test', 'McDonald');
            INSERT INTO Predictions VALUES ('a');
            INSERT INTO Results VALUES ('b');
        """)
    return path


def read_tables(path):
    with sqlite3.connect(path) as conn:
        return {table: conn.execute(f"SELECT * FROM {table}").fetchall() for table in ["Athletes", "Predictions", "Results"]}


def test_preview_is_read_only_and_cli_requires_execute(database, capsys):
    before = read_tables(database)
    main(["--db", str(database)])
    output = capsys.readouterr().out
    assert "KIREYEV -> Kireyev" in output
    assert "Dry run: 2 surnames would change" in output
    assert read_tables(database) == before


def test_execution_preserves_every_other_column_and_references_and_is_repeatable(database):
    before = read_tables(database)
    changes = normalize_database(database, execute=True)
    assert len(changes) == 2
    after = read_tables(database)
    expected_names = {"a": "Kireyev", "b": "Müller", "c": "McDonald"}
    assert after["Athletes"] == [(*row[:3], expected_names[row[0]]) for row in before["Athletes"]]
    assert after["Predictions"] == before["Predictions"]
    assert after["Results"] == before["Results"]
    assert normalize_database(database, execute=True) == []


def test_execution_rolls_back_whole_batch_on_failure(database):
    with sqlite3.connect(database) as conn:
        conn.executescript("""
            CREATE TRIGGER reject_second_update BEFORE UPDATE ON Athletes
            WHEN OLD.id = 'b'
            BEGIN SELECT RAISE(ABORT, 'simulated failure'); END;
        """)
    before = read_tables(database)
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        normalize_database(database, execute=True)
    assert read_tables(database) == before


def test_cleanup_refuses_to_create_a_missing_database(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        normalize_database(path, execute=True)
    assert not path.exists()
