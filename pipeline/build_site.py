"""Gera o site estático (PT e EN) a partir de data/articles.json."""
import hashlib
import json
import re
from datetime import timedelta, timezone
import os
import random
import shutil
from html import escape

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .newsroom import TEMAS, tema_valido
from .related import afins, desdobramentos, duplicado
from .fontes import base_checagem
from .util import strip_accents, ROOT, iso, now_utc, parse_iso

OUT = ROOT / "public"

TXT = {
    "pt": dict(site="Chance", tagline="Checagem Apurada de Notícias, Contexto e Economia",
               method="Como funciona", footer="Chance — Checagem Apurada de Notícias, Contexto e Economia. Agregador com checagem: resume e confere notícias de outros veículos, sempre com as fontes. Não é reportagem própria.",
               updated="Atualizado em", filters="Filtros", search="Buscar (ex.: petróleo, Copom, China)", search_title="Buscar notícias", results_for="{n} matérias com “{q}”", result_one="1 matéria com “{q}”", no_results="Nenhuma matéria com “{q}”.", search_hint="Digite uma palavra, empresa (ex.: PETR4) ou assunto. Ou escolha um tema em alta:", search_all="Buscar em todas as matérias", all="Todos os temas",
               everywhere="Brasil e mundo", global_="Global", scope_label="Abrangência", companies="Empresas do Ibovespa", brazil="Brasil", world="Mundo", all_news="Tudo", factchecks="Checagens",
               commented="Com comentário", sources_n="fontes", editor_comment_short="comentário do editor",
               empty="As primeiras matérias aparecem após o próximo ciclo de atualização.", no_match="Nada encontrado com esses filtros.",
               v_confirmed="Confirmado", v_partial="Confirmado em parte", v_unconfirmed="Não confirmado", v_false="Falso",
               check_level="Checagem nível", published="Publicado", updated_short="atualizado", illustrative="Imagem ilustrativa, não retrata o fato",
               why="Por que importa", check_title="Checagem", check_explain="quanto maior o nível, mais fundo foi a verificação (fontes independentes, documento original e contexto histórico).",
               not_confirmed="O que não se confirmou:", editor_comment="Comentário do editor",
               editor_note="Opinião do editor, separada da notícia acima.", sources="Fontes",
               used_in_check="usada na checagem", aggregator_note="Resumo próprio do Chance a partir das fontes acima. Leia as matérias originais para a cobertura completa.",
               related="Leia também", read_also="Leia também", v_data="Dados de mercado", quotes_note="Cotações com atraso · fonte: Yahoo Finanças (não oficial)", close_table="Fechamento do dia", top_gainers="Maiores altas", top_losers="Maiores baixas", among_traded="entre as ações mais negociadas do Ibovespa", latest="Últimas", most_relevant="Mais relevantes", see_all="ver tudo", home="Início",
               b_official="Fonte oficial", b_outlets="veículos", b_agency="Agência", b_single="Fonte única", b_partial="Em parte",
               tip_official="Confirmado em fonte oficial ou primária (órgão público, banco central, documento original).",
               tip_outlets="Confirmado por {n} veículos independentes (veículos do mesmo grupo contam como um).",
               tip_agency="Informação de agência de notícias, sem segunda confirmação independente até agora.",
               tip_single="Só uma fonte até agora; trate com cautela.",
               tip_partial="O núcleo se confirmou, mas há detalhes sem confirmação.",
               tip_data="Números de mercado de fonte de dados, não de checagem jornalística.",
               basis="Base da checagem", official_src="Fonte oficial", independent="Veículos independentes",
               fech_title="Fechamento das bolsas", fech_when="todos os dias às 19h", op_title="Tabuleiro geopolítico", op_sub="visão do editor", op_when="todos os dias às 19h", op_last="leia a de hoje", op_byline="Visão do editor", op_evol="Desde a última coluna", op_scenarios="Cenários possíveis", op_if="Se:", op_then="Então:", op_brazil="Para o Brasil:", op_paths="O que o Brasil poderia fazer, na nossa visão", op_based="Fatos em que esta opinião se apoia", op_more="Outras colunas", op_draft="RASCUNHO — ainda não publicado. Esta página não aparece no site.", op_disclaimer="Texto de opinião do editor do Chance, separado do noticiário. Os cenários são condicionais — mostram para onde os fatos podem levar se as condições se mantiverem, não previsões. Não é recomendação de investimento (Resolução CVM 20) nem apoio a partido ou político.", op_about="Todos os dias às 18h30: o quadro geopolítico e da economia global, os cenários possíveis e como o Brasil se encaixa — na visão do Chance.", op_none="A primeira coluna sai em breve.", op_read="Ler a coluna", wa_follow="Siga o CHANCE NOTÍCIAS no WhatsApp", wa_cta="Receba as principais notícias do dia no WhatsApp, duas vezes por dia.", wa_btn="Seguir o canal", bolso="Seu bolso", bolso_about="Notícias de economia que mexem direto com o seu dinheiro: aposentadoria, impostos, crédito, preços e programas do governo.", known="O que sabemos", impact="Impacto no mercado (B3)", back_story="voltar à matéria", tend_favoravel="tende a ser favorável", tend_desfavoravel="tende a pressionar", tend_neutro="efeito neutro ou incerto", companies_in="Principais empresas do setor", per_source="Avaliação atribuída a:", own_reading="Leitura do mecanismo econômico feita pelo Chance a partir da notícia.", watch="O que acompanhar", sources_label="Fontes", impact_disclaimer="Conteúdo informativo, com avaliações por setor e em linguagem condicional. Os tickers apenas identificam as principais empresas de cada setor. Não é recomendação de compra, venda ou manutenção de ativos (Resolução CVM 20).", see_impact="Impacto no mercado (B3)", note_it="Para anotar", explain="Entenda", context="Em detalhe", open_q="O que ainda falta confirmar", earlier="Antes, sobre o mesmo assunto",
               corrections="Correções", contact="Contato", m_links="Links consultados", m_outlets="Veículos", m_origins="Origens independentes",
               m_primary="Fonte primária", m_found="localizada", m_not_found="não localizada", m_reproduced="Reproduzem agência", how_we_check="Entenda os critérios", see_company="ver tudo sobre"),
    "en": dict(site="Chance", tagline="Market news, checked: sources, context and economy",
               method="How it works", footer="Chance — Checagem Apurada de Notícias, Contexto e Economia (checked news, context and economy). A fact-checked aggregator: it summarizes and verifies other outlets' reporting, always crediting sources. It is not an original newsroom.",
               updated="Updated", filters="Filters", search="Search (e.g. oil, Fed, China)", search_title="Search news", results_for="{n} stories matching “{q}”", result_one="1 story matching “{q}”", no_results="No stories matching “{q}”.", search_hint="Type a word, company ticker (e.g. PETR4) or topic. Or pick a trending subject:", search_all="Search all stories", all="All topics",
               everywhere="Brazil & world", global_="Global", scope_label="Scope", companies="Ibovespa companies", brazil="Brazil", world="World", all_news="All", factchecks="Fact-checks",
               commented="With comment", sources_n="sources", editor_comment_short="editor's comment",
               empty="The first stories will appear after the next update cycle.", no_match="Nothing matches these filters.",
               v_confirmed="Confirmed", v_partial="Partly confirmed", v_unconfirmed="Unconfirmed", v_false="False",
               check_level="Check level", published="Published", updated_short="updated", illustrative="Illustrative image, does not depict the event",
               why="Why it matters", check_title="Verification", check_explain="the higher the level, the deeper the check (independent sources, original document and historical context).",
               not_confirmed="What could not be confirmed:", editor_comment="Editor's comment",
               editor_note="Editor's opinion, separate from the news above.", sources="Sources",
               used_in_check="used in verification", aggregator_note="Chance's own summary based on the sources above. Read the original reports for full coverage.",
               related="Related stories", read_also="Also read", v_data="Market data", quotes_note="Delayed quotes · source: Yahoo Finance (unofficial)", close_table="Closing figures", top_gainers="Top gainers", top_losers="Top losers", among_traded="among the most traded Ibovespa stocks", latest="Latest", most_relevant="Most relevant", see_all="see all", home="Home",
               b_official="Official source", b_outlets="outlets", b_agency="Wire service", b_single="Single source", b_partial="Partly",
               tip_official="Confirmed by an official or primary source (public body, central bank, original document).",
               tip_outlets="Confirmed by {n} independent outlets (outlets from the same group count as one).",
               tip_agency="Wire-service report, with no independent second confirmation so far.",
               tip_single="Only one source so far; treat with caution.",
               tip_partial="The core is confirmed, but some details are not.",
               tip_data="Market figures from a data provider, not a journalistic check.",
               basis="Verification basis", official_src="Official source", independent="Independent outlets",
               fech_title="Markets at the close", fech_when="every day at 7 p.m. (Brasília)", op_title="Geopolitical Chessboard", op_sub="editor's view", op_when="every day at 7 p.m. (Brasília)", op_last="read today's", op_byline="Editor's view", op_evol="Since the last column", op_scenarios="Possible scenarios", op_if="If:", op_then="Then:", op_brazil="For Brazil:", op_paths="What Brazil could do, in our view", op_based="Facts this opinion rests on", op_more="More columns", op_draft="DRAFT — not published yet. This page is not linked on the site.", op_disclaimer="Opinion piece by Chance's editor, separate from the news coverage. Scenarios are conditional — they show where the facts may lead if conditions hold, not forecasts. Not investment advice (CVM Resolution 20) nor support for any party or politician.", op_about="Every day at 6:30 p.m. (Brasília): the geopolitical and global-economy picture, possible scenarios and where Brazil fits — in Chance's view.", op_none="The first column is coming soon.", op_read="Read the column", wa_follow="Follow CHANCE NOTÍCIAS on WhatsApp (in Portuguese)", wa_cta="Get the day’s top stories on WhatsApp, twice a day (in Portuguese).", wa_btn="Follow the channel", bolso="Your money", bolso_about="Economic news that directly affects Brazilians’ personal finances.", known="What we know", impact="Market impact (B3)", back_story="back to the story", tend_favoravel="tends to be favorable", tend_desfavoravel="tends to weigh", tend_neutro="neutral or uncertain", companies_in="Main listed companies in the sector", per_source="Assessment attributed to:", own_reading="Chance's reading of the economic mechanism, based on the story.", watch="What to watch", sources_label="Sources", impact_disclaimer="Informational content, with sector-level assessments in conditional language. Tickers only identify the main companies in each sector. Not a recommendation to buy, sell or hold any asset (CVM Resolution 20).", see_impact="Market impact (B3)", note_it="Key details", explain="Explainer", context="In detail", open_q="Still to be confirmed", earlier="Earlier on this story",
               corrections="Corrections", contact="Contact", m_links="Links checked", m_outlets="Outlets", m_origins="Independent origins",
               m_primary="Primary source", m_found="found", m_not_found="not found", m_reproduced="Reproducing a wire", how_we_check="How we verify", see_company="all about"),
}

