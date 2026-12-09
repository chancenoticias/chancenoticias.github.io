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


def preparar(novos, site_url):
    if ARQUIVO.exists():
        ARQUIVO.unlink()
    if not novos or not site_url:
        return
    novos = sorted(novos, key=lambda a: -(a.get("relevancia") or 0))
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
    hora = now_utc().astimezone(timezone(timedelta(hours=-3))).hour
    payload = {
        "chat_id": os.environ.get("TELEGRAM_CANAL") or "@chancenoticias",
        "text": "\n".join(linhas).strip()[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": len(novos) > 1,   # com uma matéria só, mostra a prévia (selo do tema)
        "disable_notification": hora >= 22 or hora < 7,  # madrugada: entra sem som
    }
    ARQUIVO.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    log(f"canal: mensagem preparada com {min(len(novos), MAX_ITENS)} matéria(s)")
