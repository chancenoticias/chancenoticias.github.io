"""Fluxo do comentário do editor pelo Telegram.

1. A IA marca uma matéria como "vale opinião" -> o bot manda para o editor.
2. O editor RESPONDE àquela mensagem (função "Responder" do Telegram) com a opinião, do jeito que quiser.
3. A IA devolve uma versão sóbria e isenta, apontando o que mudou e por quê.
4. O editor responde "OK" para publicar, ou responde com ajustes (volta ao passo 3),
   ou "descartar" para encerrar.
As respostas são lidas a cada ciclo da automação (até 30 min).
"""
import json
import os

import requests

from .ai import AIUnavailable
from .util import iso, log, now_utc

TG = "https://api.telegram.org/bot{token}/{method}"

SISTEMA_COMENTARIO = """Você ajuda o editor do Chance a transformar a opinião dele em um comentário publicável.
Regras:
- Preserve a ideia central e a voz do editor; não invente argumentos que ele não deu.
- Torne o texto sóbrio, baseado nos fatos da matéria, sem viés político-partidário, sem ataques pessoais, sem adjetivos de valor.
- Se a opinião contiver afirmação factual não sustentada pela matéria, retire ou transforme em pergunta, e avise.
- Limite regulatório (Resolução CVM 20; o editor não é analista credenciado): retire preço-alvo, preço justo, valuation, "ação barata/cara" e indicação de comprar, vender ou manter um papel específico; opinião sobre cenário, setor e macro pode ficar. Explique o ajuste.
- Se houver inclinação política (elogio ou crítica a partido, político ou ideologia), neutralize e explique o ajuste.
- 60 a 160 palavras.
Responda apenas com JSON."""


def _enabled():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def _call(method, **params):
    url = TG.format(token=os.environ["TELEGRAM_BOT_TOKEN"], method=method)
    r = requests.post(url, json=params, timeout=30)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data}")
    return data["result"]


def _send(text, reply_to=None):
    params = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text[:4000], "disable_web_page_preview": True}
    if reply_to:
        params["reply_to_message_id"] = reply_to
    return _call("sendMessage", **params)["message_id"]


def boas_vindas(state):
    """Uma única mensagem quando o chat do editor é conectado, para confirmar que está tudo certo."""
    if not _enabled() or state.get("editor_conectado"):
        return
    try:
        _send("👋 Oi, Glauco! O editor do Chance está conectado.\n\nQuando uma matéria merecer comentário, eu te mando aqui. "
              "Responda à mensagem com a sua opinião, do seu jeito; devolvo uma versão sóbria para você aprovar com OK, ajustar ou DESCARTAR.")
        state["editor_conectado"] = True
        log("Telegram: chat do editor conectado (boas-vindas enviada)")
    except Exception as e:
        log("Telegram: boas-vindas falhou:", str(e)[:160])


def informar_chat_id(state):
    """Só na configuração: com o token salvo e sem TELEGRAM_CHAT_ID, o bot responde a quem
    mandou mensagem com o número do chat (nada vai para o registro público)."""
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_CHAT_ID"):
        return
    try:
        ups = _call("getUpdates", timeout=0, allowed_updates=["message"])
    except Exception as e:
        log("Telegram getUpdates falhou:", str(e)[:120])
        return
    avisados = state.setdefault("chat_id_avisado", [])
    for up in ups:
        chat = (up.get("message") or {}).get("chat") or {}
        if chat.get("type") == "private" and chat.get("id") not in avisados:
            _call("sendMessage", chat_id=chat["id"], text=(
                f"Olá! Seu código de chat é:\n\n{chat['id']}\n\n"
                "Guarde no GitHub como secret TELEGRAM_CHAT_ID para ativar os comentários do Chance."))
            avisados.append(chat["id"])
            log("código de chat enviado pelo Telegram")
    if not ups:
        log("Telegram: nenhuma mensagem recebida ainda; mande um oi para o bot")