VERDE, LARANJA = "#1b4d2e", "#e8792b"   # faixas fixas da marca
COR_TEMA = {  # terceira faixa, uma cor por tema
    "economia": "#f2c230",     # amarelo
    "mercados": "#8fd16a",     # verde-claro (finanças)
    "politica": "#2f6fd6",     # azul
    "energia": "#d64545",      # vermelho
    "geopolitica": "#8a5cc7",  # roxo
    "empresas": "#9aa5b1",     # cinza
    "tecnologia": "#22b5c9",   # ciano
}
FUNDO = ("#1d2528", "#2c3639")  # fundo neutro: as cores ficam nas faixas


def _faixa(a, b, cor):
    return f'<polygon points="0,{a} {a},0 {b},0 0,{b}" fill="{cor}"/>'


ICONES = {  # formas simples em coordenadas 0-100
    "politica": '<path d="M20 78h60M26 70h48M30 40v30M42 40v30M58 40v30M70 40v30M22 40h56L50 22z"/>',
    "economia": '<circle cx="50" cy="50" r="26"/><path d="M50 34v32M58 40c-4-4-16-4-16 3s16 5 16 12-12 7-16 3"/>',
    "mercados": '<path d="M20 78h60M26 70V58M40 70V46M54 70V52M68 70V32M24 50l16-12 14 8 18-20"/>',
    "energia": '<path d="M50 20c14 18 22 30 22 40a22 22 0 0 1-44 0c0-10 8-22 22-40z"/>',
    "geopolitica": '<circle cx="50" cy="50" r="28"/><path d="M22 50h56M50 22c-12 14-12 42 0 56M50 22c12 14 12 42 0 56"/>',
    "empresas": '<path d="M24 78V40h20v38M44 78V26h32v52M20 78h60M52 36h4M64 36h4M52 48h4M64 48h4M52 60h4M64 60h4"/>',
    "tecnologia": '<rect x="30" y="30" width="40" height="40" rx="4"/><path d="M40 30v-8M50 30v-8M60 30v-8M40 70v8M50 70v8M60 70v8M30 40h-8M30 50h-8M30 60h-8M70 40h8M70 50h8M70 60h8"/>',
}


