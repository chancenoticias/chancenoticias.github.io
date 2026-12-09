"""Cotações (Yahoo Finanças, gratuito e não oficial) para a faixa do topo e o fechamento diário.

Regra de segurança: os números exibidos vêm sempre dos dados, nunca do texto da IA.
Se os dados principais não vierem completos e do dia, o fechamento não é publicado.
"""
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .util import iso, log, now_utc

BRT = timezone(timedelta(hours=-3))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]

# (símbolo Yahoo, nome PT, nome EN, casas decimais, prefixo)
PRINCIPAIS = [
    ("^BVSP", "Ibovespa", "Ibovespa", 0, ""),
    ("BRL=X", "Dólar", "USD/BRL", 4, "R$ "),
    ("^GSPC", "S&P 500", "S&P 500", 0, ""),
    ("^IXIC", "Nasdaq", "Nasdaq", 0, ""),
    ("^DJI", "Dow Jones", "Dow Jones", 0, ""),
    ("BZ=F", "Petróleo Brent", "Brent crude", 2, "US$ "),
    ("BTC-USD", "Bitcoin", "Bitcoin", 0, "US$ "),
]
OBRIGATORIOS = {"^BVSP", "BRL=X", "^GSPC"}

# Ações mais negociadas do Ibovespa (lista fixa; as que falharem são ignoradas).
ACOES = """PETR4 PETR3 VALE3 ITUB4 BBDC4 BBAS3 B3SA3 ABEV3 WEGE3 ITSA4 ELET3 SUZB3 RENT3 BPAC11 RDOR3 EQTL3
PRIO3 RADL3 GGBR4 VBBR3 CSAN3 HAPV3 LREN3 MGLU3 EMBJ3 BBSE3 CMIG4 SBSP3 TIMS3 VIVT3 KLBN11 UGPA3 RAIL3
CSNA3 USIM5 AZZA3 CMIN3 ASAI3 BRAV3 TOTS3 MULT3 SANB11 MBRF3 BEEF3 CEAB3 SMFT3 MRVE3""".split()


def cotacao(simbolo: str):
    """Retorna dict com preco, anterior, variacao_pct, data (BRT) e hora, ou None."""
    for host in HOSTS:
        try:
            r = requests.get(f"{host}/v8/finance/chart/{requests.utils.quote(simbolo)}",
                             params={"range": "5d", "interval": "1d"}, headers=UA, timeout=15)
            if r.status_code != 200:
                continue
            res = r.json()["chart"]["result"][0]
            meta = res["meta"]
            preco = meta.get("regularMarketPrice")
            t = meta.get("regularMarketTime")
            if preco is None or not t:
                return None
            dia = datetime.fromtimestamp(t, BRT).date()
            closes = res.get("indicators", {}).get("quote", [{}])[0].get("close") or []
            anterior = None
            for ts, c in reversed(list(zip(res.get("timestamp") or [], closes))):
                if c is not None and datetime.fromtimestamp(ts, BRT).date() < dia:
                    anterior = c
                    break
            if anterior is None:
                anterior = meta.get("chartPreviousClose")
            if not anterior:
                return None
            return {"preco": float(preco), "anterior": float(anterior),
                    "variacao_pct": (float(preco) / float(anterior) - 1) * 100,
                    "data": dia.isoformat(), "hora": datetime.fromtimestamp(t, BRT).strftime("%H:%M")}
        except Exception as e:
            log("cotação falhou:", simbolo, str(e)[:100])
    return None


def fmt_num(v, casas, prefixo=""):
    s = f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return prefixo + s


def fmt_pct(v):
    return ("+" if v >= 0 else "") + f"{v:.2f}".replace(".", ",") + "%"


def painel():
    """Cotações principais para a faixa do topo."""
    itens = []
    for sim, pt, en, casas, pref in PRINCIPAIS:
        c = cotacao(sim)
        if c:
            itens.append({"simbolo": sim, "pt": pt, "en": en, "valor": fmt_num(c["preco"], casas, pref),
                          "pct": fmt_pct(c["variacao_pct"]), "sobe": c["variacao_pct"] >= 0,
                          "data": c["data"], "hora": c["hora"], "_raw": c})
        time.sleep(0.2)
    return {"itens": itens, "em": iso(now_utc())}


def acoes_do_dia(hoje: str):
    out = []
    for t in ACOES:
        c = cotacao(t + ".SA")
        if c and c["data"] == hoje:
            out.append({"ticker": t, "preco": fmt_num(c["preco"], 2, "R$ "), "pct": fmt_pct(c["variacao_pct"]),
                        "v": c["variacao_pct"]})
        time.sleep(0.15)
    out.sort(key=lambda x: x["v"], reverse=True)
    return out


def hora_do_fechamento(state) -> bool:
    agora = now_utc().astimezone(BRT)
    if agora.weekday() >= 5 or not (18 <= agora.hour < 22) or (agora.hour == 18 and agora.minute < 15):
        return False
    return state.get("fechamento_dia") != agora.date().isoformat()


