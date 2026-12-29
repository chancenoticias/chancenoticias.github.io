"""Formatos fixos do Chance: Abertura do dia (8h) e Giro por tema (notícias de menor relevância, 20h).
Regra de ouro: números vêm de dados (código); a IA só escreve em volta, e o código confere cada número."""
import json
import re
import time
from datetime import datetime, timedelta

import requests

from . import market
from .market import BRT, cotacao, fmt_num, fmt_pct
from .util import iso, log, now_utc

ABERTURA = [  # símbolo, nome PT, nome EN, casas, prefixo, grupo PT, grupo EN
    ("^N225", "Nikkei (Japão)", "Nikkei (Japan)", 0, "", "Ásia", "Asia"),
    ("^HSI", "Hang Seng (Hong Kong)", "Hang Seng (Hong Kong)", 0, "", "Ásia", "Asia"),
    ("000001.SS", "Xangai (China)", "Shanghai (China)", 0, "", "Ásia", "Asia"),
    ("^STOXX", "Stoxx 600", "Stoxx 600", 2, "", "Europa", "Europe"),
    ("^GDAXI", "DAX (Alemanha)", "DAX (Germany)", 0, "", "Europa", "Europe"),
    ("^FTSE", "FTSE 100 (Reino Unido)", "FTSE 100 (UK)", 0, "", "Europa", "Europe"),
    ("ES=F", "S&P 500 futuro", "S&P 500 futures", 0, "", "EUA (futuros)", "US (futures)"),
    ("NQ=F", "Nasdaq futuro", "Nasdaq futures", 0, "", "EUA (futuros)", "US (futures)"),
    ("BZ=F", "Petróleo Brent", "Brent crude", 2, "US$ ", "Commodities e juros", "Commodities and rates"),
    ("GC=F", "Ouro", "Gold", 0, "US$ ", "Commodities e juros", "Commodities and rates"),
    ("^TNX", "Juro do Tesouro dos EUA (10 anos, % a.a.)", "US 10-year Treasury yield (%)", 2, "", "Commodities e juros", "Commodities and rates"),
]


def situacao(simbolo):
    """'aberto' ou 'fechado' agora, pelo horário de pregão regular informado pela própria bolsa (Yahoo)."""
    res = market._chart(simbolo, "1d", "5m")
    try:
        p = res["meta"]["currentTradingPeriod"]["regular"]
        agora = time.time()
        return "aberto" if p["start"] <= agora < p["end"] else "fechado"
    except Exception:
        return None


def hora_da_abertura(state):
    agora = now_utc().astimezone(BRT)
    return agora.weekday() < 5 and 8 <= agora.hour < 11 and state.get("abertura_dia") != agora.date().isoformat()


def agenda_ibge(dia):
    """Divulgações do IBGE no dia (calendário oficial)."""
    try:
        r = requests.get("https://servicodados.ibge.gov.br/api/v3/calendario/", timeout=40)
        alvo = dia.strftime("%d/%m/%Y")
        out = []
        for i in r.json().get("items", []):
            if (i.get("data_divulgacao") or "").startswith(alvo):
                out.append(f"{i['data_divulgacao'][11:16]} — IBGE divulga {i['titulo']}")
        return sorted(set(out))
    except Exception as e:
        log("agenda IBGE falhou:", repr(e)[:100])
        return []


def _numeros_ok(texto, validos):
    """Todo percentual e todo número com vírgula citado precisa existir nos dados."""
    citados = set(re.findall(r"\d+(?:\.\d{3})*,\d+", texto))
    return sorted(c for c in citados if c not in validos)


