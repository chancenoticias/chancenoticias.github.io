import re
"""Ciclo completo: respostas do editor -> coleta -> triagem -> checagem -> redação -> site.

Uso:
  python -m pipeline.run            # ciclo normal (precisa de GEMINI_API_KEY)
  python -m pipeline.run --build    # só regera o site com os dados atuais
  python -m pipeline.run --mock     # gera matérias de exemplo para testar o visual (não usar em produção)
"""
import os
import sys
from datetime import timedelta, timezone

import yaml

from . import editorial
from .ai import AIUnavailable, Gemini
from .build_site import build
from .collect import cluster, collect, collect_empresas, prune_seen
from .search import Tavily
from . import market
from . import canal
from . import impacto
from . import b3
from .fontes import base_checagem
from .related import GENERICAS, _palavras, duplicado
from . import formatos
from .newsroom import SISTEMA, aprofundar, atualizar, mesmo_fato, montar_artigo, redigir, revisar, ampliar, triage, verificar, ler_paginas
from .util import strip_accents, ROOT, iso, load_json, log, now_utc, parse_iso, save_json

# economia de cota (29/12): não reescreve matéria já publicada quando chega material novo
ATUALIZAR_PUBLICADAS = False
# desde 30/12 a Abertura do dia é escrita pelo Claude (tarefa agendada às 8h: tools/abertura_dados.py + publicar_abertura.py)
ABERTURA_PELO_PIPELINE = False
MAX_STORIES = int(os.environ.get("MAX_STORIES_PER_RUN") or "4")
POOL_HOURS = 8
KEEP_DAYS = 30
RESERVA_COMENTARIOS = 6  # chamadas guardadas para o fluxo do editor


def carregar_fotos():
    p = ROOT / "config" / "fotos_aprovadas.yaml"
    if not p.exists():
        return []
    fotos = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("fotos") or []
    return [f for f in fotos if (ROOT / "static" / "fotos" / f["arquivo"]).exists()]


# Agenda (horário de Brasília), disparada pelo cron-job.org via workflow_dispatch:
#   minuto 17 às 3h e das 6h às 22h, todos os dias;
#   minuto 47 das 9h às 17h, só de segunda a sexta.
# Se mudar no cron-job.org, mude aqui também (serve para repartir a cota do Gemini).
HORAS_17 = [3] + list(range(6, 23))
HORAS_47_UTEIS = list(range(9, 18))


GRANDES = {"brasil", "estados unidos", "eua", "china", "japao", "alemanha", "franca", "reino unido", "italia", "espanha",
           "zona do euro", "uniao europeia", "europa", "india", "russia", "ucrania", "israel", "ira", "arabia saudita", "canada",
           "mexico", "argentina", "coreia do sul", "taiwan", "global", "mundo", ""}


COMUNS = {"sobre", "apos", "entre", "contra", "durante", "meio", "visita", "anuncia", "anunciam", "afirma", "diz", "dizem",
          "aprova", "aprovam", "nesta", "neste", "ainda", "mais", "menos", "novo", "nova", "novos", "novas", "para",
          "pode", "deve", "devem", "segundo", "ano", "anos", "mes", "semana", "hoje", "taxa", "alta", "queda", "recua",
          "sobe", "cai", "mercado", "mercados", "governo", "presidente", "brasil", "estados", "unidos",
          "juros", "dolar", "bolsa", "bolsas", "acoes", "forte", "fecha", "fecham", "fechou", "semanal", "dados",
          "pressao", "pressionadas", "pressionados", "tecnologia", "investidores", "economia", "preco", "precos"}


def _chaves(t):
    """Palavras que identificam o fato (sem pontuação, sem palavras genéricas)."""
    t = re.sub(r"[^\w\s-]", " ", strip_accents((t or "").lower()))
    return {w for w in t.split() if len(w) >= 4 and w not in COMUNS and w not in GENERICAS}


