"""Prepara os dados da Abertura do dia (sem IA): cotações com situação, agenda oficial, manchetes da agenda e destaques da noite.
Grava data/abertura/AAAA-MM-DD-dados.json para o Claude escrever o texto."""
import json, os, re, sys, time
sys.path.insert(0, ".")
from datetime import timedelta
from pipeline import formatos as F
from pipeline.market import BRT, cotacao, fmt_num, fmt_pct, DIAS_PT
from pipeline.search import google_news
from pipeline.util import iso, now_utc

artigos = json.load(open("data/articles.json"))
agora = now_utc().astimezone(BRT)
hoje = agora.date()
tabela = []
for sim, pt, en, casas, pref, gpt, gen in F.ABERTURA:
    c = cotacao(sim)
    time.sleep(0.2)
    if not c or (gpt == "Ásia" and c["data"] != hoje.isoformat()):
        continue
    sit = F.situacao(sim)
    if not sit:
        continue
    if sit == "fechado" and c["data"] != hoje.isoformat():
        continue  # fechado e sem negócio hoje (feriado ou ainda não abriu): o número é da sessão anterior
    st_pt, st_en = ("fechado", "closed") if sit == "fechado" else ("em negociação", "trading")
    tabela.append({"simbolo": sim, "nome_pt": f"{pt} · {st_pt}", "nome_en": f"{en} · {st_en}", "grupo_pt": gpt, "grupo_en": gen,
                   "situacao": sit, "valor": fmt_num(c["preco"], casas, pref), "pct": fmt_pct(c["variacao_pct"]),
                   "sobe": c["variacao_pct"] >= 0})
ontem = sorted((a for a in artigos if a.get("formato") == "fechamento"), key=lambda a: a["publicado_em"])
ref = []
if ontem:
    for r in ontem[-1].get("mercado", {}).get("tabela", []):
        if r["simbolo"] in ("^BVSP", "USDBRL"):
            ref.append({**r, "nome_pt": r["nome_pt"] + " · fechamento anterior", "nome_en": r["nome_en"] + " · previous close",
                        "grupo_pt": "Brasil", "grupo_en": "Brazil", "situacao": "fechado"})
agenda = F.agenda_ibge(hoje)
if hoje.weekday() == 0:
    agenda.append("08:25 — Banco Central divulga o Boletim Focus (projeções do mercado)")
manch = google_news("agenda do dia mercado hoje indicadores", "pt", horas=18)[:8] + google_news("economic calendar today", "en", horas=18)[:5]
noite = [a for a in artigos if a["publicado_em"] >= iso(now_utc() - timedelta(hours=14))
         and (a.get("relevancia") or 0) >= 8 and a.get("formato") not in ("fechamento", "abertura", "giro")][:8]
dados = {"data": hoje.isoformat(), "dia_semana": DIAS_PT[hoje.weekday()], "hora": agora.strftime("%H:%M"),
         "tabela": ref + tabela, "agenda_oficial": agenda,
         "manchetes_agenda": [{"fonte": n["fonte"], "titulo": n["titulo"], "url": n.get("url")} for n in manch],
         "destaques": [{"titulo": a["pt"]["titulo"], "linha_fina": a["pt"].get("linha_fina"), "slug": a["slug"]} for a in noite]}
os.makedirs("data/abertura", exist_ok=True)
json.dump(dados, open(f"data/abertura/{hoje.isoformat()}-dados.json", "w"), ensure_ascii=False, indent=1)
print("linhas na tabela:", len(dados["tabela"]), "| agenda:", len(agenda), "| destaques:", len(noite))