def montar_abertura(ai, artigos, state):
    from .search import google_news
    from .newsroom import revisar
    agora_brt = now_utc().astimezone(BRT)
    hoje = agora_brt.date()
    tabela, validos = [], set()
    for sim, pt, en, casas, pref, gpt, gen in ABERTURA:
        c = cotacao(sim)
        time.sleep(0.2)
        if not c:
            continue
        # Ásia: só vale se o pregão for de hoje (fecha de madrugada no horário de Brasília)
        if gpt == "Ásia" and c["data"] != hoje.isoformat():
            continue
        sit = situacao(sim)
        if not sit:
            continue  # sem saber se está aberto ou fechado, o número não entra
        valor, pct = fmt_num(c["preco"], casas, pref), fmt_pct(c["variacao_pct"])
        st_pt = "fechado" if sit == "fechado" else "em negociação"
        st_en = "closed" if sit == "fechado" else "trading"
        pt, en = f"{pt} · {st_pt}", f"{en} · {st_en}"
        tabela.append({"simbolo": sim, "nome_pt": pt, "nome_en": en, "grupo_pt": gpt, "grupo_en": gen, "situacao": sit,
                       "valor": valor, "pct": pct, "sobe": c["variacao_pct"] >= 0})
    if len(tabela) < 6:
        log("abertura adiada: poucas cotações disponíveis", len(tabela))
        return None
    # fechamento de ontem (já conferido) para Ibovespa e dólar
    ontem = sorted((a for a in artigos if a.get("formato") == "fechamento"), key=lambda a: a["publicado_em"])
    ref = []
    if ontem:
        for r in ontem[-1].get("mercado", {}).get("tabela", []):
            if r["simbolo"] in ("^BVSP", "USDBRL"):
                ref.append({**r, "nome_pt": r["nome_pt"] + " · fechamento anterior", "nome_en": r["nome_en"] + " · previous close",
                            "grupo_pt": "Brasil", "grupo_en": "Brazil", "situacao": "fechado"})
    tabela = ref + tabela
    for r in tabela:
        for v in (r["valor"], r["pct"]):
            validos.update(re.findall(r"\d+(?:\.\d{3})*,\d+", v))

    agenda = agenda_ibge(hoje)
    if hoje.weekday() == 0:
        agenda.append("08:25 — Banco Central divulga o Boletim Focus (projeções do mercado)")
    manch_ag = google_news("agenda do dia mercado hoje indicadores", "pt", horas=18)[:8] + \
        google_news("economic calendar today", "en", horas=18)[:5]
    noite = [a for a in artigos if a["publicado_em"] >= iso(now_utc() - timedelta(hours=14))
             and (a.get("relevancia") or 0) >= 8 and a.get("formato") not in ("fechamento", "abertura", "giro")][:8]
    destaques = [{"titulo": a["pt"]["titulo"], "linha_fina": a["pt"].get("linha_fina"), "slug": a["slug"]} for a in noite]
    numeros = {f'{r["grupo_pt"]} | {r["nome_pt"]}': {"valor": r["valor"], "variacao": r["pct"], "situacao": r.get("situacao")} for r in tabela}
    data_pt = f"{market.DIAS_PT[hoje.weekday()]}-feira ({hoje.day})" if hoje.weekday() < 5 else ""
    prompt = f"""Escreva a ABERTURA DO DIA do Chance para hoje, {data_pt} {hoje.strftime('%d/%m/%Y')}, em português e inglês.
É um guia curto para quem vai começar o dia no mercado: o que aconteceu enquanto o Brasil dormia e o que está no radar hoje.

Números (use EXATAMENTE estes valores; não cite nenhum outro número de cotação; índice ausente = não cite):
{json.dumps(numeros, ensure_ascii=False)}

Agenda oficial de hoje (calendário do IBGE e do Banco Central; horário de Brasília):
{json.dumps(agenda, ensure_ascii=False)}
Manchetes sobre a agenda (só cite evento de HOJE que apareça claramente aqui):
{json.dumps([{"fonte": n["fonte"], "titulo": n["titulo"]} for n in manch_ag], ensure_ascii=False)}

Matérias do Chance desde ontem à noite (os fatos que podem mexer com o mercado hoje):
{json.dumps(destaques, ensure_ascii=False)}

Como escrever as cotações: índice com situacao "fechado" → "fechou em alta de X%" / "fechou em baixa de X%";
"aberto" → "opera em alta de X%" / "opera em baixa de X%"; variação de 0,00% → "fechou estável" / "opera estável".
Nunca "encerrou fechado" nem "está em negociação em". Português natural de jornal, sem repetir a mesma construção.
Cada parágrafo começa pelo rótulo seguido de dois-pontos ("Lá fora:", "Commodities e juros:", "No Brasil:", "O que mexe hoje:", "Agenda:").

Estrutura do corpo (parágrafos curtos):
1) "Lá fora": Ásia, Europa e futuros americanos, com os números acima. Para CADA índice citado, diga se ele já FECHOU
   ou se está EM NEGOCIAÇÃO, conforme o campo "situacao" (fechado = fechou; aberto = em negociação, número parcial).
   Nunca escreva "fechou" para índice em negociação;
2) petróleo, ouro e juros americanos, se houver variação relevante;
3) "No Brasil": Ibovespa e dólar do fechamento anterior, só como referência;
4) "O que mexe hoje": até 4 fatos das matérias do Chance acima, um por frase, sem acrescentar detalhe que não esteja no título ou na linha fina;
5) "Agenda": os eventos de hoje, com horário, só os que estão na agenda oficial ou claramente nas manchetes.
Não explique movimento de mercado com causa que não esteja nas matérias ou manchetes. Sem previsão, sem recomendação.

Devolva JSON:
{{"titulo_pt": "até 90 caracteres, começando por 'Abertura:' e com o fato principal do dia",
  "linha_fina_pt": "1 frase", "corpo_pt": ["4 a 5 parágrafos curtos"],
  "titulo_en": "começando por 'Morning brief:'", "linha_fina_en": "...", "corpo_en": ["..."]}}"""
    texto, _ = ai.ask(prompt, tarefa="redigir")
    todo = " ".join([texto.get("titulo_pt") or "", texto.get("linha_fina_pt") or ""] + (texto.get("corpo_pt") or []))
    fora = _numeros_ok(todo, validos | set(re.findall(r"\d+(?:\.\d{3})*,\d+", json.dumps(destaques + agenda, ensure_ascii=False))))
    if fora:
        log("abertura adiada: números fora dos dados", fora)
        return None
    material = [{"fonte": "Cotações (Yahoo Finanças) e fechamento anterior do Chance", "texto_completo": json.dumps(numeros, ensure_ascii=False)},
                {"fonte": "Agenda oficial", "texto_completo": json.dumps(agenda, ensure_ascii=False)},
                {"fonte": "Manchetes da agenda", "texto_completo": json.dumps([n["titulo"] for n in manch_ag], ensure_ascii=False)},
                {"fonte": "Matérias do Chance", "texto_completo": json.dumps(destaques, ensure_ascii=False)}]
    dec, probs, texto = revisar(ai, material, {"veredito": "dados"}, texto, {"relevancia": 7})
    if dec == "barrar":
        log("abertura barrada pelo revisor:", " | ".join(probs)[:300])
        return None
    agora = iso(now_utc())
    fontes = [{"nome": "Yahoo Finanças (cotações, dados não oficiais)", "titulo": "Cotações", "url": "https://finance.yahoo.com/", "tipo": "checagem"}]
    if agenda:
        fontes.append({"nome": "IBGE", "titulo": "Calendário de divulgações", "url": "https://www.ibge.gov.br/calendario-indicadores-novoportal.html", "tipo": "oficial"})
    for a in noite:
        fontes.append({"nome": "Chance", "titulo": a["pt"]["titulo"], "url": f"https://chancenoticias.com.br/materia/{a['slug']}.html", "tipo": "noticia"})
    d = hoje.isoformat()
    art = {
        "id": f"abertura-{d}", "slug": f"abertura-do-dia-{d}", "publicado_em": agora, "atualizado_em": agora,
        "tema": "mercados", "regiao": "brasil", "relevancia": 8, "tipo": "fato_simples", "formato": "abertura",
        "veredito": "dados", "nivel_checagem": 1,
        "pt": {k: texto.get(k + "_pt") for k in ("titulo", "linha_fina", "corpo")},
        "en": {k: texto.get(k + "_en") for k in ("titulo", "linha_fina", "corpo")},
        "chapeu": {"pt": "Abertura do dia", "en": "Morning brief"},
        "tags": ["abertura", "agenda", "ibovespa", "dolar", "bolsas"], "entidades": [], "foto": None, "fontes": fontes,
        "comentario": None,
        "mercado": {"tabela": tabela, "altas": [], "baixas": [], "hora": agora_brt.strftime("%H:%M"), "data": d,
                    "titulo_pt": "Cotações às", "titulo_en": "Prices at"},
    }
    for lg in ("pt", "en"):
        art[lg].update({"por_que_importa": None, "o_que_nao_se_confirmou": [], "sabemos": [], "em_aberto": [], "anote": [],
                        "entenda": [], "contexto": []})
    return art