def capa_svg(a) -> str:
    c1, c2 = FUNDO
    rnd = random.Random(int(hashlib.md5(a["id"].encode()).hexdigest()[:8], 16))
    bolhas = "".join(
        f'<circle cx="{rnd.randint(250, 800)}" cy="{rnd.randint(0, 450)}" r="{rnd.randint(30, 160)}" fill="#fff" opacity="{rnd.uniform(.02, .06):.2f}"/>'
        for _ in range(6))
    nome_pt, nome_en = TEMAS.get(a["tema"], ("", ""))
    cor = COR_TEMA.get(a["tema"], "#9aa5b1")
    tags = "  ".join("#" + t for t in a.get("tags", [])[:3])
    faixas = _faixa(70, 100, VERDE) + _faixa(112, 142, LARANJA) + _faixa(154, 184, cor)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>
<rect width="800" height="450" fill="url(#g)"/>{bolhas}{faixas}
<g transform="translate(560 120) scale(2.1)" fill="none" stroke="{cor}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" opacity=".95">{ICONES.get(a["tema"], ICONES["economia"])}</g>
<text x="48" y="330" fill="#fff" font-family="Helvetica,Arial,sans-serif" font-size="44" font-weight="700">{escape(nome_pt)}<tspan font-size="22" opacity=".7" font-weight="400"> · {escape(nome_en)}</tspan></text>
<rect x="48" y="346" width="70" height="5" fill="{cor}"/>
<text x="48" y="388" fill="#fff" opacity=".75" font-family="Helvetica,Arial,sans-serif" font-size="22">{escape(tags)}</text>
<text x="752" y="414" text-anchor="end" fill="#fff" opacity=".8" font-family="Helvetica,Arial,sans-serif" font-size="22" font-weight="700">CHANCE<tspan fill="#e8792b">.</tspan></text>
</svg>'''


def faixa_svg(a) -> str:
    """Versão baixa (metade da altura) da capa, para a manchete e os blocos de tema."""
    c1, c2 = FUNDO
    rnd = random.Random(int(hashlib.md5(a["id"].encode()).hexdigest()[:8], 16))
    bolhas = "".join(
        f'<circle cx="{rnd.randint(300, 800)}" cy="{rnd.randint(0, 225)}" r="{rnd.randint(20, 90)}" fill="#fff" opacity="{rnd.uniform(.02, .06):.2f}"/>'
        for _ in range(5))
    nome_pt, nome_en = TEMAS.get(a["tema"], ("", ""))
    cor = COR_TEMA.get(a["tema"], "#9aa5b1")
    tags = "  ".join("#" + t for t in a.get("tags", [])[:3])
    faixas = _faixa(40, 58, VERDE) + _faixa(66, 84, LARANJA) + _faixa(92, 110, cor)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 225">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>
<rect width="800" height="225" fill="url(#g)"/>{bolhas}{faixas}
<g transform="translate(610 48) scale(1.3)" fill="none" stroke="{cor}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" opacity=".95">{ICONES.get(a["tema"], ICONES["economia"])}</g>
<text x="40" y="150" fill="#fff" font-family="Helvetica,Arial,sans-serif" font-size="34" font-weight="700">{escape(nome_pt)}<tspan font-size="18" opacity=".7" font-weight="400"> · {escape(nome_en)}</tspan></text>
<rect x="40" y="162" width="56" height="4" fill="{cor}"/>
<text x="40" y="196" fill="#fff" opacity=".75" font-family="Helvetica,Arial,sans-serif" font-size="17">{escape(tags)}</text>
<text x="770" y="205" text-anchor="end" fill="#fff" opacity=".8" font-family="Helvetica,Arial,sans-serif" font-size="16" font-weight="700">CHANCE<tspan fill="#e8792b">.</tspan></text>
</svg>'''


