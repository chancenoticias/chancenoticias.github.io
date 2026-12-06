"""Matérias afins: 3 ou 4 links no fim de cada matéria, por assunto e por cadeia de efeitos."""
from .util import parse_iso, strip_accents

# Ligações de causa e efeito entre assuntos (ex.: ataque na Ucrânia -> petróleo -> Petrobras).
CADEIAS = [
    {"ucrania", "russia", "guerra", "petroleo", "gas", "trigo", "commodities", "opep"},
    {"oriente-medio", "israel", "ira", "petroleo", "opep", "frete"},
    {"petroleo", "petrobras", "combustiveis", "inflacao", "opep"},
    {"juros", "copom", "selic", "inflacao", "dolar", "fed", "bce", "titulos"},
    {"fed", "juros", "dolar", "treasuries", "bolsas", "emergentes"},
    {"china", "minerio", "vale", "commodities", "exportacoes", "tarifas"},
    {"tarifas", "comercio", "eua", "china", "exportacoes", "dolar"},
    {"fiscal", "arcabouco", "orcamento", "divida", "juros", "dolar", "congresso"},
    {"eleicoes", "congresso", "fiscal", "dolar", "bolsas"},
    {"agro", "soja", "milho", "clima", "commodities", "exportacoes"},
]


def _norm(e: str) -> str:
    return strip_accents(e.lower()).strip()


def afins(art, todos, n=4):
    tags = set(art.get("tags", []))
    ents = {_norm(e) for e in art.get("entidades", [])}
    expand = set()
    for c in CADEIAS:
        if tags & c:
            expand |= c
    t0 = parse_iso(art["publicado_em"])
    scored = []
    for o in todos:
        if o["id"] == art["id"]:
            continue
        ot = set(o.get("tags", []))
        oe = {_norm(e) for e in o.get("entidades", [])}
        s = 3 * len(tags & ot) + 2 * len(ents & oe) + 1 * len((expand - tags) & ot)
        if o.get("tema") == art.get("tema"):
            s += 1
        if s < 3:
            continue
        dias = abs((t0 - parse_iso(o["publicado_em"])).total_seconds()) / 86400
        s = s / (1 + dias / 3)
        scored.append((s, o["id"]))
    scored.sort(reverse=True)
    return [i for _, i in scored[:n]]
