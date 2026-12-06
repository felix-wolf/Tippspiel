"""Normalize imported athlete names without changing existing mixed-case spelling."""


def normalize_surname(surname: str | None) -> str | None:
    """Title-case all-uppercase surnames; preserve other spellings and missing values.

    Uppercase feeds do not retain special casing such as McDonald, so this is a
    best-effort conversion. Already mixed-case names remain authoritative.
    """
    return surname.title() if surname and surname.isupper() else surname