# ---------- Giro por tema ----------
NOMES = {"economia": ("Economia", "Economy"), "mercados": ("Mercados", "Markets"), "politica": ("Política", "Politics"),
         "geopolitica": ("Geopolítica", "Geopolitics")}


def guardar_no_giro(state, g, d):
    """Notícia de menor relevância: não vira matéria, entra no giro do tema do dia."""
    dia = now_utc().astimezone(BRT).date().isoformat()
    giro = state.setdefault("giro", {})
    for k in list(giro):
        if k < (now_utc().astimezone(BRT).date() - timedelta(days=2)).isoformat():
            del giro[k]
    tema = d.get("tema") if d.get("tema") in NOMES else "economia"
    lista = giro.setdefault(dia, {}).setdefault(tema, [])
    if any(x["titulo"] == g["itens"][0]["title"] for x in lista) or len(lista) >= 25:
        return
    i = g["itens"][0]
    lista.append({"titulo": i["title"], "fonte": i["publisher"], "url": i["link"], "resumo": (i.get("summary") or "")[:300],
                  "rel": d.get("relevancia") or 0, "outras": [x["publisher"] for x in g["itens"][1:4]]})


def hora_do_giro(state):
    agora = now_utc().astimezone(BRT)
    return 20 <= agora.hour < 23 and state.get("giro_feito") != agora.date().isoformat()