def _vale_aprofundar(tavily, rel):
    """Esforço proporcional à relevância, dentro do teto diário do Tavily:
    8+ sempre (enquanto houver cota); 7 só se ainda sobrar mais de 60% da cota do dia,
    para não gastar de manhã o que as notícias mais importantes da tarde vão precisar."""
    if rel >= 8:
        return True
    if rel == 7 and tavily:
        return tavily.uso["hoje"] < tavily.teto_hoje * 0.4
    return False


def _parecidas(a, b):
    """Vale perguntar à IA se é o mesmo fato: 2 palavras-chave em comum, ou 1 palavra forte (6+ letras, ex.: petroleo)."""
    comum = a & b
    return len(comum) >= 2 or any(len(w) >= 6 for w in comum)


def fora_do_radar(d):
    """Teto da régua aplicado no código: fato de país fora das grandes economias/conflitos só passa com efeito global."""
    if d.get("regiao") != "mundo" or d.get("personalidade_relevante") or d.get("empresa"):
        return False
    pais = strip_accents((d.get("pais") or "").lower()).strip()
    return pais not in GRANDES and not d.get("efeito_global")


def ciclos_restantes_hoje(agora):
    """Ciclos agendados até a virada do dia UTC (21h em Brasília), contando o atual."""
    from datetime import timezone
    brt = timezone(timedelta(hours=-3))
    fim = (agora + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    n, t = 0, agora.astimezone(brt).replace(second=0, microsecond=0) + timedelta(minutes=1)
    fim = fim.astimezone(brt)
    while t < fim:
        if (t.minute == 17 and t.hour in HORAS_17) or \
           (t.minute == 47 and t.hour in HORAS_47_UTEIS and t.weekday() < 5):
            n += 1
        t += timedelta(minutes=1)
    return 1 + n


def ciclo():
    state = load_json("state.json", {})
    artigos = load_json("articles.json", [])
    por_id = {a["id"]: a for a in artigos}
    publicados_ciclo = []
    ai = Gemini(state)
    tavily = Tavily(state)
    if tavily.key and not state.get("tavily_validado"):  # teste único da chave (1 crédito)
        teste = tavily.buscar("Banco Central do Brasil Copom", max_resultados=1)
        state["tavily_validado"] = bool(teste)
        log("teste da chave do Tavily:", "OK" if teste else "FALHOU")
    log('chaves presentes:', {k: bool(os.environ.get(k)) for k in ('GEMINI_API_KEY', 'TAVILY_API_KEY', 'GROQ_API_KEY', 'TELEGRAM_BOT_TOKEN', 'CF_AI_TOKEN')})
    site_url = os.environ.get("SITE_URL", "")
    ed = state.setdefault("editorial", {})

    # 1. respostas do editor no Telegram
    editorial.informar_chat_id(state)
    editorial.boas_vindas(state)
    editorial.processar_respostas(ai, por_id, ed)

    # 2. coleta
    seen = state.setdefault("seen", {})
    novos, status = collect(seen)
    from datetime import timezone
    agora_b = now_utc().astimezone(timezone(timedelta(hours=-3)))
    janela = f"{agora_b.date().isoformat()}-{agora_b.hour}"
    if agora_b.hour in (8, 12, 19) and state.get("empresas_janela") != janela:
        state["empresas_janela"] = janela
        novos += collect_empresas(seen)
    prune_seen(seen)
    save_json("feeds_status.json", status)
    pool = {i["id"]: i for i in state.get("pool", [])}
    for i in novos:
        pool[i["id"]] = i
    limite = iso(now_utc() - timedelta(hours=POOL_HOURS))
    pool = {k: v for k, v in pool.items() if v["date"] >= limite}

    try:
        if not pool:
            raise AIUnavailable("nada novo")
        if ai.remaining() < RESERVA_COMENTARIOS + 3:
            raise AIUnavailable("cota do dia reservada")
        grupos = [g for g in cluster(list(pool.values())) if not _fechamento_fora_de_hora(g)]
        recentes = [{"id": a["id"], "titulo": a["pt"]["titulo"]} for a in artigos
                    if a["publicado_em"] >= iso(now_utc() - timedelta(hours=48))][:60]

        # 3. triagem
        def triar(gs):
            """Com o Gemini fora, o Groq gratuito só aceita ~8 mil tokens por minuto: divide em lotes menores."""
            if not ai.compacto("triagem"):
                try:
                    return triage(ai, gs, recentes)
                except AIUnavailable as e:
                    if not ai.compacto("triagem"):
                        raise
                    log("triagem grande demais para o Groq; dividindo em lotes:", str(e)[:80])
            out = {}
            for i in range(0, len(gs), 6):
                try:
                    out.update(triage(ai, gs[i:i + 6], recentes[:20]))
                except AIUnavailable as e:
                    if "JSON" not in str(e):
                        raise
                    log("lote da triagem com resposta inválida; segue com os demais:", str(e)[:80])
            return out

        dec = triar(grupos[:30])
        if len(grupos) > 30 and ai.remaining() > RESERVA_COMENTARIOS + 10:
            # fila grande: um segundo lote, para notícia importante não ficar esperando atrás de assunto menor
            try:
                dec.update(triar(grupos[30:60]))
            except AIUnavailable:
                raise
            except Exception as e:
                log("segundo lote da triagem falhou:", repr(e)[:120])
        for g in grupos[:60]:
            d = dec.get(g["cid"]) or {}
            if (d.get("relevancia") or 0) >= 7:
                log(f"  triagem: {d.get('decisao')} rel {d.get('relevancia')} — {g['itens'][0]['title'][:80]}")
        por_cid = {g["cid"]: g for g in grupos}
        for cid, d in dec.items():  # funde grupos que a IA apontou como o mesmo fato
            alvo = d.get("mesmo_fato_que")
            if alvo and alvo in por_cid and cid in por_cid and alvo != cid:
                por_cid[alvo]["itens"] += por_cid[cid]["itens"]
                por_cid[alvo]["publishers"] = sorted(set(por_cid[alvo]["publishers"]) | set(por_cid[cid]["publishers"]))
                por_cid[alvo]["tem_tier_a"] = por_cid[alvo]["tem_tier_a"] or por_cid[cid]["tem_tier_a"]
                del por_cid[cid]

        def retirar(g):
            for i in g["itens"]:
                pool.pop(i["id"], None)

        candidatos, atualizacoes = [], []
        for cid, g in por_cid.items():
            d = dec.get(cid)
            if not d:
                continue
            coberto = d.get("ja_coberto_por")
            if coberto and coberto in por_id:  # soma novas fontes à matéria existente
                a = por_id[coberto]
                urls = {f["url"] for f in a["fontes"]}
                novos_itens = [i for i in g["itens"] if i["link"] not in urls]
                for i in novos_itens:
                    if len(a["fontes"]) < 14:
                        a["fontes"].append({"nome": i["publisher"], "titulo": i["title"], "url": i["link"], "tipo": "noticia"})
                # desdobramento de matéria do dia e relevante: reescreve com os fatos novos (no máx. 2 por ciclo)
                # só no mesmo dia (horário de Brasília); no dia seguinte, fato novo vira matéria nova, ligada à anterior
                brt = timezone(timedelta(hours=-3))
                recente = parse_iso(a["publicado_em"]).astimezone(brt).date() == now_utc().astimezone(brt).date()
                if novos_itens and recente and (a.get("relevancia") or 0) >= 7 and a.get("formato") != "fechamento" \
                        and ATUALIZAR_PUBLICADAS and len(atualizacoes) < 2 and a["id"] not in {x[0]["id"] for x in atualizacoes}:
                    atualizacoes.append((a, novos_itens))
                retirar(g)
            elif d.get("decisao") == "descartar":
                retirar(g)
            elif not d.get("canal_impacto") and d.get("tema") != "geopolitica" and not d.get("personalidade_relevante"):
                retirar(g)  # sem canal de impacto econômico claro: fora da linha editorial
            elif fora_do_radar(d):
                retirar(g)  # fato interno de país pequeno, sem efeito fora dele
            elif _nota_de_cotacao(g, d):
                retirar(g)  # movimento de cotação do dia: vai para os panoramas de abertura/fechamento
            elif d.get("decisao") == "publicar" and ((d.get("relevancia") or 0) in (5, 6) or (
                    (d.get("relevancia") or 0) == 7 and d.get("regiao") == "mundo" and d.get("tema") != "mercados")):
                formatos.guardar_no_giro(state, g, d)  # menor relevância (ou mundo sem efeito claro no Brasil): vai para o giro do tema
                retirar(g)
            elif d.get("decisao") == "publicar" and (d.get("relevancia") or 0) >= 7:
                candidatos.append((d.get("relevancia", 0), cid, g, d))
        candidatos.sort(key=lambda x: (-x[0], -x[2].get("peso", 0)))  # empate de relevância: o assunto mais quente primeiro
        for a, novos_itens in atualizacoes:
            try:
                if atualizar(ai, a, novos_itens):
                    log("  atualizada com fatos novos:", a["pt"]["titulo"])
            except AIUnavailable:
                raise
            except Exception as e:
                log("  atualização falhou:", repr(e)[:160])

        # 4. checagem e redação
        # ritmo: divide a cota que sobrou pelos ciclos restantes do dia (UTC), para não esgotar cedo
        agora = now_utc()
        ciclos_restantes = ciclos_restantes_hoje(agora)
        teto_ciclo = max(5, (ai.remaining() - RESERVA_COMENTARIOS) // ciclos_restantes)
        inicio = ai.uso["chamadas"]
        fotos = carregar_fotos()
        rejeitados = state.setdefault("rejeitados", [])
        for _, cid, g, d in candidatos[:MAX_STORIES]:
            if ai.remaining() < RESERVA_COMENTARIOS + 4 or ai.uso["chamadas"] - inicio >= teto_ciclo:
                break  # o que ficar no "pool" é avaliado no próximo ciclo
            hora = now_utc().astimezone(timezone(timedelta(hours=-3))).hour
            if (hora >= 21 or hora < 8) and (d.get("relevancia") or 0) < 9:
                continue  # noite e madrugada: só fato muito relevante; a cota fica para a Abertura das 8h e para o dia
            if not ai.disponivel("redigir") or not ai.disponivel("revisar"):
                # só restou o Groq (modelos menores, material cortado): redação e revisão ficam fracas demais.
                # Melhor esperar: os candidatos continuam no pool para o próximo ciclo.
                log("  redação adiada: só o Groq disponível; candidatos aguardam o próximo ciclo")
                break
            try:
                titulo = g["itens"][0]["title"]
                log("checando:", titulo)
                # mesmo fato com título diferente (ex.: duas matérias sobre a ida do CEO da Nvidia ao Congresso)
                chave = _chaves(" ".join(i["title"] for i in g["itens"][:5]))
                lim36 = iso(now_utc() - timedelta(hours=36))
                parecidas = [o for o in reversed(artigos) if o["publicado_em"] >= lim36 and o.get("formato") != "fechamento"
                             and _parecidas(chave, _chaves(o["pt"]["titulo"] + " " + (o["pt"].get("linha_fina") or "")))]
                igual_id = mesmo_fato(ai, g, parecidas) if parecidas else None
                if igual_id:
                    igual = por_id.get(igual_id) or next(o for o in artigos if o["id"] == igual_id)
                    retirar(g)
                    log("  mesmo fato de:", igual["pt"]["titulo"])
                    hoje_brt = (now_utc() - timedelta(hours=3)).date()
                    if (parse_iso(igual["publicado_em"]) - timedelta(hours=3)).date() == hoje_brt and (igual.get("relevancia") or 0) >= 7:
                        try:
                            fundo = aprofundar(tavily, g) if _vale_aprofundar(tavily, igual.get("relevancia") or 0) else []
                            mais = [{"publisher": e["fonte"], "title": e["titulo"], "summary": e["texto"]} for e in fundo]
                            if ATUALIZAR_PUBLICADAS and atualizar(ai, igual, g["itens"] + mais):
                                log("  matéria atualizada com o material novo")
                        except AIUnavailable:
                            raise
                        except Exception as e:
                            log("  atualização falhou:", repr(e)[:120])
                    continue
                max_nivel = 2 if d.get("tipo") == "fato_simples" else 3
                if d.get("tipo") == "fato_simples" and g.get("tem_tier_a") and len(g["publishers"]) >= 3:
                    # economia de cota: fato simples (anúncio, dado, decisão formal) já trazido por agência ou fonte oficial
                    # e por 3+ veículos dispensa a etapa de verificação por IA; a revisão continua obrigatória
                    chk = {"veredito": "confirmado", "nivel": 0, "fato_central": titulo, "fatos_confirmados": [],
                           "pontos_nao_confirmados": [], "justificativa": "fato simples de agência/fonte oficial com 3+ veículos"}
                    fontes_busca = []
                    log("  checagem dispensada: fato simples de agência/fonte oficial com", len(g["publishers"]), "veículos")
                else:
                    chk, _, fontes_busca = verificar(ai, tavily, g, d, max_nivel)
                v = chk.get("veredito")
                publica = v in ("confirmado", "parcialmente_confirmado") or (
                    v in ("falso", "nao_confirmado") and d.get("tipo") == "boato_circulando" and len(g["publishers"]) >= 2)
                if not publica:
                    retirar(g)
                    rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": v, "fontes": g["publishers"]})
                    log("  não publicado:", v)
                    continue
                rel = d.get("relevancia") or 0
                extra = aprofundar(tavily, g, forte=rel >= 9) if _vale_aprofundar(tavily, rel) else []
                if not extra:  # sem Tavily (cota ou relevância): lê as páginas das fontes de graça
                    extra = ler_paginas(g)
                # material mínimo: sem texto completo e com resumos curtos, o redator acaba completando de memória
                tam = sum(len(i.get("summary") or "") for i in g["itens"][:8]) + sum(len(e.get("texto") or "") for e in extra)
                if not extra and tam < 1500:
                    chave = g["itens"][0]["id"]
                    tent = state.setdefault("ralos", {})
                    tent[chave] = tent.get(chave, 0) + 1
                    if tent[chave] >= 3:
                        retirar(g)
                        rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "material_insuficiente", "fontes": g["publishers"]})
                    log(f"  segurada: material insuficiente ({tam} caracteres, tentativa {tent[chave]}/3)")
                    continue
                texto = redigir(ai, g, d, chk, fotos, extra)
                if isinstance(texto, dict) and texto.get("completo") is not False:
                    texto = ampliar(ai, texto, rel)
                if isinstance(texto, dict) and texto.get("completo") is False:
                    chave = g["itens"][0]["id"]
                    tent = state.setdefault("incompletos", {})
                    tent[chave] = tent.get(chave, 0) + 1
                    if tent[chave] >= 3:
                        retirar(g)
                        rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "incompleto", "fontes": g["publishers"]})
                    log(f"  segurada (incompleta, tentativa {tent[chave]}/3): {str(texto.get('falta'))[:120]}")
                    continue
                retirar(g)
                # trava de coerência: o título redigido precisa falar do mesmo assunto das manchetes do grupo
                # (o texto completo das fontes pode trazer outro assunto; ex.: Treasuries virando "pacote fiscal")
                ch_grupo = _chaves(" ".join(i["title"] + " " + i.get("summary", "")[:200] for i in g["itens"][:6]))
                ch_texto = _chaves((texto.get("titulo_pt") or "") + " " + (texto.get("titulo_en") or "") + " " + (texto.get("linha_fina_pt") or ""))
                if not _parecidas(ch_grupo, ch_texto):
                    rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "assunto_trocado", "fontes": g["publishers"]})
                    log("  não publicado: texto redigido fala de outro assunto:", texto.get("titulo_pt"))
                    continue
                # revisor: confere o rascunho contra o material antes de publicar (erros grosseiros não vão ao ar)
                material = texto.pop("_material", None) or []
                decisao_rev, probs, texto = revisar(ai, material, chk, texto, d)
                revisoes = state.setdefault("revisoes", [])
                revisoes.append({"em": iso(now_utc()), "titulo": texto.get("titulo_pt") or titulo, "decisao": decisao_rev, "problemas": probs[:12]})
                del revisoes[:-300]
                if decisao_rev == "barrar":
                    rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "revisor", "fontes": g["publishers"], "problemas": probs[:6]})
                    log("  não publicado (revisor):", " | ".join(probs)[:300])
                    continue
                if decisao_rev == "corrigido":
                    log("  revisor corrigiu:", " | ".join(probs)[:300])
                corpo_pt = texto.get("corpo_pt") or []
                n_pal = len(" ".join(corpo_pt if isinstance(corpo_pt, list) else [str(corpo_pt)]).split())
                if n_pal < 70:  # nota de uma frase não informa: melhor não publicar
                    rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "rala", "fontes": g["publishers"]})
                    log(f"  não publicado: texto ralo ({n_pal} palavras no corpo)")
                    continue
                art = montar_artigo(g, d, chk, texto, fontes_busca, fotos)
                if art["id"] in por_id:
                    continue
                base = base_checagem(art)
                if base["tipo"] == "fonte_unica" and d.get("tipo") != "boato_circulando":
                    rejeitados.append({"em": iso(now_utc()), "titulo": titulo, "veredito": "fonte_unica", "fontes": g["publishers"]})
                    log("  não publicado: fonte única (sem confirmação independente nem oficial)")
                    continue
                limite = iso(now_utc() - timedelta(hours=36))
                igual = next((o for o in artigos if o["publicado_em"] >= limite and duplicado(art, o)), None)
                if igual:  # o mesmo fato já está no ar: soma as fontes, não publica de novo
                    urls = {f["url"] for f in igual["fontes"]}
                    for f in art["fontes"]:
                        if f["url"] not in urls and len(igual["fontes"]) < 14:
                            igual["fontes"].append(f)
                    log("  já publicado como:", igual["pt"]["titulo"])
                    continue
                artigos.append(art)
                publicados_ciclo.append(art)
                por_id[art["id"]] = art
                log("  publicado:", art["pt"]["titulo"])
                if d.get("sugerir_opiniao"):
                    editorial.pedir_opiniao(art, d.get("motivo", ""), ed, site_url)
            except AIUnavailable:
                raise
            except Exception as e:  # uma notícia com problema não derruba o ciclo
                log("  erro nesta notícia, pulando:", repr(e)[:200])
                continue
        state["rejeitados"] = rejeitados[-200:]
    except AIUnavailable as e:
        log("IA não usada neste ciclo:", e)

    # 5. mercado: faixa de cotações e fechamento do dia
    try:
        agora_brt = now_utc().astimezone(market.BRT)
        if market.hora_do_fechamento(state) and ai.remaining() > 2:
            art, pn = market.montar_fechamento(ai, artigos, state)
            if pn["itens"]:
                save_json("mercado.json", pn)
            if art and art["id"] not in por_id:
                artigos.append(art)
                publicados_ciclo.append(art)
                state["fechamento_dia"] = agora_brt.date().isoformat()
                log("publicado:", art["pt"]["titulo"])
        elif False:  # faixa de cotações desligada: não busca cotações intradiárias (o fechamento do dia continua)
            pn = market.painel()
            if pn["itens"]:
                save_json("mercado.json", pn)
        if ABERTURA_PELO_PIPELINE and formatos.hora_da_abertura(state) and ai.disponivel("redigir") and ai.disponivel("revisar"):
            art = formatos.montar_abertura(ai, artigos, state)
            if art and art["id"] not in por_id:
                artigos.append(art)
                publicados_ciclo.append(art)
                state["abertura_dia"] = agora_brt.date().isoformat()
                log("publicado:", art["pt"]["titulo"])
        if formatos.hora_do_giro(state) and ai.disponivel("redigir"):
            for art in formatos.montar_giros(ai, state):
                if art["id"] not in por_id:
                    artigos.append(art)
                    publicados_ciclo.append(art)
                    log("publicado:", art["pt"]["titulo"])
    except AIUnavailable as e:
        log("fechamento/abertura sem IA neste ciclo:", e)
    except Exception as e:
        log("mercado falhou neste ciclo:", repr(e)[:200])

    # 6. limpeza e gravação
    # reescrita manual de uma matéria fraca com o texto completo das fontes (REESCREVER="parte do endereço")
    reescrever = (os.environ.get("REESCREVER") or "").strip()
    if reescrever and ai is not None:
        alvo = next((a for a in artigos if reescrever in a["slug"]), None)
        if alvo:
            grupo = {"itens": [{"title": alvo["pt"]["titulo"], "link": f.get("url")} for f in alvo.get("fontes", [])[:6]]}
            consulta = (os.environ.get("REESCREVER_BUSCA") or "").strip() or None
            mais = [{"publisher": e["fonte"], "title": e["titulo"], "summary": e["texto"]} for e in aprofundar(tavily, grupo, consulta)]
            try:
                log("reescrita:", alvo["pt"]["titulo"], "->", atualizar(ai, alvo, mais, reescrever=True) if mais else "sem material")
            except Exception as e:
                log("reescrita falhou:", repr(e)[:120])

    # junção manual de duas matérias sobre o mesmo fato (JUNTAR="fica,sai", partes dos endereços)
    juntar = [x.strip() for x in (os.environ.get("JUNTAR") or "").split(",") if x.strip()]
    if len(juntar) == 2 and ai is not None:
        fica = next((a for a in artigos if juntar[0] in a["slug"]), None)
        sai = next((a for a in artigos if juntar[1] in a["slug"]), None)
        if fica and sai and fica is not sai:
            item = {"publisher": ", ".join(f.get("nome") or f.get("veiculo") or "" for f in sai.get("fontes", [])[:4]),
                    "title": sai["pt"]["titulo"], "summary": " ".join(sai["pt"].get("corpo") or [])}
            try:
                atualizar(ai, fica, [item])
            except Exception as e:
                log("junção: texto não reescrito:", repr(e)[:120])
            urls = {f["url"] for f in fica.get("fontes", [])}
            fica.setdefault("fontes", []).extend(f for f in sai.get("fontes", []) if f["url"] not in urls)
            artigos = [a for a in artigos if a is not sai]
            redir = load_json("redirecionamentos.json", {}) or {}
            redir[sai["slug"]] = fica["slug"]
            save_json("redirecionamentos.json", redir)
            log("junção:", sai["pt"]["titulo"], "->", fica["pt"]["titulo"])

    # página "Impacto no mercado (B3)" para as notícias grandes do dia (no máx. 2 por dia)
    try:
        b3.atualizar()  # carteiras da B3: no máx. 1x por semana
        forcar = (os.environ.get("IMPACTO_FORCAR") or "").strip()
        if forcar:
            for parte in [x.strip() for x in forcar.split(",") if x.strip()]:
                for a in artigos:
                    if parte in a["slug"]:
                        antigo = a.pop("impacto", None)
                        ok = impacto.gerar(ai, tavily, a, state, SISTEMA)
                        if not ok and antigo:
                            a["impacto"] = antigo
                        log("impacto (manual):", a["pt"]["titulo"], "->", ok)
                        break
        impacto.rodar(ai, tavily, artigos, state, SISTEMA)
    except AIUnavailable as e:
        log("impacto: IA indisponível:", str(e)[:120])
    except Exception as e:
        log("impacto falhou:", repr(e)[:160])

    corte = iso(now_utc() - timedelta(days=KEEP_DAYS))
    artigos = [a for a in artigos if a["publicado_em"] >= corte]
    state["pool"] = list(pool.values())
    state["incompletos"] = {k: v for k, v in state.get("incompletos", {}).items() if k in pool}
    state["ralos"] = {k: v for k, v in state.get("ralos", {}).items() if k in pool}
    state["ultimo_ciclo"] = iso(now_utc())
    save_json("state.json", state)
    save_json("articles.json", artigos)
    build(artigos)
    try:
        canal.preparar([a for a in publicados_ciclo if a in artigos], site_url)
    except Exception as e:  # o canal nunca derruba o ciclo
        log("canal falhou:", repr(e)[:200])
    log(f"site gerado com {len(artigos)} matérias; IA hoje: {ai.uso}; buscas Tavily: {tavily.uso} (teto hoje {tavily.teto_hoje})")


