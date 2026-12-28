"""Categorias, palavras-chave e inferência automática."""
import re

from .textutil import norm

CATEGORIES = {
    "mercado": ("🛒", "Mercado"),
    "alimentacao": ("🍽️", "Alimentação"),
    "transporte": ("🚗", "Transporte"),
    "moradia": ("🏠", "Moradia"),
    "saude": ("💊", "Saúde"),
    "lazer": ("🎬", "Lazer"),
    "assinaturas": ("📺", "Assinaturas"),
    "educacao": ("📚", "Educação"),
    "pet": ("🐶", "Pet"),
    "compras": ("🛍️", "Compras"),
    "outros": ("🏷️", "Outros"),
    "total": ("💰", "Total do mês"),
}

KEYWORDS = {
    "mercado": "mercado supermercado atacadao assai carrefour hortifruti feira acougue sacolao",
    "alimentacao": "ifood restaurante lanche pizza hamburguer cafe padaria almoco jantar sorvete "
    "bar cerveja acai pao marmita churrasco mcdonald mcdonalds burger bk lanchonete",
    "transporte": "uber 99 gasolina combustivel posto estacionamento pedagio onibus metro "
    "passagem ipva oficina abastecimento etanol diesel combustiveis pneu pneus",
    "moradia": "aluguel condominio luz energia agua internet gas iptu cemig copasa",
    "saude": "farmacia remedio consulta medico dentista exame drogaria",
    "lazer": "cinema show viagem teatro parque jogo ingresso",
    "assinaturas": "netflix spotify youtube prime disney hbo icloud assinatura gamepass xbox "
    "gemini chatgpt claude globoplay deezer",
    "educacao": "curso faculdade escola livro mensalidade",
    "pet": "racao veterinario petshop pet",
    "compras": "roupa sapato tenis shopee amazon mercadolivre magalu presente",
}
KEYWORD_TO_CATEGORY = {w: cat for cat, ws in KEYWORDS.items() for w in ws.split()}

ALIASES = {
    "comida": "alimentacao",
    "restaurantes": "alimentacao",
    "casa": "moradia",
    "carro": "transporte",
    "saude": "saude",
    "assinatura": "assinaturas",
    "pets": "pet",
    "estudo": "educacao",
}


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", norm(name)).strip("_") or "outros"


def canon_category(name: str) -> str:
    """Nome digitado pelo usuário -> chave da categoria (ou categoria própria)."""
    n = _slug(name)
    if n in CATEGORIES:
        return n
    if n in ALIASES:
        return ALIASES[n]
    if n in KEYWORD_TO_CATEGORY:
        return KEYWORD_TO_CATEGORY[n]
    if n.endswith("s") and n[:-1] in CATEGORIES:
        return n[:-1]
    return n


def display_category(key: str) -> str:
    if key in CATEGORIES:
        emoji, label = CATEGORIES[key]
        return f"{emoji} {label}"
    return "🏷️ " + key.replace("_", " ").title()


def infer_category(description: str, learned: dict | None = None) -> str:
    tokens = re.findall(r"[a-z0-9]+", norm(description))
    learned = learned or {}
    for t in tokens:
        if t in learned:
            return learned[t]
    for t in tokens:
        if t in KEYWORD_TO_CATEGORY:
            return KEYWORD_TO_CATEGORY[t]
        if t.endswith("s") and t[:-1] in KEYWORD_TO_CATEGORY:
            return KEYWORD_TO_CATEGORY[t[:-1]]
    return "outros"


def learn_key(description: str) -> str | None:
    """Palavra que o agente aprende quando você força uma categoria com #."""
    for t in re.findall(r"[a-z]+", norm(description)):
        if len(t) >= 3:
            return t
    return None