def montar_giros(ai, state):
    dia = now_utc().astimezone(BRT).date()
    d = dia.isoformat()
    arts = []
    for tema, itens in (state.get("giro", {}).get(d) or {}).items():
        itens = sorted(itens, key=lambda x: -x["rel"])[:12]
        if len(itens) < 3:
            continue
        nome_pt, nome_en = NOMES[tema]
        prompt = f"""Monte o GIRO DE {nome_pt.upper()} do Chance de hoje ({dia.strftime('%d/%m/%Y')}): notícias de menor destaque,
resumidas para dar ao leitor uma visão geral. Para cada notícia, UMA frase em português e UMA em inglês, com palavras próprias,
usando SOMENTE o título e o resumo dela (nenhum dado, causa ou contexto que não esteja ali). Ordene das mais importantes para as menos.

Notícias (índice: dados):
{json.dumps({str(n): x for n, x in enumerate(itens)}, ensure_ascii=False)}

Devolva JSON:
{{"abertura_pt": "1 frase que apresenta o giro, sem números", "abertura_en": "...",
  "itens": [{{"i": índice, "pt": "frase", "en": "sentence"}}]}}"""
        try:
            r, _ = ai.ask(prompt, tarefa="redigir")
        except Exception as e:
            log("giro sem IA:", repr(e)[:120])
            return arts
        linhas_pt, linhas_en, fontes = [], [], []
        for it in r.get("itens") or []:
            try:
                x = itens[int(it["i"])]
            except Exception:
                continue
            base = x["titulo"] + " " + x["resumo"]
            nums = set(re.findall(r"\d+(?:[.,]\d+)?", it.get("pt", "")))
            if any(n not in base for n in nums):
                log("  giro: frase descartada (número fora da fonte):", it.get("pt", "")[:80])
                continue
            linhas_pt.append(f"{it['pt']} ({x['fonte']})")
            linhas_en.append(f"{it['en']} ({x['fonte']})")
            fontes.append({"nome": x["fonte"], "titulo": x["titulo"], "url": x["url"], "tipo": "noticia"})
        if len(linhas_pt) < 3:
            continue
        agora = iso(now_utc())
        art = {
            "id": f"giro-{tema}-{d}", "slug": f"giro-de-{tema}-{d}", "publicado_em": agora, "atualizado_em": agora,
            "tema": tema, "regiao": "brasil", "relevancia": 6, "tipo": "fato_simples", "formato": "giro",
            "veredito": "resumo", "nivel_checagem": 1,
            "pt": {"titulo": f"Giro de {nome_pt.lower()}: o que mais foi notícia hoje ({dia.strftime('%d/%m')})",
                   "linha_fina": r.get("abertura_pt") or "", "corpo": linhas_pt},
            "en": {"titulo": f"{nome_en} roundup: other stories of the day ({dia.strftime('%b %d')})",
                   "linha_fina": r.get("abertura_en") or "", "corpo": linhas_en},
            "chapeu": {"pt": "Giro do dia", "en": "Roundup"},
            "tags": [tema, "giro"], "entidades": [], "foto": None, "fontes": fontes, "comentario": None,
        }
        for lg in ("pt", "en"):
            art[lg].update({"por_que_importa": None, "o_que_nao_se_confirmou": [], "sabemos": [], "em_aberto": [], "anote": [],
                            "entenda": [], "contexto": []})
        arts.append(art)
    state["giro_feito"] = d
    return arts
