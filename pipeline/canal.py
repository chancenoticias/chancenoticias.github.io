"""Canal público no Telegram (@chancenoticias): um resumo por ciclo com as matérias novas.

O ciclo só monta a mensagem (canal_msg.json). Quem envia é o workflow, DEPOIS que o site
foi publicado, para o link nunca abrir uma página que ainda não existe.
"""
import html
import json
import os
from datetime import timedelta, timezone

from .util import ROOT, log, now_utc

ICONES = {"politica": "🔵", "economia": "🟡", "mercados": "🟢", "geopolitica": "🟣"}
NOMES = {"politica": "Política", "economia": "Economia", "mercados": "Finanças e mercados", "geopolitica": "Geopolítica"}
MAX_ITENS = 6
ARQUIVO = ROOT / "canal_msg.json"


def _payload(texto, previa, hora):
    return {"chat_id": os.environ.get("TELEGRAM_CANAL") or "@chancenoticias", "text": texto.strip()[:4000],
            "parse_mode": "HTML", "disable_web_page_preview": not previa,
            "disable_notification": hora >= 22 or hora < 7}   # madrugada: entra sem som


def _msg_fechamento(a, site_url):
    """Mensagem própria do fechamento: números da tabela (dados, nunca texto da IA) + link."""
    m = a.get("mercado") or {}
    linhas = ["📊 <b>Fechamento das bolsas</b> · " + "/".join(reversed((m.get("data") or "")[5:].split("-"))), ""]
    quero = ["Ibovespa", "Dólar à vista", "S&P 500", "Nasdaq", "Stoxx 600", "Nikkei (Japão)"]
    por_nome = {r["nome_pt"]: r for r in m.get("tabela") or []}
    for n in quero:
        r = por_nome.get(n)
        if r:
            seta = "🟢" if r.get("sobe") else "🔴"
            linhas.append(f"{seta} {html.escape(n)}: {html.escape(r['valor'])} ({html.escape(r['pct'])})")
    linhas += ["", f'<a href="{site_url}materia/{a["slug"]}.html">{html.escape(a["pt"]["titulo"])}</a>']
    return "\n".join(linhas)


def preparar(novos, site_url):
    """Grava em canal_msg.json a lista de mensagens do ciclo (o workflow envia depois de o site estar no ar)."""
    if ARQUIVO.exists():
        ARQUIVO.unlink()
    if not novos or not site_url:
        return
    hora = now_utc().astimezone(timezone(timedelta(hours=-3))).hour
    msgs = [_payload(_msg_fechamento(a, site_url), False, hora) for a in novos if a.get("formato") == "fechamento"]
    novos = sorted((a for a in novos if a.get("formato") != "fechamento"), key=lambda a: -(a.get("relevancia") or 0))
    if novos:
        linhas = ["<b>CHANCE.</b> · novas matérias", ""]
        for a in novos[:MAX_ITENS]:
            tema = a.get("tema", "economia")
            chapeu = (a.get("chapeu") or {}).get("pt") or NOMES.get(tema, "")
            url = site_url + f"materia/{a['slug']}.html"
            linhas.append(f"{ICONES.get(tema, '▪️')} <b>{html.escape(chapeu)}</b>")
            linhas.append(f'<a href="{url}">{html.escape(a["pt"]["titulo"])}</a>')
            linhas.append("")
        if len(novos) > MAX_ITENS:
            linhas.append(f'+ {len(novos) - MAX_ITENS} no <a href="{site_url}">site</a>')
        msgs.append(_payload("\n".join(linhas), len(novos) == 1, hora))   # com uma matéria só, mostra a prévia
    ARQUIVO.write_text(json.dumps(msgs, ensure_ascii=False), encoding="utf-8")
    log(f"canal: {len(msgs)} mensagem(ns) preparada(s)")
