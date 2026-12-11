"""Coleta de feeds RSS/Atom e agrupamento de itens que tratam do mesmo fato."""
import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

import requests
import yaml

from .util import parse_iso, ROOT, clean_html, iso, log, now_utc, tokens

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ChanceNoticiasBot/1.0; agregador de noticias com credito as fontes)"}


def load_sources():
    with open(ROOT / "config" / "sources.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["sources"]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(el, name):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, *names):
    for n in names:
        c = _child(el, n)
        if c is not None:
            if n == "link" and c.get("href"):
                return c.get("href")
            if c.text and c.text.strip():
                return c.text.strip()
    return ""


def _parse_date(s: str):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def parse_feed(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    items = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        title = clean_html(_text(el, "title"))
        link = _text(el, "link", "guid")
        summary = clean_html(_text(el, "description", "summary", "content"))
        date = _parse_date(_text(el, "pubdate", "published", "updated", "date"))
        src = _child(el, "source")
        publisher = (src.text or "").strip() if src is not None and src.text else ""
        if title and link:
            items.append({"title": title, "link": link, "summary": summary[:600],
                          "date": date, "publisher": publisher})
    return items


SPAM_TITULO = re.compile(r"cassino|casino|apostas online|casa de apostas|esporte da sorte|betano|bet365|rabet\b|slots?\b|fortune tiger|"
                         r"fortune rabbit|lottery|loteria|bingo|crackstream|roleta|aviator|\b\d{6,}\b|\b[24]d\b", re.I)
SPAM_FONTE = re.compile(r"prefeitura|c[aâ]mara municipal|munic[ií]pio|\.pm\.|pm\.[a-z]{2}\.gov\.br|\.[a-z]{2}\.gov\.br$", re.I)


RESUMO = re.compile(r"manh[ãa] no mercado|tempo real|ao vivo|agenda (econ[ôo]mica|de empresas|do dia)|p[íi]lulas da economia|"
                    r"day trade hoje|o que pode mexer|destaques dest[ae]|o que esperar|resumo do dia|abertura de mercado|"
                    r"\bpodcast\b|live\b|newsletter", re.I)


def parece_lixo(titulo, fonte, link=""):
    """Páginas de cassino/apostas em sites públicos invadidos e manchetes sem sentido (vêm sobretudo da busca em .gov.br)."""
    t = (titulo or "").strip()
    if len(t) < 20 or len(re.findall(r"[A-Za-zÀ-ÿ]{4,}", t)) < 3:
        return True
    if SPAM_TITULO.search(t) or t.startswith("- ") or RESUMO.search(t):  # resumo/agenda junta vários fatos: não é um fato
        return True
    return bool(SPAM_FONTE.search(fonte or "")) or bool(re.search(r"https?://[^/]*\.(pm|cm)\.[a-z]{2}\.gov\.br", link or ""))


def collect(seen: dict, max_age_hours: int = 6):
    """Retorna itens novos e o status de cada feed."""
    cutoff = now_utc() - timedelta(hours=max_age_hours)
    new_items, status = [], {}
    for s in load_sources():
        try:
            r = requests.get(s["url"], headers=HEADERS, timeout=20)
            r.raise_for_status()
            items = parse_feed(r.content)
            status[s["name"]] = {"ok": True, "itens": len(items), "em": iso(now_utc())}
        except Exception as e:  # um feed com problema não derruba os outros
            status[s["name"]] = {"ok": False, "erro": str(e)[:200], "em": iso(now_utc())}
            log("feed falhou:", s["name"], str(e)[:120])
            continue
        for it in items:
            if it["date"] and it["date"] < cutoff:
                continue
            key = hashlib.sha1(it["link"].encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen[key] = iso(now_utc())
            publisher = it["publisher"] or s["name"]
            title = it["title"]
            if it["publisher"] and title.endswith(" - " + it["publisher"]):
                title = title[: -len(" - " + it["publisher"])]
            if parece_lixo(title, publisher, it["link"]):
                continue
            new_items.append({
                "id": key, "title": title, "link": it["link"], "summary": it["summary"],
                "date": iso(it["date"] or now_utc()), "publisher": publisher,
                "feed": s["name"], "tier": s["tier"], "lang": s["lang"], "region": s["region"],
            })
    log(f"{len(new_items)} itens novos de {sum(1 for v in status.values() if v['ok'])}/{len(status)} feeds")
    return new_items, status


def load_empresas():
    with open(ROOT / "config" / "empresas.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["empresas"]


EVENTOS_EMPRESA = '("fato relevante" OR resultado OR lucro OR balanço OR aquisição OR fusão OR "joint venture" OR dividendos OR "juros sobre capital" OR recompra OR CEO)'


def collect_empresas(seen: dict, max_age_hours: int = 30):
    """Busca no Google Notícias eventos corporativos das blue chips (em lotes, com OR)."""
    from urllib.parse import quote_plus
    cutoff = now_utc() - timedelta(hours=max_age_hours)
    empresas = load_empresas()
    novos = []
    for k in range(0, len(empresas), 5):
        nomes = " OR ".join(f'"{e["nome"]}"' for e in empresas[k:k + 5])
        q = quote_plus(f"({nomes}) {EVENTOS_EMPRESA}")
        url = f"https://news.google.com/rss/search?q={q}+when:1d&hl=pt-BR&gl=BR&ceid=BR:pt-419"
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            r.raise_for_status()
            items = parse_feed(r.content)
        except Exception as e:
            log("busca de empresas falhou:", str(e)[:120])
            continue
        for it in items[:25]:
            if it["date"] and it["date"] < cutoff:
                continue
            key = hashlib.sha1(it["link"].encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen[key] = iso(now_utc())
            title = it["title"]
            if it["publisher"] and title.endswith(" - " + it["publisher"]):
                title = title[: -len(" - " + it["publisher"])]
            novos.append({
                "id": key, "title": title, "link": it["link"], "summary": it["summary"] or title,
                "date": iso(it["date"] or now_utc()), "publisher": it["publisher"] or "Google Notícias",
                "feed": "Empresas (Google Notícias)", "tier": "B", "lang": "pt", "region": "brasil",
            })
    log(f"{len(novos)} itens novos da busca de empresas")
    return novos


def prune_seen(seen: dict, keep_days: int = 4):
    cutoff = iso(now_utc() - timedelta(days=keep_days))
    for k in [k for k, v in seen.items() if v < cutoff]:
        del seen[k]


def _similar(a: set, b: set) -> bool:
    if not a or not b:
        return False
    inter = len(a & b)
    return inter >= 3 and (inter / len(a | b) >= 0.30 or inter / min(len(a), len(b)) >= 0.6)


def cluster(items):
    """Agrupa itens sobre o mesmo fato (mesma língua). A IA depois funde grupos PT/EN."""
    toks = [tokens(i["title"] + " " + i["summary"][:160]) for i in items]
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if _similar(toks[i], toks[j]):
                parent[find(i)] = find(j)
    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    clusters = []
    for n, members in enumerate(groups.values()):
        tier_rank = {"A": 0, "B": 1, "C": 2}
        members.sort(key=lambda m: (tier_rank.get(m["tier"], 3), m["date"]))
        clusters.append({
            "cid": f"c{n}",
            "itens": members,
            "publishers": sorted({m["publisher"] for m in members}),
            "tem_tier_a": any(m["tier"] == "A" for m in members),
        })
    # mais fontes primeiro, com bônus para o que é recente (notícia de agora não pode ficar atrás de assunto velho)
    agora = now_utc()

    # "assunto quente": palavra forte que aparece em vários itens da fila, mesmo com títulos diferentes
    # (ex.: oito manchetes sobre a queda do petróleo que não se agruparam por texto)
    def fortes(t):
        return {w for w in tokens(t) if len(w) >= 5}
    df = {}
    for it in items:
        for w in fortes(it["title"]):
            df[w] = df.get(w, 0) + 1

    def peso(c):
        horas = min((agora - parse_iso(m["date"])).total_seconds() / 3600 for m in c["itens"])
        recente = 1.5 if horas <= 3 else (0.5 if horas <= 6 else 0)
        calor = max((df.get(w, 0) for m in c["itens"][:3] for w in fortes(m["title"]) if df.get(w, 0) <= 25), default=0)
        quente = min(3.0, max(0, calor - 2) / 2)
        return len(c["publishers"]) + (0.5 if c["tem_tier_a"] else 0) + recente + quente
    for c in clusters:
        c["peso"] = round(peso(c), 2)
    clusters.sort(key=lambda c: c["peso"], reverse=True)
    return clusters
