import pytest

from src.athlete_names import normalize_surname


@pytest.mark.parametrize("surname,expected", [
    (None, None),
    ("", ""),
    ("123", "123"),
    ("KIREYEV", "Kireyev"),
    ("FILLON MAILLET", "Fillon Maillet"),
    ("MÜLLER", "Müller"),
    ("O'CONNOR", "O'Connor"),
    ("D’ANGELO", "D’Angelo"),
    ("JEAN-SMITH", "Jean-Smith"),
    ("McDonald", "McDonald"),
    ("van der Voort", "van der Voort"),
    ("lowercase", "lowercase"),
])
def test_normalize_surname_changes_only_uppercase_names(surname, expected):
    assert normalize_surname(surname) == expected
    assert normalize_surname(normalize_surname(surname)) == expected