def montar_fechamento(ai, artigos, state):
    """Cria a matéria de fechamento, ou None se os dados não estiverem completos."""
    from .search import google_news

    hoje = now_utc().astimezone(BRT).date().isoformat()
    pn = painel()
    por_sim = {i["simbolo"]: i for i in pn["itens"]}
    faltando = [s for s in OBRIGATORIOS if s not in por_sim or por_sim[s]["data"] != hoje]
    if faltando:
        log("fechamento adiado, dados incompletos ou de outro dia:", faltando)
        return None, pn
    acoes = acoes_do_dia(hoje)
    altas, baixas = acoes[:5], list(reversed(acoes[-5:])) if len(acoes) >= 10 else []

    tabela = [{"nome_pt": i["pt"], "nome_en": i["en"], "valor": i["valor"], "pct": i["pct"], "sobe": i["sobe"]}
              for i in pn["itens"] if i["data"] == hoje or i["simbolo"] == "BTC-USD"]
    numeros = {i["nome_pt"]: {"valor": i["valor"], "variacao": i["pct"]} for i in tabela}
    noticias = google_news("Ibovespa fecha hoje", "pt", horas=24)[:8] + google_news("stocks close Wall Street today", "en", horas=24)[:6]
    do_dia = [a["pt"]["titulo"] for a in artigos if a["publicado_em"][:10] >= hoje and a["tema"] in ("mercados", "economia")][:15]

    prompt = f"""Escreva o FECHAMENTO DOS MERCADOS de hoje ({hoje}) para o Chance, em português e inglês.

Números oficiais do dia (use EXATAMENTE estes valores, sem arredondar nem inventar outros):
{numeros}

Maiores altas entre as ações mais negociadas: {[(a['ticker'], a['pct']) for a in altas]}
Maiores baixas: {[(a['ticker'], a['pct']) for a in baixas]}

Manchetes do dia sobre o pregão (para explicar o que moveu o mercado; use só o que estiver aqui):
{[{'fonte': n['fonte'], 'titulo': n['titulo']} for n in noticias]}
Matérias do Chance de hoje: {do_dia}

Regras: tom neutro; não faça recomendação de investimento; não cite número que não esteja acima;
se as manchetes não explicarem o movimento, diga apenas que não houve um fator único identificado.

Devolva JSON:
{{"titulo_pt": "até 90 caracteres, com Ibovespa e dólar", "linha_fina_pt": "1 frase",
  "corpo_pt": ["2 a 3 parágrafos curtos"], "por_que_importa_pt": "1 frase",
  "titulo_en": "...", "linha_fina_en": "...", "corpo_en": ["..."], "por_que_importa_en": "...",
  "fontes_usadas": ["títulos das manchetes usadas"]}}"""
    texto, _ = ai.ask(prompt)

    # trava: todo percentual citado no texto precisa existir nos dados
    validos = {x["pct"].lstrip("+-") for x in tabela} | {x["pct"].lstrip("+-") for x in altas + baixas}
    corpo = " ".join(texto.get("corpo_pt") or []) + " " + (texto.get("titulo_pt") or "") + " " + (texto.get("linha_fina_pt") or "")
    citados = {c.lstrip("+-−") for c in re.findall(r"[+\-−]?\d+,\d{1,2}%", corpo)}
    estranhos = sorted(citados - validos)
    if estranhos:
        log("fechamento: texto citou números fora dos dados, uso texto padrão", estranhos)
        ib, dl = por_sim["^BVSP"], por_sim["BRL=X"]
        sobe = ib["sobe"]
        pct = ib["pct"].lstrip("+-")
        texto["titulo_pt"] = f"Ibovespa {'sobe' if sobe else 'cai'} {pct} e dólar fecha a {dl['valor']}"
        texto["titulo_en"] = f"Ibovespa {'rises' if sobe else 'falls'} {pct}; dollar ends at {dl['valor']}"
        texto["linha_fina_pt"] = "Veja os números do pregão e as ações que mais subiram e caíram."
        texto["linha_fina_en"] = "Session figures and the biggest movers."
        texto["corpo_pt"] = ["Os números do pregão estão na tabela abaixo."]
        texto["corpo_en"] = ["The session figures are in the table below."]

    usados = set(texto.get("fontes_usadas") or [])
    fontes = [{"nome": "Yahoo Finanças (cotações, dados não oficiais)", "titulo": "Cotações de fechamento",
               "url": "https://finance.yahoo.com/quote/%5EBVSP/", "tipo": "checagem"}]
    vistos = set()
    for n in noticias:
        if n["titulo"] in usados and n["url"] not in vistos:
            vistos.add(n["url"])
            fontes.append({"nome": n["fonte"], "titulo": n["titulo"], "url": n["url"], "tipo": "noticia"})
    agora = iso(now_utc())
    art = {
        "id": f"fechamento-{hoje}", "slug": f"fechamento-dos-mercados-{hoje}",
        "publicado_em": agora, "atualizado_em": agora, "tema": "mercados", "regiao": "brasil",
        "relevancia": 8, "tipo": "fato_simples", "formato": "fechamento", "veredito": "dados", "nivel_checagem": 1,
        "pt": {k: texto.get(k + "_pt") for k in ("titulo", "linha_fina", "corpo", "por_que_importa")},
        "en": {k: texto.get(k + "_en") for k in ("titulo", "linha_fina", "corpo", "por_que_importa")},
        "chapeu": {"pt": "Fechamento", "en": "Market close"},
        "tags": ["ibovespa", "dolar", "bolsas", "wall-street"], "entidades": ["Ibovespa", "B3"],
        "foto": None, "fontes": fontes, "comentario": None,
        "mercado": {"tabela": tabela, "altas": altas, "baixas": baixas,
                    "hora": por_sim["^BVSP"]["hora"], "data": hoje},
    }
    for a in art["pt"], art["en"]:
        a["o_que_nao_se_confirmou"] = []
    return art, pn