def _nota_de_cotacao(g, d):
    """Nota solta sobre o movimento de índices, dólar, juros futuros ou commodities no dia (ex.: "Bolsas asiáticas
    avançam", "Ibovespa futuro sobe", "Petróleo recua"). Esse assunto fica nos panoramas; só passa se for excepcional
    (relevância 9+)."""
    import re
    if (d.get("relevancia") or 0) >= 9:
        return False
    tit = (g["itens"][0].get("title") or "").lower()
    ativo = r"ibovespa|bolsas?\b|índices|wall street|nasdaq|s&p|dow jones|nikkei|hang seng|stoxx|d[óo]lar|c[âa]mbio|iene|" \
            r"\bdis?\b|juros futuros|taxas futuras|treasur|petr[óo]leo|brent|wti|min[ée]rio de ferro|ouro|bitcoin|\boil\b|stocks|shares|\byen\b|dollar|\bgold\b"
    mov = r"\b(sobe|sobem|cai|caem|recua|recuam|avan[çc]a|avan[çc]am|abre|abrem|fecha|fecham|opera|operam|oscila|" \
          r"oscilam|dispara|disparam|despenca|despencam|renova|renovam|ganha|perde|alta|queda|valoriza|desvaloriza|" \
          r"rises?|falls?|gains?|drops?|slips?|climbs?|jumps?|edges?|inch(es)?|eases?|dips?|steady|holds?|rebounds?|extends?|slides?|tumbles?|surges?|retreats?|rall(y|ies)|sinks?|soars?|plunges?|mixed)\b"
    if re.search(ativo, tit) and re.search(mov, tit):
        log("  fica para o panorama (cotação do dia):", tit[:90])
        return True
    return False


def _fechamento_fora_de_hora(g):
    """Notícia de fechamento de mercado (Ibovespa/dólar/bolsas fecham, encerram a semana) só vale no mesmo dia útil,
    a partir das 16h30 de Brasília. Fora disso é material velho republicado (ex.: fechamento de sexta saindo na segunda)."""
    import re
    tit = " ".join(i.get("title", "") for i in g["itens"]).lower()
    if not (re.search(r"\b(fecha|fecham|encerra|encerram|fechamento)\b", tit)
            and re.search(r"ibovespa|d[óo]lar|bolsa|b3|wall street|nasdaq|s&p|dow jones", tit)):
        return False
    brt = now_utc() - timedelta(hours=3)
    fora = brt.weekday() >= 5 or (brt.hour, brt.minute) < (16, 30)
    if fora:
        log("  descartado (fechamento fora do dia):", tit[:90])
    return fora


def mock():
    from .mockdata import exemplos
    artigos = exemplos()
    build(artigos)
    log(f"site de exemplo gerado com {len(artigos)} matérias em public/")


if __name__ == "__main__":
    if "--mock" in sys.argv:
        mock()
    elif "--build" in sys.argv:
        build(load_json("articles.json", []))
    else:
        ciclo()