def _rss(artigos, lang, base):
    itens = []
    for a in artigos[:50]:
        L = a[lang]
        link = f"{base}{a['url'][lang]}"
        itens.append(f"<item><title>{escape(L['titulo'] or '')}</title><link>{escape(link)}</link>"
                     f"<guid>{escape(link)}</guid><description>{escape(L['linha_fina'] or '')}</description></item>")
    t = TXT[lang]
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{t["site"]}</title>'
            f'<link>{escape(base)}</link><description>{escape(t["tagline"])}</description>{"".join(itens)}</channel></rss>')


def montar_portal(artigos):
    """Destaques: os mais relevantes das últimas 24h; depois, últimas, ranking e blocos por tema."""
    from datetime import timedelta
    from .util import parse_iso
    agora = now_utc()
    unicos = []
    for a in artigos:  # artigos vêm do mais novo para o mais antigo
        if not any(duplicado(a, b) for b in unicos[-60:]):
            unicos.append(a)
    todas = artigos
    artigos = unicos
    recentes = [a for a in artigos if agora - parse_iso(a["publicado_em"]) <= timedelta(hours=24)] or artigos
    def peso(a):
        # relevância perde 1 ponto a cada 4 horas: notícia grande de ontem não fica presa na manchete o dia todo
        horas = (agora - parse_iso(a.get("atualizado_em") or a["publicado_em"])).total_seconds() / 3600
        return (a.get("relevancia") or 0) - horas / 4
    destaques = sorted(recentes, key=peso, reverse=True)[:4]
    ids = {a["id"] for a in destaques}
    ultimas = [a for a in artigos if a["id"] not in ids][:6]
    ids |= {a["id"] for a in ultimas}
    relevantes = [a for a in sorted(recentes or artigos, key=lambda a: (-(a.get("relevancia") or 0), a["publicado_em"]))
                  if a["id"] not in ids][:5]
    if len(relevantes) < 3:  # pouco material no dia: completa com mais antigas, ainda sem repetir
        relevantes += [a for a in sorted(artigos, key=lambda a: -(a.get("relevancia") or 0))
                       if a["id"] not in ids and a not in relevantes][:5 - len(relevantes)]
    por_tema = []
    for k in TEMAS:
        lista = [a for a in artigos if a["tema"] == k]
        if lista:
            por_tema.append((k, lista[:5]))
    empresas = [a for a in artigos if a.get("empresa")][:6]
    return dict(destaques=destaques, ultimas=ultimas, relevantes=relevantes, por_tema=por_tema, todas=todas, empresas=empresas)


MOSTRAR_COTACOES = False  # faixa de cotações no topo (desligada até haver fonte melhor)


def load_json_safe(nome):
    from .util import load_json
    try:
        return load_json(nome, [])
    except Exception:
        return []


CONTATO = "contato@chancenoticias.com.br"
EDITOR = "Glauco Ventin"

