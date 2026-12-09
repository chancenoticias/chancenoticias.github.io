"""Base da checagem: quem sustenta a matéria (fonte oficial, veículos independentes ou fonte única).

Calculado no código, a partir das fontes listadas — não depende do que a IA diz.
Veículos do mesmo grupo (ex.: g1, O Globo e Valor) contam como UM veículo.
"""
import re
from urllib.parse import urlparse

from .util import strip_accents

# nomes de veículo (normalizados) -> grupo editorial
GRUPOS = [
    ("globo", ["g1", "o globo", "globo", "valor", "cbn", "extra", "epoca", "globonews"]),
    ("folha-uol", ["folha", "uol"]),
    ("estadao", ["estadao", "broadcast", "e-investidor"]),
    ("bbc", ["bbc"]),
    ("guardian", ["guardian"]),
    ("cnbc", ["cnbc"]),
    ("dowjones", ["marketwatch", "wall street journal", "wsj", "barron"]),
    ("bloomberg", ["bloomberg"]),
    ("yahoo", ["yahoo"]),
    ("reuters", ["reuters"]),
    ("ap", ["ap news", "associated press", "apnews"]),
    ("xp-infomoney", ["infomoney", "xp investimentos"]),
    ("cnn", ["cnn"]),
    ("nyt", ["new york times", "nytimes"]),
]

AGENCIAS = {"reuters", "ap", "afp", "agencia brasil", "efe", "ansa", "lusa", "dpa", "anadolu", "bloomberg"}

OFICIAIS_NOMES = [
    "gov.br", "ibge", "banco central", "bcb", "federal reserve", "banco central europeu", "european central bank",
    "cvm", "receita federal", "tesouro nacional", "ministerio", "senado federal", "agencia senado",
    "camara dos deputados", "agencia camara", "supremo tribunal", "stf", "tse", "tribunal superior", "planalto",
    "diario oficial", "portal do estado", "governo do estado", "prefeitura", "us treasury", "white house",
    "casa branca", "sec.gov", "eurostat", "bureau of labor statistics", "fmi", "imf",
]
OFICIAIS_DOMINIOS = [
    ".gov.br", ".leg.br", ".jus.br", ".gov", "bcb.gov.br", "ibge.gov.br", "cvm.gov.br", "in.gov.br",
    "federalreserve.gov", "ecb.europa.eu", "europa.eu", "imf.org", "worldbank.org", "b3.com.br/pt_br/noticias",
]


def _norm(s):
    return re.sub(r"\s+", " ", strip_accents((s or "").lower())).strip()


def grupo(nome):
    n = _norm(nome)
    n = re.sub(r"\(.*?\)", "", n).strip()
    for g, chaves in GRUPOS:
        if any(c in n for c in chaves):
            return g
    # tira sufixos de editoria ("folha mercado", "g1 economia") e ".com"
    n = re.sub(r"\.(com|com\.br|org|net)$", "", n)
    return n.split(" - ")[0].strip()


def e_oficial(f):
    n = _norm(f.get("nome"))
    if any(k in n for k in OFICIAIS_NOMES):
        return True
    url = f.get("url") or ""
    if "news.google.com" in url:
        return False
    host = urlparse(url).netloc.lower()
    caminho = host + urlparse(url).path.lower()
    return any(host.endswith(d) or d in caminho for d in OFICIAIS_DOMINIOS)


def base_checagem(art):
    """{'tipo': oficial|independentes|agencia|fonte_unica|dados, 'veiculos': n, 'grupos': [...], 'oficiais': [...]}"""
    fontes = [f for f in art.get("fontes", []) if "yahoo finan" not in _norm(f.get("nome"))]
    oficiais = sorted({f.get("nome") for f in fontes if e_oficial(f)})
    grupos = []
    for f in fontes:
        if e_oficial(f):
            continue
        g = grupo(f.get("nome"))
        if g and g not in grupos:
            grupos.append(g)
    nomes = []  # um nome de exibição por grupo
    vistos = set()
    for f in fontes:
        g = grupo(f.get("nome"))
        if not e_oficial(f) and g not in vistos:
            vistos.add(g)
            nomes.append(f.get("nome"))
    if art.get("veredito") == "dados":
        tipo = "dados"
    elif oficiais:
        tipo = "oficial"
    elif len(grupos) >= 2:
        tipo = "independentes"
    elif grupos and (grupos[0] in AGENCIAS or _norm(nomes[0]) in AGENCIAS):
        tipo = "agencia"
    else:
        tipo = "fonte_unica"
    return {"tipo": tipo, "veiculos": len(grupos), "nomes": nomes, "oficiais": oficiais}
