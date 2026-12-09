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


STOP = set("a o e de da do das dos em no na nos nas para por com sem que se um uma uns umas ao aos à às diz afirma "
           "the of and to in on for with as at by from is are says after over".split())


def _palavras(t):
    return {w for w in strip_accents((t or "").lower()).replace("-", " ").split() if len(w) > 2 and w not in STOP}


GENERICAS = {"eua", "estados unidos", "china", "brasil", "russia", "ira", "irã", "ucrania", "israel", "uniao europeia",
             "ue", "europa", "governo", "governo federal", "donald trump", "trump", "lula", "luiz inacio lula da silva",
             "reino unido", "japao", "india", "alemanha", "franca", "otan", "onu"}


TAGS_GENERICAS = {"economia", "politica", "mercados", "geopolitica", "governo-federal", "governo", "brasil", "eua",
                  "china", "mundo", "financas", "empresas", "tecnologia", "inteligencia-artificial", "ia"}


def mesmo_assunto(a, b):
    """Desdobramento do mesmo acontecimento (não só tema parecido)."""
    if a.get("tema") != b.get("tema"):
        return False
    ea = {_norm(e) for e in a.get("entidades", [])} - GENERICAS
    eb = {_norm(e) for e in b.get("entidades", [])} - GENERICAS
    pa, pb = _palavras(a["pt"].get("titulo")), _palavras(b["pt"].get("titulo"))
    jac = len(pa & pb) / max(1, len(pa | pb))
    tags = len((set(a.get("tags", [])) & set(b.get("tags", []))) - TAGS_GENERICAS)
    return (jac >= 0.35 or (len(ea & eb) >= 2 and jac >= 0.15) or (len(ea & eb) >= 2 and tags >= 2)
            or (tags >= 2 and jac >= 0.15) or tags >= 3)


def desdobramentos(art, todos, horas=72, n=4):
    """Matérias ANTERIORES sobre o mesmo acontecimento, da mais recente para a mais antiga."""
    t0 = parse_iso(art["publicado_em"])
    out = []
    for o in todos:
        if o["id"] == art["id"] or "fechamento" in (o.get("formato"), art.get("formato")):
            continue
        dt = (t0 - parse_iso(o["publicado_em"])).total_seconds() / 3600
        if 0 < dt <= horas and mesmo_assunto(art, o):
            out.append(o)
    out.sort(key=lambda o: o["publicado_em"], reverse=True)
    return out[:n]


def duplicado(a, b):
    """Mesmo fato reescrito (critério estrito, usado para não repetir na capa nem publicar de novo)."""
    if "fechamento" in (a.get("formato"), b.get("formato")) or a.get("tema") != b.get("tema"):
        return False
    pa, pb = _palavras(a["pt"].get("titulo")), _palavras(b["pt"].get("titulo"))
    jac = len(pa & pb) / max(1, len(pa | pb))
    tags = len((set(a.get("tags", [])) & set(b.get("tags", []))) - TAGS_GENERICAS)
    return jac >= 0.4 or (jac >= 0.25 and tags >= 3)