_STOP = set("a o e de da do das dos em no na nos nas para por com que se um uma ao à as os é foi será the of and to in on for".split())


def _texto(x):
    """Item de quadro às vezes vem como objeto ({"termo":..,"definicao":..}); vira texto corrido."""
    if isinstance(x, dict):
        v = [str(v) for v in x.values() if v]
        return ": ".join(v[:2]) + (" " + " ".join(v[2:]) if len(v) > 2 else "")
    return x if isinstance(x, str) else str(x or "")


def _tokens(t):
    t = _texto(t)
    return {w for w in re.findall(r"[a-z0-9]+", strip_accents((t or "").lower())) if len(w) > 2 and w not in _STOP}


def limpar_redundancia(a):
    """Quadros não repetem o corpo: tira itens que já estão no texto (vale também para matérias antigas)."""
    for lang in ("pt", "en"):
        L = a.get(lang) or {}
        corpo = _tokens(" ".join(L.get("corpo") or []) + " " + (L.get("linha_fina") or "") + " " + (L.get("titulo") or ""))
        def novo(x, limite=0.7):
            tk = _tokens(x)
            return tk and len(tk & corpo) / len(tk) < limite
        if a.get("formato") != "checagem":
            L["sabemos"] = []
        # "Para anotar": evento que já passou sai do quadro (o texto não pode falar no futuro de algo que já aconteceu)
        if L.get("anote"):
            agora = now_utc()
            brt_hoje = agora.astimezone(timezone(timedelta(hours=-3))).date()
            pub = parse_iso(a["publicado_em"]).astimezone(timezone(timedelta(hours=-3))).date()
            itens = []
            for x in L["anote"]:
                if isinstance(x, dict):
                    q = x.get("quando")
                    try:
                        from datetime import datetime as _dt
                        quando = _dt.fromisoformat(q.replace("Z", "+00:00")) if q else None
                        if quando and quando.tzinfo is None:
                            quando = quando.replace(tzinfo=timezone(timedelta(hours=-3)))
                        if quando and quando < agora:
                            continue
                    except Exception:
                        if pub != brt_hoje:  # data ilegível: só mantém no dia da matéria
                            continue
                    if x.get("texto"):
                        itens.append(x["texto"])
                elif pub == brt_hoje:  # formato antigo (texto solto, às vezes relativo): só no dia da matéria
                    itens.append(x)
            L["anote"] = itens
        for k in ("anote", "em_aberto", "entenda", "sabemos", "contexto"):
            if L.get(k):
                L[k] = [_texto(x) for x in L[k] if novo(x)]
        if L.get("por_que_importa") and not novo(L["por_que_importa"], 0.75):
            L["por_que_importa"] = None


def _token_cf(v):
    """Aceita só o token ou o código inteiro da Cloudflare colado na variável; devolve só o token (hexadecimal)."""
    m = re.search(r'"token"\s*:\s*"([0-9a-fA-F]{16,64})"', v or "") or re.fullmatch(r"\s*([0-9a-fA-F]{16,64})\s*", v or "")
    return m.group(1) if m else ""


def marco_coluna(iso):
    """Data e hora de Brasília em que a análise foi fechada (ex.: 01/01/27, 18h09)."""
    from datetime import datetime, timedelta
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")) - timedelta(hours=3)
    return {"pt": t.strftime("%d/%m/%y, %Hh%M"), "en": t.strftime("%b %d, %Y, %H:%M") + " (Brasília)"}


