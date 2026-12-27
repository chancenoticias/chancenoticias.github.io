"""Página "Impacto no mercado (B3)": leitura setorial de notícias grandes, sem recomendação de investimento.

Regras (Resolução CVM 20): a avaliação é do SETOR, em linguagem condicional; os tickers só identificam as principais
empresas do setor (não são escolhidos pelo efeito esperado); nada de preço-alvo, compra/venda ou "ação X vai subir".
"""
import json
import re
from datetime import timedelta, timezone

from . import b3
from .market import cotacao
from .search import google_news
from .util import iso, log, now_utc, parse_iso

BRT = timezone(timedelta(hours=-3))
CANAIS = {"fiscal", "juros", "regulacao", "cambio", "inflacao", "commodities"}
TENDENCIAS = {"favoravel", "desfavoravel", "neutro"}
MAX_POR_DIA = 2
SOCIAIS = ("instagram", "youtube", "facebook", "tiktok", "twitter", "x.com", "linkedin", "kwai", "threads")
try:
    IBOV = set(open("config/ibovespa.txt", encoding="utf-8").read().split()) - {"#"}
    IBOV = {t for t in IBOV if re.fullmatch(r"[A-Z]{4}\d{1,2}", t)}
except OSError:
    IBOV = set()


def elegivel(a):
    if a.get("impacto") or a.get("formato") == "fechamento" or a.get("regiao") != "brasil":
        return False
    hoje = now_utc().astimezone(BRT).date()
    if parse_iso(a["publicado_em"]).astimezone(BRT).date() != hoje:
        return False
    rel = a.get("relevancia") or 0
    return rel >= 9 or (rel >= 8 and a.get("canal_impacto") in CANAIS)


def _permitidos():
    """Tickers aceitos: carteira do Ibovespa baixada da B3; na falta dela, a lista manual em config/ibovespa.txt."""
    d = b3.atualizar()
    return set(d.get("ibovespa") or []) or IBOV, d


