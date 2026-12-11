"""Busca na internet para a checagem.

- Google Notícias (RSS, gratuito e sem chave): usado no nível 1, para todas as notícias.
- Tavily (1.000 buscas/mês grátis): usado nos níveis 2 e 3, só quando é preciso aprofundar.
  A cota mensal é repartida pelos dias que faltam no mês, para não acabar antes do fim do mês.
"""
import calendar
import os
from urllib.parse import quote_plus

import requests

from .collect import HEADERS, parse_feed
from .util import clean_html, iso, log, now_utc

TAVILY_URL = "https://api.tavily.com/search"


def google_news(consulta: str, lang: str = "pt", horas: int = 72, limite: int = 12):
    if lang == "pt":
        params = "hl=pt-BR&gl=BR&ceid=BR:pt-419"
    else:
        params = "hl=en-US&gl=US&ceid=US:en"
    dias = max(1, horas // 24)
    url = f"https://news.google.com/rss/search?q={quote_plus(consulta)}+when:{dias}d&{params}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        itens = parse_feed(r.content)[:limite]
    except Exception as e:
        log("Google Notícias falhou:", str(e)[:120])
        return []
    out = []
    for i in itens:
        titulo = i["title"]
        if i["publisher"] and titulo.endswith(" - " + i["publisher"]):
            titulo = titulo[: -len(" - " + i["publisher"])]
        out.append({"fonte": i["publisher"], "titulo": titulo, "url": i["link"],
                    "data": iso(i["date"]) if i["date"] else ""})
    return out


class Tavily:
    def __init__(self, state: dict):
        self.key = os.environ.get("TAVILY_API_KEY", "")
        self.mensal = int(os.environ.get("TAVILY_MONTHLY_CREDITS") or "1000")
        agora = now_utc()
        mes = agora.strftime("%Y-%m")
        uso = state.setdefault("uso_busca", {})
        if uso.get("mes") != mes:
            uso.clear()
            uso.update({"mes": mes, "total": 0, "dia": "", "hoje": 0})
        hoje = agora.strftime("%Y-%m-%d")
        if uso["dia"] != hoje:
            uso["dia"], uso["hoje"] = hoje, 0
        self.uso = uso
        dias_mes = calendar.monthrange(agora.year, agora.month)[1]
        dias_restantes = dias_mes - agora.day + 1
        self.teto_hoje = max(0, (self.mensal - 20 - (uso["total"] - uso["hoje"])) // dias_restantes)

    def disponivel(self) -> bool:
        return bool(self.key) and self.uso["hoje"] < self.teto_hoje

    def extrair(self, urls):
        """Texto completo de páginas específicas (as próprias fontes do grupo). 1 crédito a cada 5 endereços."""
        urls = [u for u in urls if u and "news.google.com" not in u][:5]
        if not urls or not self.disponivel():
            return []
        try:
            r = requests.post(TAVILY_URL.replace("/search", "/extract"), json={"urls": urls}, timeout=60,
                              headers={"Authorization": f"Bearer {self.key}"})
        except Exception as e:
            log("Tavily extract falhou:", str(e)[:120])
            return []
        self.uso["hoje"] += 1
        self.uso["total"] += 1
        if r.status_code != 200:
            log(f"Tavily extract HTTP {r.status_code}: {r.text[:200]}")
            return []
        return [{"url": x.get("url", ""), "fonte": x.get("url", "").split("/")[2] if x.get("url", "").count("/") >= 2 else "",
                 "texto": clean_html(x.get("raw_content") or "")[:4000]} for x in r.json().get("results", []) if x.get("raw_content")]

    def buscar(self, consulta: str, topico: str = "general", dominios=None, max_resultados: int = 6, texto_completo=False, dias=None):
        if not self.disponivel():
            return None
        body = {"query": consulta[:380], "search_depth": "basic", "topic": topico,
                "max_results": max_resultados, "include_answer": False}
        if texto_completo:
            body["include_raw_content"] = True
        if dias and topico == "news":
            body["days"] = dias
        if dominios:
            body["include_domains"] = dominios
        try:
            r = requests.post(TAVILY_URL, json=body, timeout=40,
                              headers={"Authorization": f"Bearer {self.key}"})
        except Exception as e:
            log("Tavily falhou:", str(e)[:120])
            return None
        self.uso["hoje"] += 1
        self.uso["total"] += 1
        if r.status_code != 200:
            log(f"Tavily HTTP {r.status_code}: {r.text[:200]}")
            return None
        return [{"fonte": res.get("url", "").split("/")[2] if res.get("url", "").count("/") >= 2 else "",
                 "titulo": res.get("title", ""), "url": res.get("url", ""),
                 "trecho": clean_html(res.get("content", ""))[:700], "data": res.get("published_date", ""),
                 "texto": clean_html(res.get("raw_content") or "")[:3500] if texto_completo else ""}
                for res in r.json().get("results", [])]