def build(artigos, max_home=80):
    site_url = os.environ.get("SITE_URL", "").rstrip("/") + "/"
    adsense = os.environ.get("ADSENSE_CLIENT", "")
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "materia").mkdir(parents=True)
    (OUT / "en" / "story").mkdir(parents=True)
    (OUT / "img" / "capas").mkdir(parents=True)
    shutil.copytree(ROOT / "static", OUT / "static")

    artigos = sorted(artigos, key=lambda a: a["publicado_em"], reverse=True)
    por_id = {a["id"]: a for a in artigos}
    for a in artigos:
        a["tema"] = tema_valido(a.get("tema"))
        # campos que o modelo reserva às vezes deixa vazios: uma matéria defeituosa não pode derrubar o site inteiro
        a["pt"] = a.get("pt") or {}
        a["en"] = a.get("en") or {}
        for l, o in (("pt", "en"), ("en", "pt")):
            L, O = a[l], a[o]
            L["titulo"] = L.get("titulo") or O.get("titulo") or ""
            L["linha_fina"] = L.get("linha_fina") or O.get("linha_fina") or ""
            if not L.get("corpo"):
                L["corpo"] = O.get("corpo") or []
        a["url"] = {"pt": f"materia/{a['slug']}.html", "en": f"en/story/{a['slug']}.html"}
        if a.get("foto"):
            a["capa"] = a["faixa"] = f"static/fotos/{a['foto']['arquivo']}"
        else:
            a["capa"] = f"img/capas/{a['id']}.svg"
            (OUT / a["capa"]).write_text(capa_svg(a), encoding="utf-8")
            a["faixa"] = f"img/capas/{a['id']}-b.svg"
            (OUT / a["faixa"]).write_text(faixa_svg(a), encoding="utf-8")

    for a in artigos:
        limpar_redundancia(a)
    correcoes = load_json_safe("correcoes.json")
    for a in artigos:
        a["base"] = base_checagem(a)
        a["correcoes"] = [c for c in correcoes if c.get("id") == a["id"]]

    og_site = "static/og/selo-site-p.png"
    for a in artigos:  # prévia de compartilhamento: selo pequeno (256px) — o WhatsApp mostra miniatura ao lado do título, não um cartão grande
        a["og"] = {l: f"static/og/selo-{a['tema']}-p.png" for l in ("pt", "en")}

    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    from .util import load_json
    mercado = load_json("mercado.json", {})
    for i in mercado.get("itens", []):
        i.pop("_raw", None)
    comum = dict(whatsapp="https://whatsapp.com/channel/0029Vb9gLr2CnA7xKuNqww3h", contato=CONTATO, editor=EDITOR, mostrar_cotacoes=MOSTRAR_COTACOES, site_url=site_url, og_site=og_site, mercado=mercado, temas=TEMAS, gerado_em=iso(now_utc()), build_id=now_utc().strftime("%Y%m%d%H%M"), adsense=adsense, cf_beacon=_token_cf(os.environ.get("CF_BEACON", "")))

    PARES = [("materia/", "en/story/"), ("opiniao/", "en/opinion/"), ("impacto/", "en/impact/"), ("brasil.html", "en/brazil.html"), ("index.html", "en/index.html")]

    def _limpa(d):  # endereço canônico: sem "index.html" no fim (evita / e /index.html como cópias)
        return site_url + (d[:-len("index.html")] if d.endswith("index.html") else d)

    def _par(dest):
        for pt, en in PARES:
            if dest.startswith(en) or dest == en:
                return dest.replace(en, pt, 1), dest
            if dest.startswith(pt) or dest == pt:
                return dest, dest.replace(pt, en, 1)
        return None

    def render(tpl, dest, lang, root, **kw):
        p = _par(dest)
        seo = {"canonical": _limpa(dest), "hreflang": {"pt-BR": _limpa(p[0]), "en": _limpa(p[1])} if p and not dest.startswith("rascunho/") else None}
        html = env.get_template(tpl).render(t=TXT[lang], lang=lang, root=root, seo=seo, **comum, **kw)
        (OUT / dest).parent.mkdir(parents=True, exist_ok=True)
        (OUT / dest).write_text(html, encoding="utf-8")

    # matérias juntadas/retiradas: o endereço antigo leva à matéria que ficou (links já compartilhados não quebram)
    for velho, novo in (load_json("redirecionamentos.json", {}) or {}).items():
        for dest, alvo in ((f"materia/{velho}.html", f"{novo}.html"), (f"en/story/{velho}.html", f"{novo}.html")):
            (OUT / dest).parent.mkdir(parents=True, exist_ok=True)
            (OUT / dest).write_text(f'<!DOCTYPE html><meta charset="utf-8"><meta name="robots" content="noindex">'
                                    f'<meta http-equiv="refresh" content="0; url={alvo}"><link rel="canonical" href="{alvo}">'
                                    f'<a href="{alvo}">Esta matéria foi incorporada a outra. Abrir.</a>', encoding="utf-8")

    # Fechamento das bolsas: endereço fixo que sempre abre o panorama mais recente (para divulgar e salvar)
    fechs = sorted((a for a in artigos if a.get("formato") == "fechamento"), key=lambda a: a["publicado_em"], reverse=True)
    comum["fechamento"] = fechs[0] if fechs else None
    if fechs:
        for dest, alvo in (("fechamento/index.html", "../" + fechs[0]["url"]["pt"]),
                           ("en/market-close/index.html", "../../" + fechs[0]["url"]["en"])):
            (OUT / dest).parent.mkdir(parents=True, exist_ok=True)
            (OUT / dest).write_text(f'<!DOCTYPE html><meta charset="utf-8"><meta name="robots" content="noindex">'
                                    f'<meta http-equiv="refresh" content="0; url={alvo}"><link rel="canonical" href="{site_url}{alvo.lstrip("./")}">'
                                    f'<a href="{alvo}">Fechamento das bolsas: abrir o mais recente.</a>', encoding="utf-8")

    # Opinião do Chance (coluna diária das 18h): data/colunas.json; rascunhos só em rascunho/ (noindex, sem link)
    colunas = sorted(load_json("colunas.json", []) or [], key=lambda c: c.get("publicado_em", ""), reverse=True)
    for c in colunas:
        c["url"] = {"pt": f"opiniao/{c['slug']}.html", "en": f"en/opinion/{c['slug']}.html"}
        c.setdefault("data", c.get("publicado_em", "")[:10])
    publicadas = [c for c in colunas if c.get("status") == "publicada"]
    for c in colunas:
        if c.get("status") == "publicada":
            outras = [o for o in publicadas if o is not c][:5]
            c["marco"] = marco_coluna(c["publicado_em"])
            render("opiniao.html", c["url"]["pt"], "pt", "../", c=c, outras=outras, rascunho=False)
            render("opiniao.html", c["url"]["en"], "en", "../../", c=c, outras=outras, rascunho=False)
        else:
            render("opiniao.html", f"rascunho/{c['slug']}.html", "pt", "../", c=c, outras=[], rascunho=True)
            render("opiniao.html", f"rascunho/en-{c['slug']}.html", "en", "../", c=c, outras=[], rascunho=True)
    render("opinioes.html", "opiniao/index.html", "pt", "../", colunas=publicadas)
    render("opinioes.html", "en/opinion/index.html", "en", "../../", colunas=publicadas)
    render("links.html", "links.html", "pt", "", colunas=publicadas)  # link da bio do Instagram
    render("comentarios.html", "comentarios.html", "pt", "")  # política de comentários das redes
    comum["coluna"] = publicadas[0] if publicadas else None

    # resumo para o canal do WhatsApp: as mais relevantes das últimas 12 h, pronto para copiar (whatsapp.html, noindex)
    from datetime import timedelta
    agora = now_utc()
    corte = iso(agora - timedelta(hours=12))
    fora = ("fechamento", "abertura", "giro")
    cand = [a for a in artigos if a["publicado_em"] >= corte and a.get("formato") not in fora and (a.get("relevancia") or 0) >= 7]
    if len(cand) < 3:  # pouco volume: amplia para 24 h e relevância 6, para o resumo não sair vazio ou magro
        corte24 = iso(agora - timedelta(hours=24))
        cand = [a for a in artigos if a["publicado_em"] >= corte24 and a.get("formato") not in fora and (a.get("relevancia") or 0) >= 6]
    cand = sorted(cand, key=lambda a: (-(a.get("relevancia") or 0), a["publicado_em"]))[:6]
    brt = agora - timedelta(hours=3)
    turno = "manhã" if brt.hour < 12 else ("tarde" if brt.hour < 18 else "noite")
    ICONE = {"mercados": "📈", "economia": "💼", "politica": "🏛️", "geopolitica": "🌍"}
    linhas = [f"*CHANCE NOTÍCIAS* · {turno}, {brt.strftime('%d/%m')}", ""]
    for a in cand[:5]:
        curto = a["slug"].rsplit("-", 1)[-1]
        linhas += [f"{ICONE.get(a['tema'], '▪️')} *{a['pt']['titulo']}*", f"chancenoticias.com.br/n/{curto}", ""]
    linhas += ["Todas as notícias: chancenoticias.com.br"]
    if not cand:
        linhas = ["(Sem destaques novos agora. Não publique este resumo; tente mais tarde.)"]
    render("whatsapp.html", "whatsapp.html", "pt", "", resumo="\n".join(linhas), n=min(len(cand), 5))

    for a in artigos[:400]:
        curto = a["slug"].rsplit("-", 1)[-1]
        destino = site_url + a["url"]["pt"]
        d = OUT / "n" / curto
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(f'<!DOCTYPE html><meta charset="utf-8"><title>{a["pt"]["titulo"]}</title><link rel="canonical" href="{destino}"><meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url={destino}"><a href="{destino}">{a["pt"]["titulo"]}</a>', encoding="utf-8")

    bolso = [a for a in artigos if a.get("seu_bolso")][:60]
    render("bolso.html", "seu-bolso.html", "pt", "", lista=bolso)

    portal = montar_portal(artigos[:max_home])
    render("index.html", "index.html", "pt", "", escopo="global", **portal)
    render("index.html", "en/index.html", "en", "../", escopo="global", **portal)
    # versão só Brasil (mesmo layout, apenas matérias com regiao == "brasil")
    portal_br = montar_portal([a for a in artigos if a.get("regiao") == "brasil"][:max_home])
    render("index.html", "brasil.html", "pt", "", escopo="brasil", **portal_br)
    render("index.html", "en/brazil.html", "en", "../", escopo="brasil", **portal_br)
    # busca: índice leve de TODAS as matérias + página de busca
    from collections import Counter
    idx = [{"u": a["url"], "t": {l: a[l]["titulo"] for l in ("pt", "en")}, "l": {l: a[l].get("linha_fina") or "" for l in ("pt", "en")},
            "c": {l: (a.get("chapeu") or {}).get(l) or TEMAS.get(a.get("tema"), ("", ""))[0 if l == "pt" else 1] for l in ("pt", "en")},
            "d": a["publicado_em"],
            "k": " ".join(a.get("tags", []) + a.get("entidades", []) + [a.get("empresa") or ""]).replace("-", " ")}
           for a in artigos]
    (OUT / "busca.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    veiculos = {"reuters", "bloomberg", "ap", "afp", "associated press", "cnn", "bbc", "g1", "folha", "valor", "infomoney", "estadão", "agência brasil"}
    # assuntos em alta: últimos 3 dias; se der menos de 6, amplia para 5 dias
    for dias in (3, 5):
        limite = now_utc() - timedelta(days=dias)
        cont = Counter(e for a in artigos if parse_iso(a["publicado_em"]) >= limite for e in a.get("entidades", [])[:4])
        sugestoes = [e for e, n in cont.most_common(20) if n >= 2 and e.lower() not in veiculos][:10]
        if len(sugestoes) >= 6:
            break
    render("busca.html", "busca.html", "pt", "", sugestoes=sugestoes)
    render("busca.html", "en/search.html", "en", "../", sugestoes=sugestoes)

    todas_corr = sorted(({**c, "a": por_id[c["id"]]} for c in correcoes if c.get("id") in por_id), key=lambda c: c.get("em", ""), reverse=True)
    render("about.html", "sobre.html", "pt", "", correcoes=todas_corr)
    render("about.html", "en/about.html", "en", "../", correcoes=todas_corr)
    render("correcoes.html", "correcoes.html", "pt", "", correcoes=todas_corr)
    render("correcoes.html", "en/corrections.html", "en", "../", correcoes=todas_corr)
    for a in artigos:
        if a.get("impacto"):
            render("impacto.html", f"impacto/{a['slug']}.html", "pt", "../", a=a)
            render("impacto.html", f"en/impact/{a['slug']}.html", "en", "../../", a=a)
        antes = desdobramentos(a, artigos)
        rel = [por_id[i] for i in afins(a, artigos) if por_id[i] not in antes]
        if len(rel) < 4:  # completa com as mais recentes e relevantes do mesmo tema (ninguém fica sem próxima leitura)
            for o in artigos:
                if len(rel) >= 4:
                    break
                if o is not a and o not in rel and o not in antes and o["tema"] == a["tema"] and (o.get("relevancia") or 0) >= 7 and o.get("formato") not in ("fechamento", "abertura", "giro"):
                    rel.append(o)
        # chamada no meio do texto: só com ligação real (mesmo desdobramento, ou entidade/etiqueta específica em comum)
        GEN = {"economia", "mercados", "brasil", "eua", "politica", "geopolitica", "china", "juros"}
        def liga(o):
            ent = set(a.get("entidades") or []) & set(o.get("entidades") or []) - {"Brasil", "Estados Unidos", "EUA", "China"}
            tag = (set(a.get("tags") or []) & set(o.get("tags") or [])) - GEN
            return bool(ent) or len(tag) >= 2
        meio = antes[0] if antes else next((o for o in rel if liga(o)), None)
        render("article.html", a["url"]["pt"], "pt", "../", a=a, afins=rel, antes=antes, meio=meio)
        render("article.html", a["url"]["en"], "en", "../../", a=a, afins=rel, antes=antes, meio=meio)

    (OUT / "feed.xml").write_text(_rss(artigos, "pt", site_url), encoding="utf-8")
    (OUT / "en" / "feed.xml").write_text(_rss(artigos, "en", site_url), encoding="utf-8")
    lastmod = {site_url + a["url"][l]: (a.get("atualizado_em") or a["publicado_em"]) for a in artigos for l in ("pt", "en")}
    urls = [site_url, site_url + "en/", site_url + "brasil.html", site_url + "en/brazil.html"] + [site_url + a["url"][l] for a in artigos for l in ("pt", "en") if not (l == "en" and a.get("seu_bolso"))] + [site_url + "seu-bolso.html"] + [site_url + c["url"][l] for c in publicadas for l in ("pt", "en")]
    (OUT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                     + "".join(f"<url><loc>{escape(u)}</loc>{('<lastmod>' + lastmod[u] + '</lastmod>') if u in lastmod else ''}</url>" for u in urls) + "</urlset>", encoding="utf-8")
    # sitemap de notícias (Google News): só as matérias das últimas 48 horas
    lim48 = iso(now_utc() - timedelta(hours=48))
    itens_news = []
    for a in artigos:
        if a["publicado_em"] < lim48:
            continue
        for l, idioma in (("pt", "pt"), ("en", "en")):
            if l == "en" and a.get("seu_bolso"):
                continue
            itens_news.append(f"<url><loc>{escape(site_url + a['url'][l])}</loc><news:news><news:publication><news:name>Chance</news:name>"
                              f"<news:language>{idioma}</news:language></news:publication><news:publication_date>{a['publicado_em']}</news:publication_date>"
                              f"<news:title>{escape(a[l]['titulo'])}</news:title></news:news></url>")
    (OUT / "sitemap-news.xml").write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                                          'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' + "".join(itens_news) + "</urlset>", encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site_url}sitemap.xml\nSitemap: {site_url}sitemap-news.xml\n", encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    for a in artigos:  # não persistir campos calculados
        a.pop("url", None)
        a.pop("capa", None)
        a.pop("faixa", None)
        a.pop("og", None)
        a.pop("base", None)
        a.pop("correcoes", None)