def _tickers_validos(tickers, state, permitidos=None):
    permitidos = permitidos if permitidos is not None else IBOV
    cache = state.setdefault("tickers_ok", {})
    ok = []
    for t in tickers:
        t = (t or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{4}\d{1,2}", t) or (permitidos and t not in permitidos):
            continue
        if t not in cache:
            cache[t] = cotacao(f"{t}.SA") is not None
        if cache[t]:
            ok.append(t)
    return ok


def gerar(ai, tavily, art, state, sistema):
    titulo = art["pt"]["titulo"]
    material = []
    for r in (google_news(f"{titulo} setores ações bolsa impacto", horas=72, limite=8) or []):
        material.append({"fonte": r.get("publisher") or r.get("fonte"), "titulo": r.get("title") or r.get("titulo"),
                         "trecho": (r.get("summary") or r.get("trecho") or "")[:500], "url": r.get("link") or r.get("url")})
    if tavily and tavily.disponivel():
        for r in (tavily.buscar(f"impacto {titulo} setores bolsa B3 empresas análise", max_resultados=5) or []):
            material.append({"fonte": r["fonte"], "titulo": r["titulo"], "trecho": r["trecho"][:600], "url": r["url"]})
    material = [m for m in material if m.get("fonte") and not any(x in (m["fonte"] + " " + (m.get("url") or "")).lower() for x in SOCIAIS)]
    nomes = {m["fonte"].lower(): m["fonte"] for m in material}
    permitidos, carteiras = _permitidos()
    referencia = carteiras.get("indices_setoriais") or {}
    if carteiras.get("ibov_por_setor"):
        referencia = {"Ibovespa por setor de atuação (B3)": carteiras["ibov_por_setor"], "Índices setoriais da B3 (maior peso primeiro)": referencia}
    noticia = {k: art["pt"].get(k) for k in ("titulo", "linha_fina", "corpo", "por_que_importa")}
    prompt = f"""Monte a página "Impacto no mercado (B3)" para a notícia abaixo, em português e em inglês.

Notícia:
{json.dumps(noticia, ensure_ascii=False)}

Análises e notícias encontradas (use para atribuir avaliações; cite a fonte quando a avaliação vier delas):
{json.dumps(material[:12], ensure_ascii=False)}

Empresas por setor segundo as carteiras teóricas da B3 (escolha os tickers SOMENTE daqui):
{json.dumps(referencia, ensure_ascii=False) if referencia else "(indisponível — use só tickers do Ibovespa que você conheça com segurança)"}

REGRAS (Resolução CVM 20 — o Chance não é analista credenciado):
- A avaliação é sempre do SETOR, nunca de uma empresa: "tende a ser favorável para empresas do setor", "pode pressionar o setor".
- Linguagem condicional; nada de "vai subir/cair", preço-alvo, compra/venda/manter, "oportunidade".
- "empresas": 2 a 4 tickers das MAIORES empresas do setor que fazem parte do Ibovespa, só para o leitor identificar o
  setor — NÃO escolha empresas pelo efeito esperado; nunca empresas pequenas, ilíquidas ou em recuperação judicial.
  Se não souber os tickers com segurança, lista vazia.
- Só inclua um setor se o efeito atingir as EMPRESAS LISTADAS dele (não pessoas físicas, produtores ou consumidores em geral).
- Números só se estiverem na notícia ou no material. Nada inventado.
- "fonte": nome EXATO de um veículo do material quando a avaliação do setor vier dele; null quando for leitura do
  mecanismo econômico feita a partir da notícia.
- 3 a 6 setores, os mais afetados; inclua setores favorecidos e pressionados quando houver.

Devolva JSON:
{{"resumo_pt": "2 frases: o efeito geral esperado na bolsa (ex.: rotação setorial, não alta ou baixa generalizada)",
  "setores": [{{"setor_pt": "...", "setor_en": "...", "empresas": ["TICK3"], "tendencia": "favoravel|desfavoravel|neutro",
               "mecanismo_pt": "1 a 2 frases: por que, em linguagem condicional", "mecanismo_en": "...", "fonte": "nome ou null"}}],
  "observar_pt": ["1 a 3 pontos a acompanhar (próximos dados, balanços, votações)"],
  "resumo_en": "...", "observar_en": ["..."]}}"""
    r, _ = ai.ask(prompt, system=sistema, tarefa="redigir")
    if not isinstance(r, dict) or not r.get("setores"):
        return False
    setores = []
    for s in r["setores"][:6]:
        if s.get("tendencia") not in TENDENCIAS or not s.get("setor_pt") or not s.get("mecanismo_pt"):
            continue
        s["empresas"] = _tickers_validos(s.get("empresas") or [], state, permitidos)[:4]
        s["fonte"] = nomes.get((s.get("fonte") or "").strip().lower())  # só vale fonte que está no material
        setores.append({k: s.get(k) for k in ("setor_pt", "setor_en", "empresas", "tendencia", "mecanismo_pt", "mecanismo_en", "fonte")})
    # qualidade mínima: 3 setores e ao menos uma avaliação atribuída a fonte real; senão, melhor não publicar
    if len(setores) < 3 or not any(s.get("fonte") for s in setores):
        log("  impacto descartado: material fraco (setores:", len(setores), ")")
        return False
    usados = {s["fonte"] for s in setores if s.get("fonte")}
    fontes = []
    for m in material:
        if m.get("url") and m["fonte"] in usados and m["fonte"] not in {f["nome"] for f in fontes}:
            fontes.append({"nome": m["fonte"], "titulo": m.get("titulo"), "url": m["url"]})
    art["impacto"] = {"gerado_em": iso(now_utc()), "setores": setores, "fontes": fontes[:8],
                      "pt": {"resumo": r.get("resumo_pt"), "observar": r.get("observar_pt") or []},
                      "en": {"resumo": r.get("resumo_en"), "observar": r.get("observar_en") or []}}
    return True


def rodar(ai, tavily, artigos, state, sistema):
    hoje = now_utc().astimezone(BRT).date().isoformat()
    cont = state.setdefault("impacto_dia", {})
    if cont.get("dia") != hoje:
        cont.clear()
        cont.update({"dia": hoje, "n": 0})
    for a in sorted(artigos, key=lambda a: -(a.get("relevancia") or 0)):
        if cont["n"] >= MAX_POR_DIA:
            break
        if not elegivel(a):
            continue
        cont["n"] += 1
        try:
            if gerar(ai, tavily, a, state, sistema):
                log("  impacto no mercado gerado:", a["pt"]["titulo"])
        except Exception as e:
            if e.__class__.__name__ == "AIUnavailable":
                raise
            log("  impacto falhou:", repr(e)[:160])
