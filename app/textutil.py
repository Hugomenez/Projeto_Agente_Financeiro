import unicodedata


def norm(s: str) -> str:
    """minúsculas e sem acentos: 'Crédito' -> 'credito'."""
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def split_message(text: str, limit: int = 4000) -> list[str]:
    """Divide um texto longo em partes, sem cortar linhas (o Telegram recusa mais de 4096)."""
    parts, current = [], ""
    for line in text.split("\n"):
        while len(line) > limit:  # linha sozinha maior que o limite: corta no tamanho
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        if current and len(current) + 1 + len(line) > limit:
            parts.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current.strip():
        parts.append(current)
    return parts
