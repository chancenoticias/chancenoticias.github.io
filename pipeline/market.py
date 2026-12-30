"""Cotações (Yahoo Finanças, gratuito e não oficial) para a faixa do topo e o fechamento diário.

Regra de segurança: os números exibidos vêm sempre dos dados, nunca do texto da IA.
Se os dados principais não vierem completos e do dia, o fechamento não é publicado.
"""
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .ai import AIUnavailable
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
# ações acompanhadas no fechamento (maiores altas e baixas): as de maior peso no Ibovespa, lista do editor (29/12/2026)
ACOES = """ABEV3 AXIA3 B3SA3 BBAS3 BBDC3 BBDC4 BPAC11 EMBJ3 EQTL3 ITSA4 ITUB4 MBRF3 PETR3 PETR4 PRIO3 RADL3 RDOR3
RENT3 SUZB3 VALE3 WEGE3""".split()


_BRAPI_CACHE = "data/brapi_cache.json"


def brapi(ticker: str, hoje: str = None):
    """Cotação da B3 pela brapi (dados da própria bolsa, variação com proventos descontados). Plano grátis: ~1.000
    pedidos/mês, por isso guarda em cache o resultado final de cada dia (depois das 18h10, o pregão já fechou)."""
    import json, os
    token = os.environ.get("BRAPI_TOKEN")
    if not token:
        return None
    hoje = hoje or now_utc().astimezone(BRT).date().isoformat()
    try:
        cache = json.load(open(_BRAPI_CACHE)) if os.path.exists(_BRAPI_CACHE) else {}
    except Exception:
        cache = {}
    chave = f"{hoje}|{ticker}"
    if chave in cache:
        return cache[chave]
    try:
        r = requests.get(f"https://brapi.dev/api/quote/{requests.utils.quote(ticker)}", timeout=20,
                         headers={"Authorization": f"Bearer {token}"})
        if r.status_code != 200:
            log("brapi falhou:", ticker, r.status_code, r.text[:120])
            return None
        q = r.json()["results"][0]
        t = datetime.fromisoformat(str(q["regularMarketTime"]).replace("Z", "+00:00")).astimezone(BRT)
        out = {"preco": float(q["regularMarketPrice"]), "variacao_pct": float(q["regularMarketChangePercent"]),
               "data": t.date().isoformat(), "hora": t.strftime("%H:%M")}
    except Exception as e:
        log("brapi falhou:", ticker, repr(e)[:120])
        return None
    if out["data"] == hoje and now_utc().astimezone(BRT).strftime("%H:%M") >= "18:30":  # pregão encerrado: guarda
        cache = {k: v for k, v in cache.items() if k.startswith(hoje)}
        cache[chave] = out
        os.makedirs("data", exist_ok=True)
        json.dump(cache, open(_BRAPI_CACHE, "w"))
    return out


def _confere(nome, yahoo, b3):
    """Registra divergência entre Yahoo e brapi; a brapi (dados da B3) prevalece."""
    if yahoo and b3 and abs(yahoo["variacao_pct"] - b3["variacao_pct"]) > 0.15:
        log(f"divergência {nome}: Yahoo {yahoo['variacao_pct']:+.2f}% x B3/brapi {b3['variacao_pct']:+.2f}% — vale a B3")


