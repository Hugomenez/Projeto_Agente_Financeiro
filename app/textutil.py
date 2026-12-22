import unicodedata


def norm(s: str) -> str:
    """minúsculas e sem acentos: 'Crédito' -> 'credito'."""
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()