def pedir_opiniao(art, motivo, ed_state, site_url):
    if not _enabled():
        return
    link = f"{site_url.rstrip('/')}/materia/{art['slug']}.html" if site_url else ""
    txt = (f"💬 Vale um comentário seu?\n\n{art['pt']['titulo']}\n{art['pt']['linha_fina'] or ''}\n\n"
           f"Por quê: {motivo}\n{link}\n\n"
           "➡️ RESPONDA a esta mensagem com a sua opinião, do seu jeito. Eu devolvo uma versão sóbria para você aprovar.")
    try:
        mid = _send(txt)
        ed_state.setdefault("pendentes", {})[str(mid)] = {"artigo": art["id"], "etapa": "aguardando_opiniao", "criado": iso(now_utc())}
    except Exception as e:
        log("Telegram falhou:", e)


def _revisar(ai, art, opiniao, anterior=None):
    prompt = f"""Matéria:
Título: {art['pt']['titulo']}
{json.dumps(art['pt']['corpo'], ensure_ascii=False)}
Checagem: {art['veredito']}

Opinião do editor (texto livre):
{opiniao}

{"Versão anterior proposta: " + anterior if anterior else ""}

Devolva {{"comentario_pt": "...", "comentario_en": "tradução fiel", "ajustes": ["o que foi mudado e por quê, em linguagem direta"], "alertas": ["afirmações que não pude sustentar, se houver"]}}"""
    resp, _ = ai.ask(prompt, system=SISTEMA_COMENTARIO, temperature=0.3)
    return resp


def processar_respostas(ai, artigos_por_id, ed_state):
    """Lê respostas do editor e avança o fluxo. Retorna ids de artigos alterados."""
    if not _enabled():
        return set()
    alterados = set()
    try:
        updates = _call("getUpdates", offset=ed_state.get("offset", 0), timeout=0, allowed_updates=["message"])
    except Exception as e:
        log("Telegram getUpdates falhou:", e)
        return alterados
    pend = ed_state.setdefault("pendentes", {})
    chat_ok = str(os.environ["TELEGRAM_CHAT_ID"])
    for up in updates:
        ed_state["offset"] = up["update_id"] + 1
        msg = up.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != chat_ok:
            continue
        texto = (msg.get("text") or "").strip()
        ref = str((msg.get("reply_to_message") or {}).get("message_id", ""))
        if not texto or ref not in pend:
            continue
        item = pend.pop(ref)
        art = artigos_por_id.get(item["artigo"])
        if not art:
            continue
        comando = texto.lower().strip(" .!")
        try:
            if item["etapa"] == "aguardando_aprovacao" and comando in ("ok", "aprovado", "aprovar", "publica", "publicar", "sim"):
                art["comentario"] = {"pt": item["proposta"]["comentario_pt"], "en": item["proposta"]["comentario_en"],
                                     "em": iso(now_utc())}
                art["atualizado_em"] = iso(now_utc())
                alterados.add(art["id"])
                _send("✅ Comentário publicado. Entra no site no próximo ciclo.", reply_to=msg["message_id"])
                continue
            if comando in ("descartar", "cancelar", "nao", "não"):
                _send("🗑️ Ok, sem comentário nesta matéria.", reply_to=msg["message_id"])
                continue
            anterior = item.get("proposta", {}).get("comentario_pt") if item["etapa"] == "aguardando_aprovacao" else None
            opiniao = texto if not anterior else f"{item.get('opiniao', '')}\nAjuste pedido agora: {texto}"
            prop = _revisar(ai, art, opiniao, anterior)
            ajustes = "\n".join("• " + a for a in prop.get("ajustes", [])) or "• nenhum ajuste relevante"
            alertas = "\n".join("⚠️ " + a for a in prop.get("alertas", []))
            mid = _send(f"✍️ Proposta de comentário:\n\n{prop.get('comentario_pt', '')}\n\nO que ajustei:\n{ajustes}\n{alertas}\n\n"
                        "➡️ RESPONDA a esta mensagem com OK para publicar, com o que quer mudar, ou com DESCARTAR.",
                        reply_to=msg["message_id"])
            pend[str(mid)] = {"artigo": art["id"], "etapa": "aguardando_aprovacao", "proposta": prop,
                              "opiniao": opiniao, "criado": iso(now_utc())}
        except AIUnavailable as e:
            pend[ref] = item  # tenta de novo no próximo ciclo
            ed_state["offset"] = up["update_id"]  # relê esta mensagem no próximo ciclo
            log("IA indisponível para comentário:", e)
            break
    return alterados