def cotacao(simbolo: str):
    """Retorna dict com preco, anterior, variacao_pct, data (BRT) e hora, ou None."""
    for host in HOSTS:
        try:
            r = requests.get(f"{host}/v8/finance/chart/{requests.utils.quote(simbolo)}",
                             params={"range": "5d", "interval": "1d", "events": "div"}, headers=UA, timeout=15)
            if r.status_code != 200:
                continue
            res = r.json()["chart"]["result"][0]
            meta = res["meta"]
            preco = meta.get("regularMarketPrice")
            t = meta.get("regularMarketTime")
            if preco is None or not t:
                return None
            # datas no fuso da própria bolsa: o candle diário de Tóquio, por exemplo, começa na véspera pelo horário de Brasília
            fuso = timezone(timedelta(seconds=meta.get("gmtoffset") or 0))
            dia = datetime.fromtimestamp(t, fuso).date()
            closes = res.get("indicators", {}).get("quote", [{}])[0].get("close") or []
            anterior = None
            for ts, c in reversed(list(zip(res.get("timestamp") or [], closes))):
                if c is not None and datetime.fromtimestamp(ts, fuso).date() < dia:
                    anterior = c
                    break
            if anterior is None:
                anterior = meta.get("chartPreviousClose")
            if not anterior:
                return None
            # data ex (dividendo/JCP): a B3 desconta o provento do preço de referência e nenhuma fonte grátis
            # reproduz esse ajuste com exatidão; a ação é marcada para ficar fora das maiores altas e baixas
            ex_hoje = any(datetime.fromtimestamp(ev.get("date", 0), fuso).date() == dia
                          for ev in (res.get("events", {}).get("dividends") or {}).values())
            return {"ex_hoje": ex_hoje, "preco": float(preco), "anterior": float(anterior),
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


def _variacao_confirmada(ticker):
    """Variação acima de 15% só entra se houver notícia do dia citando o papel (protege contra erro de dado)."""
    try:
        from .search import google_news
        return bool(google_news(f"{ticker} ações", "pt", horas=24)[:1])
    except Exception:
        return False


def acoes_do_dia(hoje: str):
    out = []
    for t in ACOES:
        c = cotacao(t + ".SA")
        b3 = brapi(t, hoje)
        if b3 and b3["data"] == hoje:
            _confere(t, c, b3)
            c = {**(c or {}), **b3}
        if c and c.get("ex_hoje"):
            log(f"{t} em data ex de provento: fora das maiores altas e baixas (variação sem ajuste confiável)")
        elif c and c["data"] == hoje and abs(c["variacao_pct"]) > 15 and not _variacao_confirmada(t):
            log(f"variação extrema sem notícia que confirme, fica de fora: {t} {c['variacao_pct']:.2f}%")
        elif c and c["data"] == hoje:
            out.append({"ticker": t, "preco": fmt_num(c["preco"], 2, "R$ "), "pct": fmt_pct(c["variacao_pct"]),
                        "v": c["variacao_pct"]})
        time.sleep(0.15)
    out.sort(key=lambda x: x["v"], reverse=True)
    return out


# ---------------------------------------------------------------- fechamento global (19h de Brasília)
# (símbolo Yahoo, nome PT, nome EN, casas, prefixo, grupo PT, grupo EN)
GLOBAL = [
    ("^BVSP", "Ibovespa", "Ibovespa", 0, "", "Brasil", "Brazil"),
    ("^GSPC", "S&P 500", "S&P 500", 0, "", "Estados Unidos", "United States"),
    ("^IXIC", "Nasdaq", "Nasdaq", 0, "", "Estados Unidos", "United States"),
    ("^DJI", "Dow Jones", "Dow Jones", 0, "", "Estados Unidos", "United States"),
    ("^STOXX", "Stoxx 600", "Stoxx 600", 2, "", "Europa", "Europe"),
    ("^GDAXI", "DAX (Alemanha)", "DAX (Germany)", 0, "", "Europa", "Europe"),
    ("^FTSE", "FTSE 100 (Reino Unido)", "FTSE 100 (UK)", 0, "", "Europa", "Europe"),
    ("^FCHI", "CAC 40 (França)", "CAC 40 (France)", 0, "", "Europa", "Europe"),
    ("^N225", "Nikkei (Japão)", "Nikkei (Japan)", 0, "", "Ásia", "Asia"),
    ("^HSI", "Hang Seng (Hong Kong)", "Hang Seng (Hong Kong)", 0, "", "Ásia", "Asia"),
    ("000001.SS", "Xangai (China)", "Shanghai (China)", 0, "", "Ásia", "Asia"),
]
OBRIG_FECH = {"^BVSP", "^GSPC"}
# Índices setoriais da B3: o Yahoo só guarda o dia corrente, então a base é o fechamento anterior informado por ele.
SETORES_B3 = [
    ("SMLL.SA", "Small Caps (SMLL)", "Small caps (SMLL)"),
    ("IFNC.SA", "Financeiro (IFNC)", "Financials (IFNC)"),
    ("IMAT.SA", "Materiais básicos (IMAT)", "Basic materials (IMAT)"),
    ("INDX.SA", "Industrial (INDX)", "Industrials (INDX)"),
    ("ICON.SA", "Consumo (ICON)", "Consumer (ICON)"),
    ("IMOB.SA", "Imobiliário (IMOB)", "Real estate (IMOB)"),
    ("UTIL.SA", "Utilidade pública (UTIL)", "Utilities (UTIL)"),
]


def fechamento_setor(simbolo: str, hoje: str):
    res = _chart(simbolo, "1d", "1d")
    if not res:
        return None
    m = res["meta"]
    t, p, a = m.get("regularMarketTime") or 0, m.get("regularMarketPrice"), m.get("chartPreviousClose")
    if not p or not a or datetime.fromtimestamp(t, BRT).date().isoformat() != hoje \
            or (now_utc().timestamp() - t) / 60 < ASSENTAR_MIN:
        return None
    return {"final": True, "preco": float(p), "anterior": float(a), "variacao_pct": (float(p) / float(a) - 1) * 100}
ASSENTAR_MIN = 30   # sem atualização há 30 min = fechamento consolidado (passou o leilão)


def _chart(simbolo, rng, intervalo):
    for host in HOSTS:
        try:
            r = requests.get(f"{host}/v8/finance/chart/{requests.utils.quote(simbolo)}",
                             params={"range": rng, "interval": intervalo}, headers=UA, timeout=15)
            if r.status_code == 200:
                return r.json()["chart"]["result"][0]
        except Exception as e:
            log("cotação falhou:", simbolo, str(e)[:100])
    return None


def fechamento_indice(simbolo: str, hoje: str):
    """Fechamento do pregão cuja data LOCAL da bolsa é `hoje`.

    Evita dois erros: pegar a sessão seguinte da Ásia (que abre às 21h de Brasília) e
    publicar número preliminar (o Ibovespa só assenta depois do leilão das 18h).
    O Yahoo às vezes deixa a barra diária sem fechamento; aí usa o último preço intradiário daquele dia."""
    from zoneinfo import ZoneInfo
    res = _chart(simbolo, "10d", "1d")
    if not res:
        return None
    meta = res["meta"]
    try:
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
    except Exception:
        tz = timezone.utc
    barras = [(datetime.fromtimestamp(t, tz).date().isoformat(), c)
              for t, c in zip(res.get("timestamp") or [], (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or [])]
    datas = sorted({d for d, _ in barras})
    if hoje not in datas or datas.index(hoje) == 0:
        return None                      # sem pregão hoje (feriado) ou sem dia anterior
    ontem = datas[datas.index(hoje) - 1]
    ultima = datas[-1] == hoje
    t_mkt = meta.get("regularMarketTime") or 0
    if ultima:
        idade = (now_utc().timestamp() - t_mkt) / 60
        if idade < ASSENTAR_MIN or datetime.fromtimestamp(t_mkt, tz).date().isoformat() != hoje:
            return {"final": False}
    intraday = {}

    def fech(dia):
        v = [c for d, c in barras if d == dia and c is not None]
        if v:
            return float(v[-1])
        if not intraday:
            r2 = _chart(simbolo, "10d", "15m") or {}
            for t, c in zip(r2.get("timestamp") or [], ((r2.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []):
                if c is not None:
                    intraday[datetime.fromtimestamp(t, tz).date().isoformat()] = float(c)
        return intraday.get(dia)
    preco = float(meta["regularMarketPrice"]) if ultima and meta.get("regularMarketPrice") else fech(hoje)
    anterior = fech(ontem)
    if not preco or not anterior:
        return None
    hora = datetime.fromtimestamp(t_mkt, BRT).strftime("%H:%M") if ultima else ""
    return {"final": True, "preco": preco, "anterior": anterior,
            "variacao_pct": (preco / anterior - 1) * 100, "hora": hora}


def _num_br(txt):
    return float(txt.replace(".", "").replace(",", "."))


_VERBO = r"(sobe|sobem|subiu|avança|avançou|avanço|alta|ganha|cai|caem|caiu|recua|recuou|recuo|queda|baixa|perde|fecha estável|estável)"
_NEG = ("cai", "caem", "caiu", "recua", "recuou", "recuo", "queda", "baixa", "perde")


def numeros_nas_manchetes(noticias, hoje):
    """Extrai das manchetes do dia os pontos do Ibovespa e a variação/valor do dólar à vista."""
    pontos, dolar = [], []
    for n in noticias:
        if n.get("data") and n["data"][:10] and \
                datetime.fromisoformat(n["data"].replace("Z", "+00:00")).astimezone(BRT).date().isoformat() != hoje:
            continue
        t = n["titulo"]
        for m in re.finditer(r"(\d{3}\.\d{3})(?:,\d+)?\s*pontos", t):
            pontos.append((_num_br(m.group(1)), n))
        m = re.search(r"d[óo]lar\b(.{0,40})", t, re.I)
        if m:
            trecho = m.group(1)
            v = re.search(_VERBO, trecho, re.I)
            pct = re.search(r"(\d+,\d{1,2})\s*%", trecho)
            val = re.search(r"R\$\s*(\d,\d{2,4})", trecho)
            if v and (pct or val):
                sinal = -1 if v.group(1).lower() in _NEG else 1
                dolar.append({"pct": sinal * _num_br(pct.group(1)) if pct else None,
                              "valor": _num_br(val.group(1)) if val else None, "n": n})
    return pontos, dolar


def dolar_fechamento(hoje, manchetes_dolar, ref_brt):
    """Dólar à vista. O BRL=X do Yahoo é cotação internacional de 24h: a variação diária dele não bate
    com o fechamento do mercado brasileiro. Prioridade: duas manchetes do dia que concordem; se não houver,
    compara o Yahoo no mesmo horário (fechamento da B3) de hoje e do pregão anterior."""
    com_pct = [d for d in manchetes_dolar if d["pct"] is not None]
    for d in com_pct:
        iguais = [x for x in com_pct if abs(x["pct"] - d["pct"]) < 0.015]
        fontes = {x["n"]["fonte"] for x in iguais}
        if len(fontes) >= 2:
            valores = [x["valor"] for x in manchetes_dolar if x["valor"] and (x["pct"] is None or abs(x["pct"] - d["pct"]) < 0.015)]
            valor = max(valores, key=lambda v: len(f"{v}")) if valores else None
            return {"pct": d["pct"], "valor": valor, "origem": "manchetes", "fontes": [x["n"] for x in iguais]}
    res = _chart("BRL=X", "5d", "5m")
    if not res:
        return None
    pts = [(datetime.fromtimestamp(t, BRT), c) for t, c in
           zip(res.get("timestamp") or [], res["indicators"]["quote"][0]["close"] or []) if c]
    dias = sorted({t.date() for t, _ in pts if t.weekday() < 5})
    hoje_d = datetime.fromisoformat(hoje).date()
    if hoje_d not in dias or dias.index(hoje_d) == 0:
        return None
    ontem_d = dias[dias.index(hoje_d) - 1]

    def no_horario(dia):
        lim = datetime.combine(dia, ref_brt, BRT)
        v = [c for t, c in pts if t.date() == dia and t <= lim]
        return v[-1] if v else None
    a, b = no_horario(hoje_d), no_horario(ontem_d)
    if not a or not b:
        return None
    return {"pct": (a / b - 1) * 100, "valor": a, "origem": "yahoo", "fontes": []}


DIAS_PT = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
DIAS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MESES_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def abertura_data(hoje: str):
    """'Nesta segunda (14/12/26),' / 'On Monday (Dec 14, 2026),': a matéria fica no site e precisa dizer de que dia fala."""
    d = datetime.fromisoformat(hoje).date()
    return (f"Nesta {DIAS_PT[d.weekday()]} ({d.strftime('%d/%m/%y')}),",
            f"On {DIAS_EN[d.weekday()]} ({MESES_EN[d.month - 1]} {d.day}, {d.year}),")


def com_data(paragrafo: str, abertura: str) -> str:
    """Garante que o 1º parágrafo comece pela data do pregão."""
    p = (paragrafo or "").strip()
    if p.lower().startswith(abertura.lower()):
        return p
    if p.lower().startswith(abertura.split(" (")[0].lower()):   # IA usou o dia sem a data: troca pelo formato completo
        p = p[len(abertura.split(" (")[0]):].lstrip(" ,(0123456789/)")
    else:
        primeira = p.split(" ", 1)[0]
        if primeira in ("O", "A", "Os", "As", "The"):
            p = primeira.lower() + p[len(primeira):]
    return f"{abertura} {p}"


def hora_do_fechamento(state) -> bool:
    """A partir das 19h (B3 fecha às 17h50, leilão às 18h; Nova York às 18h no horário de verão do Brasil).
    Tenta de novo nos ciclos seguintes até as 22h59 se os números ainda não estiverem consolidados."""
    agora = now_utc().astimezone(BRT)
    if agora.weekday() >= 5 or not (19 <= agora.hour < 23):
        return False
    return state.get("fechamento_dia") != agora.date().isoformat()


def texto_padrao_fechamento(tabela, altas, baixas):
    """Texto do fechamento escrito só com os dados (sem IA): usado quando não há IA ou ela cita número fora dos dados."""
    def frase(r, lg):
        pct = r["pct"].lstrip("+-")
        zero = pct.startswith("0,00")
        if lg == "pt":
            v = "fechou estável" if zero else f"fechou em {'alta' if r['sobe'] else 'baixa'} de {pct}"
            nome = {"Ibovespa": "o Ibovespa", "Dólar à vista": "o dólar à vista"}.get(r["nome_pt"], r["nome_pt"])
            return f"{nome} {v}, em {r['valor']}"
        v = "closed flat" if zero else f"closed {'up' if r['sobe'] else 'down'} {pct}"
        return f"{r['nome_en']} {v} at {r['valor']}"
    ib = next((r for r in tabela if r.get("simbolo") == "^BVSP"), tabela[0])
    br = [r for r in tabela if r.get("simbolo") in ("^BVSP", "USDBRL")]
    fora = [r for r in tabela if r not in br][:6]
    pct_ib = ib["pct"].lstrip("+-")
    t = {"titulo_pt": f"Ibovespa {'sobe' if ib['sobe'] else 'cai'} {pct_ib} no fechamento",
         "titulo_en": f"Ibovespa {'rises' if ib['sobe'] else 'falls'} {pct_ib} at the close",
         "linha_fina_pt": "Os números das principais bolsas do mundo, do dólar e das ações que mais subiram e caíram.",
         "linha_fina_en": "Figures for the world's main stock markets, the dollar and the biggest movers.",
         "corpo_pt": ["; ".join(frase(r, "pt") for r in br) + "."],
         "corpo_en": ["; ".join(frase(r, "en") for r in br) + "."],
         "por_que_importa_pt": None, "por_que_importa_en": None, "amanha_pt": [], "amanha_en": []}
    if fora:
        t["corpo_pt"].append("Lá fora: " + "; ".join(frase(r, "pt") for r in fora) + ".")
        t["corpo_en"].append("Abroad: " + "; ".join(frase(r, "en") for r in fora) + ".")
    if altas:
        t["corpo_pt"].append("Maiores altas do Ibovespa: " + ", ".join(f"{a['ticker']} ({a['pct']})" for a in altas[:3]) + ".")
        t["corpo_en"].append("Top Ibovespa gainers: " + ", ".join(f"{a['ticker']} ({a['pct']})" for a in altas[:3]) + ".")
    if baixas:
        t["corpo_pt"].append("Maiores baixas: " + ", ".join(f"{a['ticker']} ({a['pct']})" for a in baixas[:3]) + ".")
        t["corpo_en"].append("Top decliners: " + ", ".join(f"{a['ticker']} ({a['pct']})" for a in baixas[:3]) + ".")
    return t


def montar_fechamento(ai, artigos, state):
    """Cria o panorama de fechamento das bolsas, ou None se os números não estiverem consolidados e conferidos."""
    from .search import google_news

    agora_brt = now_utc().astimezone(BRT)
    hoje = agora_brt.date().isoformat()
    pn = {"itens": [], "em": iso(now_utc())}

    dados = {}
    for sim, *_ in GLOBAL:
        c = fechamento_indice(sim, hoje)
        if c:
            dados[sim] = c
        time.sleep(0.2)
    if (dados.get("^BVSP") or {}).get("final"):
        b3 = brapi("^BVSP", hoje)
        if b3 and b3["data"] == hoje and now_utc().astimezone(BRT).strftime("%H:%M") >= "18:30":
            _confere("Ibovespa", dados["^BVSP"], b3)
            dados["^BVSP"] = {**dados["^BVSP"], "preco": b3["preco"], "variacao_pct": b3["variacao_pct"]}
    pendentes = [s for s in OBRIG_FECH if not (dados.get(s) or {}).get("final")]
    if pendentes:
        log("fechamento adiado, números ainda não consolidados:", pendentes)
        return None, pn

    noticias_br = google_news("Ibovespa fecha hoje", "pt", horas=24)[:10] + google_news("dólar fecha hoje", "pt", horas=24)[:8]
    noticias_us = google_news("stocks close Wall Street today", "en", horas=24)[:6]
    noticias_eu = google_news("European stocks close", "en", horas=24)[:5]
    noticias_as = google_news("Asian shares close Nikkei Hang Seng", "en", horas=24)[:5]
    noticias_ag = google_news("agenda mercado amanhã", "pt", horas=24)[:5] + google_news("week ahead markets economic calendar", "en", horas=72)[:4]

    # conferência do Ibovespa com uma segunda fonte (manchetes do dia)
    ib = dados["^BVSP"]
    pontos, man_dolar = numeros_nas_manchetes(noticias_br, hoje)
    if pontos:
        bate = [p for p, _ in pontos if abs(p / ib["preco"] - 1) < 0.0003]
        if not bate:
            outros = sorted(p for p, _ in pontos)
            if len(pontos) >= 2 and abs(outros[0] / outros[-1] - 1) < 0.0003:
                log("fechamento adiado: Ibovespa nos dados", round(ib["preco"]), "≠ manchetes", outros)
                return None, pn
            log("aviso: manchetes com pontos divergentes entre si; seguem os dados", outros)
    else:
        log("aviso: nenhuma manchete com os pontos do Ibovespa para conferir; seguem os dados consolidados")

    ref = datetime.strptime(ib["hora"] or "18:00", "%H:%M").time()
    dl = dolar_fechamento(hoje, man_dolar, min(ref, datetime.strptime("18:00", "%H:%M").time()))
    acoes = acoes_do_dia(hoje)
    altas, baixas = acoes[:5], list(reversed(acoes[-5:])) if len(acoes) >= 10 else []

    tabela = []
    for sim, pt, en, casas, pref, gpt, gen in GLOBAL:
        c = dados.get(sim)
        if not c or not c.get("final"):
            continue
        tabela.append({"simbolo": sim, "nome_pt": pt, "nome_en": en, "grupo_pt": gpt, "grupo_en": gen,
                       "valor": fmt_num(c["preco"], casas, pref), "pct": fmt_pct(c["variacao_pct"]),
                       "sobe": c["variacao_pct"] >= 0})
        if sim == "^BVSP" and dl:
            if dl["origem"] == "manchetes":     # duas fontes concordam: percentual exato
                casas = max(2, len(f"{dl['valor']}".split(".")[1])) if dl["valor"] else 2
                valor, pct = (fmt_num(dl["valor"], casas, "R$ ") if dl["valor"] else "—"), fmt_pct(dl["pct"])
            else:                                # sem confirmação: só direção e valor aproximado
                valor = "≈ " + fmt_num(dl["valor"], 2, "R$ ")
                pct = "estável" if abs(dl["pct"]) < 0.1 else ("alta" if dl["pct"] > 0 else "queda")
            tabela.append({"simbolo": "USDBRL", "nome_pt": "Dólar à vista", "nome_en": "USD/BRL (spot)",
                           "grupo_pt": gpt, "grupo_en": gen, "valor": valor, "pct": pct,
                           "pct_en": {"alta": "up", "queda": "down", "estável": "flat"}.get(pct, pct),
                           "sobe": dl["pct"] >= 0})
    for sim, pt, en in SETORES_B3:
        c = fechamento_setor(sim, hoje)
        time.sleep(0.15)
        if c:
            tabela.append({"simbolo": sim, "nome_pt": pt, "nome_en": en, "grupo_pt": "Setores da B3", "grupo_en": "B3 sectors",
                           "valor": fmt_num(c["preco"], 2), "pct": fmt_pct(c["variacao_pct"]), "sobe": c["variacao_pct"] >= 0})
    numeros = {f'{r["grupo_pt"]} | {r["nome_pt"]}': {"valor": r["valor"], "variacao": r["pct"]} for r in tabela}
    manchetes = {
        "Brasil": [{"fonte": n["fonte"], "titulo": n["titulo"]} for n in noticias_br],
        "EUA": [{"fonte": n["fonte"], "titulo": n["titulo"]} for n in noticias_us],
        "Europa": [{"fonte": n["fonte"], "titulo": n["titulo"]} for n in noticias_eu],
        "Ásia": [{"fonte": n["fonte"], "titulo": n["titulo"]} for n in noticias_as],
        "Agenda": [{"fonte": n["fonte"], "titulo": n["titulo"]} for n in noticias_ag],
    }
    do_dia = [a["pt"]["titulo"] for a in artigos if a["publicado_em"][:10] >= hoje and a["tema"] in ("mercados", "economia")][:15]

    prompt = f"""Escreva o PANORAMA DE FECHAMENTO DAS BOLSAS de hoje ({hoje}) para o Chance, em português e inglês.

Números oficiais (use EXATAMENTE estes valores, sem arredondar nem inventar outros; índice ausente = não cite):
{numeros}

Maiores altas entre as ações mais negociadas do Ibovespa: {[(a['ticker'], a['pct']) for a in altas]}
Maiores baixas: {[(a['ticker'], a['pct']) for a in baixas]}

Manchetes do dia por região (para explicar o que moveu cada mercado; use só o que estiver aqui):
{manchetes}
Matérias do Chance de hoje: {do_dia}

Estrutura do corpo, um parágrafo curto para cada item que tiver material:
1) abertura: o tom do dia nas bolsas do mundo em 1 ou 2 frases. O 1º parágrafo do corpo_pt começa EXATAMENTE com
   "{abertura_data(hoje)[0]}" e o do corpo_en com "{abertura_data(hoje)[1]}" (a matéria fica no site e precisa dizer de que dia fala);
2) Estados Unidos; 3) Europa; 4) Ásia (o pregão asiático é o da madrugada de hoje);
5) Brasil: Ibovespa, dólar, os setores da B3 que mais se destacaram e as ações que mais pesaram.
Em "amanha", liste só eventos de amanhã que aparecerem nas manchetes de Agenda ou nas outras; se não houver, devolva lista vazia.

Se o dólar vier sem percentual (só "alta", "queda" ou "estável"), escreva só a direção e o valor aproximado, sem percentual.
Regras: tom neutro; sem recomendação de investimento; não cite número que não esteja acima;
se as manchetes não explicarem o movimento de uma região, diga só o que os números mostram.

Devolva JSON:
{{"titulo_pt": "até 90 caracteres, com o tom global e o Ibovespa", "linha_fina_pt": "1 frase",
  "corpo_pt": ["4 a 5 parágrafos curtos"], "por_que_importa_pt": "1 frase", "amanha_pt": ["..."],
  "titulo_en": "...", "linha_fina_en": "...", "corpo_en": ["..."], "por_que_importa_en": "...", "amanha_en": ["..."],
  "fontes_usadas": ["títulos das manchetes usadas"]}}"""
    try:
        texto, _ = ai.ask(prompt, tarefa="atualizar")
    except AIUnavailable:
        log("fechamento: sem IA disponível, publica o texto montado só com os dados")
        texto = {"_padrao": True}

    # trava: todo percentual citado no texto precisa existir nos dados
    validos = {x["pct"].lstrip("+-") for x in tabela if "%" in x["pct"]} | {x["pct"].lstrip("+-") for x in altas + baixas}
    corpo = " ".join((texto.get("corpo_pt") or []) + (texto.get("amanha_pt") or [])) + " " + \
        (texto.get("titulo_pt") or "") + " " + (texto.get("linha_fina_pt") or "")
    citados = {c.lstrip("+-−") for c in re.findall(r"[+\-−]?\d+,\d{1,2}%", corpo)}
    estranhos = sorted(citados - validos)
    if estranhos or texto.get("_padrao"):
        if estranhos:
            log("fechamento: texto citou números fora dos dados, uso texto montado com os dados", estranhos)
        texto = texto_padrao_fechamento(tabela, altas, baixas)
    for lg, ab in zip(("pt", "en"), abertura_data(hoje)):
        corpo_l = texto.get("corpo_" + lg) or [""]
        texto["corpo_" + lg] = [com_data(corpo_l[0], ab)] + corpo_l[1:]
    for lg, rot in (("pt", "No radar para amanhã: "), ("en", "On the radar for tomorrow: ")):
        am = [x for x in (texto.get("amanha_" + lg) or []) if x]
        if am:
            texto["corpo_" + lg] = (texto.get("corpo_" + lg) or []) + [rot + "; ".join(am) + "."]

    usados = set(texto.get("fontes_usadas") or [])
    fontes = [{"nome": "Yahoo Finanças (cotações, dados não oficiais)", "titulo": "Cotações de fechamento",
               "url": "https://finance.yahoo.com/quote/%5EBVSP/", "tipo": "checagem"}]
    vistos = set()
    extras = (dl or {}).get("fontes") or []
    for n in noticias_br + noticias_us + noticias_eu + noticias_as + noticias_ag + extras:
        if (n["titulo"] in usados or n in extras) and n["url"] not in vistos:
            vistos.add(n["url"])
            fontes.append({"nome": n["fonte"], "titulo": n["titulo"], "url": n["url"],
                           "tipo": "checagem" if n in extras else "noticia"})
    agora = iso(now_utc())
    art = {
        "id": f"fechamento-{hoje}", "slug": f"fechamento-dos-mercados-{hoje}",
        "publicado_em": agora, "atualizado_em": agora, "tema": "mercados", "regiao": "brasil",
        "relevancia": 8, "tipo": "fato_simples", "formato": "fechamento", "veredito": "dados", "nivel_checagem": 1,
        "pt": {k: texto.get(k + "_pt") for k in ("titulo", "linha_fina", "corpo", "por_que_importa")},
        "en": {k: texto.get(k + "_en") for k in ("titulo", "linha_fina", "corpo", "por_que_importa")},
        "chapeu": {"pt": "Fechamento", "en": "Market close"},
        "tags": ["ibovespa", "dolar", "bolsas", "wall-street", "europa", "asia"], "entidades": ["Ibovespa", "B3"],
        "foto": None, "fontes": fontes, "comentario": None,
        "mercado": {"tabela": tabela, "altas": altas, "baixas": baixas, "hora": ib["hora"], "data": hoje},
    }
    for a in art["pt"], art["en"]:
        a["o_que_nao_se_confirmou"] = []
    return art, pn


def variacoes(simbolo: str):
    """Variação do último pregão em andamento/encerrado e do pregão anterior, para conferir o que a matéria afirma.
    Devolve {"atual": pct, "dia_atual": data, "anterior": pct, "dia_anterior": data, "preco": v} ou None."""
    for host in HOSTS:
        try:
            r = requests.get(f"{host}/v8/finance/chart/{requests.utils.quote(simbolo)}",
                             params={"range": "10d", "interval": "1d"}, headers=UA, timeout=15)
            if r.status_code != 200:
                continue
            res = r.json()["chart"]["result"][0]
            meta = res["meta"]
            pts = [(datetime.fromtimestamp(ts, BRT).date(), c) for ts, c in
                   zip(res.get("timestamp") or [], res["indicators"]["quote"][0].get("close") or []) if c]
            preco = meta.get("regularMarketPrice")
            dia = datetime.fromtimestamp(meta.get("regularMarketTime"), BRT).date()
            pts = [p for p in pts if p[0] < dia] + [(dia, preco)]
            if len(pts) < 3:
                return None
            (d2, c2), (d1, c1), (d0, c0) = pts[-3], pts[-2], pts[-1]
            return {"atual": (c0 / c1 - 1) * 100, "dia_atual": d0.isoformat(),
                    "anterior": (c1 / c2 - 1) * 100, "dia_anterior": d1.isoformat(), "preco": float(c0)}
        except Exception as e:
            log("variações falharam:", simbolo, str(e)[:100])
    return None
