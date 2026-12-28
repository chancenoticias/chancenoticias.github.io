"""Triagem, checagem em até 3 níveis e redação das matérias (PT/EN)."""
import json
import os
import re
from datetime import timedelta

from .search import google_news
from .collect import load_empresas
from .fontes import grupo, via_agencia
from .util import iso, log, now_utc, slugify
from .ai import AIUnavailable

TEMAS = {
    "politica": ("Política", "Politics"),
    "economia": ("Economia", "Economy"),
    "mercados": ("Finanças e mercados", "Finance & markets"),
    "geopolitica": ("Geopolítica", "Geopolitics"),
}
# assuntos que entram em Economia (empresas, energia, commodities, tecnologia com efeito econômico)
TEMA_ALIAS = {"empresas": "economia", "energia": "economia", "commodities": "economia", "tecnologia": "economia"}


def tema_valido(t):
    t = TEMA_ALIAS.get(t, t)
    return t if t in TEMAS else "economia"

SISTEMA = """Você é o editor-chefe de um agregador de notícias com checagem, chamado Chance (Checagem Apurada de Notícias, Contexto e Economia), com foco em mercado.
Princípios inegociáveis:
- Não somos reportagem própria: resumimos, cruzamos e creditamos as fontes.
- Isenção política total: sem adjetivos de valor, sem atribuir intenções, mesma régua para governo e oposição, para qualquer país ou partido.
- Nunca invente fatos, números, datas, citações ou fontes. Na dúvida, declare que não foi confirmado.
- ORIGEM DE CADA DADO: todo número, data, comparação (ex.: "ano anterior"), percentual, nome, cargo, causa ou avaliação no texto tem de estar no material das matérias envolvidas, ou ser fato verificável que as próprias fontes dão como base (ex.: a composição de um índice citada nelas). É PROIBIDO completar com o que você "lembra", estimar, calcular comparações que as fontes não fazem ou atribuir motivos ("reflete a saúde das empresas") que ninguém nas fontes afirmou. Se um dado útil não está no material, ele fica de fora; se a fonte usa um critério que limita a leitura (período, amostra), diga o critério.
- Conceitos explicados ("entenda") têm de estar corretos: na dúvida sobre uma definição técnica, não explique.
- Declaração, promessa ou intenção é atribuída a quem falou, inclusive no título ("Lula diz que...", "Fed sinaliza..."); nunca a transforme em fato consumado nem em ação do governo.
- Fidelidade aos detalhes: não troque "não vai concorrer em 2028" por "deixa o cargo em 2028", nem "busca" por "fez".
- Nunca copie frases das fontes; escreva com palavras próprias. Citação literal só se indispensável, com menos de 15 palavras, entre aspas e atribuída.
- Foco: política, economia e finanças do Brasil e do mundo, quando tiverem efeito direto ou indireto na economia.
- Não somos analistas credenciados (Resolução CVM 20): nunca dê preço-alvo, preço justo, valuation, nem diga se uma ação está barata/cara ou se vale comprar, vender ou manter.
Responda sempre apenas com JSON válido, sem texto fora dele."""
try:  # fatos de referência e lições da auditoria, mantidos pelo editor em config/referencia.md
    SISTEMA += "\n\n" + open(os.path.join(os.path.dirname(__file__), "..", "config", "referencia.md"), encoding="utf-8").read()
except OSError:
    pass


# ---------------------------------------------------------------- triagem
def triage(ai, clusters, recentes, max_clusters=30):
    lote = []
    for c in clusters[:max_clusters]:
        lote.append({
            "cid": c["cid"],
            "fontes": c["publishers"],
            "tem_fonte_oficial_ou_agencia": c["tem_tier_a"],
            "manchetes": [i["title"] for i in c["itens"][:5]],
            "resumo": c["itens"][0]["summary"][:300],
        })
    prompt = f"""Faça a triagem destes grupos de notícias recém-publicadas (cada grupo já reúne matérias parecidas).

Já publicadas nas últimas 48h (para evitar repetição):
{json.dumps(recentes, ensure_ascii=False)}

Grupos:
{json.dumps(lote, ensure_ascii=False)}

Para CADA grupo devolva um objeto com:
- cid
- decisao: "publicar" (relevante e pronto para checagem), "aguardar" (relevante, mas cedo demais ou com uma fonte só pouco confiável; reavaliar no próximo ciclo) ou "descartar"
- relevancia: 0 a 10, pela régua abaixo (use a escala inteira; a maioria dos grupos NÃO merece 7 ou mais)
- canal_impacto: por onde o fato afeta a economia ou os mercados: "juros", "cambio", "fiscal", "inflacao", "commodities",
  "acoes_empresa", "cadeia_global", "regulacao", "institucional" (decisão de Poderes com efeito econômico/jurídico relevante) ou null se não houver canal claro
- tema: um de {list(TEMAS)} (empresas, energia, commodities e tecnologia com efeito econômico entram em "economia")
- regiao: "brasil" ou "mundo"
- pais: país principal do fato, nome em português (ex.: "Brasil", "Estados Unidos", "Quênia", "Romênia"); "global" se não for de um país
- efeito_global: true se o fato de outro país mexe com mercados fora dele (petróleo, rotas, grande empresa global, banco central grande); senão false
- tipo: "fato_simples" (anúncio oficial, dado divulgado, decisão formal), "afirmacao_polemica" (declaração, acusação, número contestado, tema com histórico complexo) ou "boato_circulando" (alegação viral sem base clara)
- mesmo_fato_que: cid de outro grupo desta lista que trate do MESMO fato específico (inclusive em outra língua) ou null. Seja rigoroso: dois fatos diferentes citados na mesma manchete-resumo não são o mesmo fato
- ja_coberto_por: id de matéria já publicada sobre o mesmo fato, ou null
- personalidade_relevante: true se o fato central for morte, doença grave, aposentadoria, renúncia, prisão ou sucessão de figura
  de grande peso em mercados, economia ou política (ex.: Warren Buffett, presidente de banco central, CEO de empresa gigante,
  chefe de Estado de grande economia, ministro da Fazenda); false nos demais casos
- empresa: ticker na B3 (de qualquer companhia listada, ex.: PETR4, BBSE3, MOVI3) se o fato central for evento corporativo
  relevante dessa empresa — resultado trimestral, fato relevante, aquisição, fusão, joint venture, venda de ativos, dividendos
  ou JCP extraordinários, recompra, troca de CEO/presidente, grande contrato ou investimento; null para rotina (assembleia,
  agenda, recomendação de analista, cotação do dia) ou empresa sem ações na B3. O código será conferido na lista oficial da B3
- sugerir_opiniao: true só se o tema for relevante, gerar debate legítimo e um comentário sóbrio do editor agregar valor
- consulta_busca: 3 a 8 palavras-chave para buscar o MESMO fato em outros veículos, na língua da notícia
- consulta_busca_en: a mesma consulta em inglês (ou null se o fato for só do Brasil)
- motivo: até 15 palavras

Valorize notícias de mercado: fechamento e movimentos relevantes do Ibovespa, dólar, juros futuros, Wall Street, petróleo,
resultados e fatos relevantes de empresas grandes, decisões de bancos centrais. Para essas, use tema "mercados".

Régua de relevância (âncoras):
- 9-10: decisão de juros (Copom, Fed, BCE, BoJ), dado macro que move Ibovespa ou dólar, crise ou choque global, medida fiscal de grande porte no Brasil.
- 7-8: decisão de governo, Congresso ou STF com efeito fiscal ou econômico concreto; resultado ou fato relevante de empresa grande;
  conflito ou sanção com efeito em petróleo, rotas comerciais ou cadeias globais; movimento forte de mercado com causa identificada.
- 5-6: fato político relevante sem efeito econômico claro e imediato; declarações de autoridades de primeiro escalão sem medida concreta.
- 0-4: fato interno de outro país sem efeito fora dele; iniciativa estadual, municipal ou regional sem efeito nacional;
  reação ou crítica de entidade, ONG ou grupo de interesse; relatório setorial de nicho; pane, curiosidade ou disputa pontual.
Tetos obrigatórios:
- Fato interno de outro país (mercado imobiliário local, eleição em país pequeno, política doméstica) sem efeito em juros, câmbio,
  commodities ou mercados globais: no máximo 4. Eleições e governos de EUA, China e grandes economias da Europa podem passar disso.
- Sem canal_impacto (null): no máximo 5, exceto geopolítica de grande porte (guerra, ataque, ruptura diplomática entre potências).
Empresas do Ibovespa: se "empresa" não for null, use tema "mercados", regiao "brasil", canal_impacto "acoes_empresa" e relevância mínima 7.
Personalidades: se personalidade_relevante for true, relevância mínima 7, mesmo sem efeito direto nos mercados
(a importância da pessoa para o mercado já justifica a notícia). Use tema "mercados" para investidores e executivos de mercado.
Prioridade ao Brasil: na dúvida entre notas, dê a maior ao fato brasileiro ou ao que afeta ativos brasileiros (Ibovespa, dólar/real, DI, Petrobras, Vale, bancos).
Descarte: esportes, celebridades, crimes sem efeito econômico, colunas de opinião, publicidade, blogs ao vivo, horóscopo, conteúdo patrocinado, e relevância abaixo de 6.
Devolva {{"grupos": [ ... ]}}."""
    resp, _ = ai.ask(prompt, system=SISTEMA, tarefa="triagem")
    out = {g["cid"]: g for g in resp.get("grupos", []) if isinstance(g, dict) and "cid" in g}
    return out


# ---------------------------------------------------------------- checagem
NIVEIS = {
    1: "Nível 1 — o fato central está confirmado por fontes independentes e confiáveis (agências, grandes veículos, órgãos oficiais)?",
    2: "Nível 2 — com os resultados de busca abaixo, o documento, dado, comunicado ou declaração ORIGINAL confirma o que está sendo noticiado?",
    3: "Nível 3 — com os resultados abaixo sobre contexto e histórico (origem antiga, versões anteriores, distorções conhecidas), o fato se sustenta?",
}


def verificar(ai, tavily, cluster, decisao, max_nivel):
    """Retorna (resultado_final, historico, resultados_de_busca_usados)."""
    itens = [{"fonte": i["publisher"], "titulo": i["title"], "resumo": i["summary"][:300]} for i in cluster["itens"][:6]]
    lang = cluster["itens"][0].get("lang", "pt")
    consulta = decisao.get("consulta_busca") or cluster["itens"][0]["title"]
    historico, usados = [], []
    resultado = None
    for nivel in range(1, max_nivel + 1):
        if nivel == 1:
            busca = google_news(consulta, lang)
            if lang == "pt" and decisao.get("consulta_busca_en"):
                busca += google_news(decisao["consulta_busca_en"], "en")[:6]
        else:
            if not tavily.disponivel():
                log("  busca de aprofundamento indisponível hoje (cota do Tavily)")
                break
            q = (resultado or {}).get("proxima_consulta") or consulta
            busca = tavily.buscar(q) or []
        usados.extend(busca)
        prompt = f"""{NIVEIS[nivel]}
Data de hoje (UTC): {iso(now_utc())}.

Notícia a checar (como apareceu nos veículos monitorados):
{json.dumps(itens, ensure_ascii=False)}

Resultados de busca deste nível:
{json.dumps(busca, ensure_ascii=False)}

Achados dos níveis anteriores:
{json.dumps(historico, ensure_ascii=False)}

Critérios:
- "confirmado": o fato central aparece em pelo menos 2 fontes independentes e confiáveis, ou numa fonte oficial/primária.
  Atenção: veículos que reproduzem o mesmo despacho de agência NÃO são independentes; e fonte oficial confirma que houve o anúncio/dado,
  não que o efeito prometido (economia, arrecadação, resultado) já aconteceu — isso vai em pontos_nao_confirmados.
- "parcialmente_confirmado": o núcleo se confirma, mas detalhes não.
- "falso": há evidência clara em contrário.
- "precisa_aprofundar": depende de documento original ou de contexto histórico que ainda não apareceu.
- "nao_confirmado": não há base suficiente.
- DATAS: confira a data de cada resultado de busca. Anúncio de outro ano ou de outra ocasião (ex.: proventos do ano
  anterior, resultado de outro trimestre, decisão de outra reunião) NÃO confirma nem contradiz este fato — não é
  divergência. No máximo vira contexto, com a data dele.
Use só o que está acima; não presuma nada.

Devolva JSON:
{{"veredito": "...",
  "fato_central": "uma frase neutra",
  "fatos_confirmados": ["..."],
  "pontos_nao_confirmados": ["..."],
  "distorcoes_encontradas": ["..."],
  "origem_unica": true se todo o material parece vir de UMA só apuração (mesmo despacho de agência ou um veículo citado pelos demais), senão false,
  "origem": "quem apurou originalmente, se identificável, ou null",
  "evidencias": [{{"descricao": "...", "fonte": "...", "url": "copie EXATAMENTE uma url dos resultados acima, ou vazio"}}],
  "proxima_consulta": "consulta curta (3 a 8 palavras) para o próximo nível buscar o documento original ou o contexto, ou null"}}"""
        resp, _ = ai.ask(prompt, system=SISTEMA, tarefa="verificar")
        resp["nivel"] = nivel
        historico.append(resp)
        resultado = resp
        log(f"  checagem nível {nivel}: {resp.get('veredito')}")
        if resp.get("veredito") != "precisa_aprofundar":
            break
    if resultado and resultado.get("veredito") == "precisa_aprofundar":
        resultado["veredito"] = "nao_confirmado"
    return resultado, historico, usados


# ---------------------------------------------------------------- redação
def _hoje_brasilia():
    from datetime import timezone, timedelta as _td
    return now_utc().astimezone(timezone(_td(hours=-3))).strftime("%d/%m/%Y, %H:%M")


def _fusos():
    """Diferença de horário de várias praças para Brasília, calculada agora (considera horário de verão de lá)."""
    from zoneinfo import ZoneInfo
    agora = now_utc()
    br = agora.astimezone(ZoneInfo("America/Sao_Paulo")).utcoffset()
    out = []
    for nome, tz in [("Nova York/Washington", "America/New_York"), ("Londres", "Europe/London"), ("Frankfurt/Bruxelas", "Europe/Berlin"),
                     ("Pequim", "Asia/Shanghai"), ("Tóquio", "Asia/Tokyo")]:
        h = (agora.astimezone(ZoneInfo(tz)).utcoffset() - br).total_seconds() / 3600
        out.append(f"{nome}: {'+' if h >= 0 else ''}{h:g}h")
    return "; ".join(out) + " (ex.: 14h em Nova York = " + f"{14 - ((agora.astimezone(ZoneInfo('America/New_York')).utcoffset() - br).total_seconds() / 3600):g}h em Brasília)"


def aprofundar(tavily, cluster, consulta=None, forte=False):
    """Texto completo das fontes (os feeds só trazem um resumo curto). Primeiro as páginas do próprio grupo;
    se forem poucas, uma busca de notícias pelo fato. forte=True (relevância 9+): faz sempre a busca também,
    para cruzar mais veículos."""
    if not tavily or not tavily.disponivel():
        return []
    out = []
    for e in tavily.extrair([i.get("link") for i in cluster["itens"][:6]]):
        out.append({"fonte": e["fonte"], "titulo": "", "texto": e["texto"]})
    if (len(out) < 2 or forte) and tavily.disponivel():
        q = consulta or " ".join(i["title"] for i in cluster["itens"][:2])
        for r in tavily.buscar(q, topico="news", max_resultados=4, texto_completo=True, dias=2) or []:
            if r["texto"] or r["trecho"]:
                out.append({"fonte": r["fonte"], "titulo": r["titulo"], "texto": r["texto"] or r["trecho"]})
    out = out[:6 if forte else 4]
    # conteúdo patrocinado não é notícia: descarta (ex.: MoneyLab do InfoMoney, publieditorial)
    pat = re.compile(r"conte[úu]do patrocinado|moneylab|publieditorial|conte[úu]do de marca|branded content|sponsored content", re.I)
    out = [e for e in out if not pat.search((e.get("texto") or "")[:1500] + " " + (e.get("titulo") or ""))]
    log(f"  aprofundar: {len(out)} textos completos ({sum(len(e['texto']) for e in out)} caracteres)")
    return out


def redigir(ai, cluster, decisao, checagem, fotos, extra=None):
    groq = ai.compacto("redigir") if hasattr(ai, "compacto") else getattr(ai, "_compacto", False)
    itens = [{"fonte": i["publisher"], "titulo": i["title"], "resumo": i["summary"][:300 if groq else 800]}
             for i in cluster["itens"][:5 if groq else 8]]
    if extra:
        lim = 1800 if groq else None  # Groq gratuito: ~8 mil tokens por minuto
        itens += [{"fonte": e["fonte"], "titulo": e["titulo"], "texto_completo": e["texto"][:lim] if lim else e["texto"]}
                  for e in (extra[:3] if lim else extra)]
    formato = "padrao"
    if checagem["veredito"] in ("falso", "nao_confirmado", "parcialmente_confirmado") and decisao.get("tipo") != "fato_simples":
        formato = "checagem"
    fotos_ok = [{"id": f["id"], "descricao": f["descricao"]} for f in fotos if tema_valido(decisao.get("tema")) in f.get("temas", [])]
    prompt = f"""Redija a matéria do Chance em português e em inglês, com base SOMENTE no material abaixo.

{"Evento corporativo de empresa do Ibovespa: resuma o que foi anunciado, números principais (só os que estão no material) e o efeito esperado para a empresa e o acionista; não reproduza o comunicado. LIMITE REGULATÓRIO (Resolução CVM 20 — o Chance não é analista credenciado): é jornalismo, não análise de investimento. PROIBIDO: preço-alvo, preço justo, potencial de alta ou queda da ação, múltiplos usados para concluir se a ação está barata ou cara, valuation, e qualquer indicação de comprar, vender, manter ou 'vale a pena'. PERMITIDO: números do resultado, comparação com períodos anteriores, comparação com o consenso de mercado SÓ se o material citar a fonte do consenso, explicação do que causou os números, o que a empresa declarou e o contexto setorial e macro." if decisao.get("empresa") else ""}
Formato: {"CHECAGEM — explique o que circula, o que se confirmou, o que não se confirmou e o que é falso" if formato == "checagem" else "PADRÃO — notícia resumida e contextualizada"}

Seja COMPLETO com o que o material traz: inclua todos os números relevantes (taxas, variações, projeções, valores), a reação dos mercados
se citada (índices, moedas, ações, com horário), declarações de autoridades e os próximos eventos (coletiva, votação, divulgação, com horário).
O leitor não deve precisar procurar outra fonte para entender o essencial. Nada além do que está no material.

CARGOS ATUAIS: use o cargo que o material indica, sem herdar o que você "lembra". Donald Trump é o presidente dos EUA
desde janeiro de 2025 — nunca "presidente eleito". Na dúvida sobre um cargo, use o que as fontes do material dizem.

NOMES EM PORTUGUÊS (no texto em português): use a grafia consagrada em português, não a do inglês das fontes —
Estreito de Ormuz (não Hormuz), Pequim (não Beijing), Kiev, Taiwan, Coreia do Sul, Arábia Saudita, Emirados Árabes
Unidos, Mar Vermelho, Faixa de Gaza, Cisjordânia, Iêmen, Catar, Tóquio, Nova Délhi, Moscou, Bruxelas, Genebra, Haia.

SEU BOLSO: marque "seu_bolso": true só quando o fato mexe DIRETAMENTE com o dinheiro do cidadão comum no Brasil
(aposentadoria e INSS, salário mínimo, Imposto de Renda de pessoa física, FGTS, programas sociais e de renegociação de
dívidas, juros do crédito ao consumidor, cartão e Pix, preços de combustível, energia, alimentos e aluguel). Decisões de
mercado, empresas, juros básicos e geopolítica ficam false, mesmo que afetem a economia de forma indireta.

RESUMO COMPLETO, NÃO RESUMO RASO: corte só o que é irrelevante, mas entregue TODO o contexto necessário para entender o
fato. Teste obrigatório: quem ler depois as matérias originais deve encontrar apenas detalhes a mais — NUNCA uma
informação que mude ou melhore o entendimento. Inclua, quando o material trouxer: números e variações; a causa;
o que vem a seguir (agenda, decisões esperadas e o que o mercado espera de cada uma); avaliações de analistas,
economistas e autoridades, ATRIBUÍDAS pelo nome, cargo e instituição (ex.: "Para Elias Haddad, chefe de estratégia
da Brown Brothers Harriman, a tendência de alta do dólar segue intacta porque..."), parafraseadas com palavras
próprias — citação literal só curta (menos de 15 palavras), entre aspas; e visões divergentes, se houver.
Extensão proporcional ao material: relevância 8 a 10 → 250 a 450 palavras (4 a 7 parágrafos); relevância 7 → 150 a
300 palavras. Se o material for curto, escreva o que ele sustenta, sem encher linguiça nem inventar.
DATAS: textos completos podem trazer fatos de outros dias (fechamentos anteriores, decisões passadas). Use números de
mercado só se o texto deixar claro que são do dia do fato; fato passado entra como contexto com a data dele. Mantenha
as referências de tempo do material ("esta semana" não vira "próxima semana"). Na dúvida sobre a data, não use.

PADRÃO DE REFERÊNCIA: o Chance só publica matéria completa. Use só material sobre ESTE fato; ignore trechos de
outros assuntos que vieram junto no texto completo das fontes.
Mínimo por tipo de notícia (se o material não tiver, "completo": false):
- indicador econômico (IPCA, PIB, desemprego, varejo...): resultado do período, acumulado em 12 meses, comparação com a
  expectativa do mercado e com o período anterior, e os principais componentes que puxaram o número;
- juros/banco central: decisão, placar da votação se houver, taxa nova e anterior, o que o comunicado sinaliza;
- cotação/commodity/bolsa: nível (preço ou pontos), variação do dia, o que causou, e comparação relevante (menor desde…);
- resultado de empresa: lucro/receita/Ebitda com comparação anual; proventos: valor por ação e datas;
- votação/lei: placar, o que muda, próximo passo e prazo.
 Antes de redigir, confira se o material responde ao
essencial do fato — o quê, quem, quanto (os números centrais: preço, variação, valor, placar da votação), quando e por
quê. Se faltar algo essencial que o leitor esperaria encontrar (ex.: queda do petróleo sem o preço do barril), devolva
"completo": false e diga em "falta" o que falta; nesse caso os demais campos podem vir vazios.

TÍTULO E LINHA FINA SÃO PROMESSAS: o corpo tem de entregar exatamente o que eles anunciam (se o título diz "detalha",
o corpo traz os detalhes; se cita um número, o corpo explica de onde ele vem). Escreva o corpo primeiro e o título
depois; se o material não sustentar uma promessa, troque o título pelo que o material sustenta.

MENÇÃO COM SENTIDO: explique o que é essencial para entender o fato — o que mudou e o efeito disso (valores,
quem é afetado). Ex.: numa votação que corta itens de um projeto de economia, diga QUAIS itens saíram e o que cada
um fazia, porque isso muda os valores. Um item secundário pode ser só mencionado se a menção basta para o leitor
entender (ex.: "também caiu um trecho sobre pagamento de precatórios"). O que NÃO pode é mencionar algo que deixa
o leitor sem entender o essencial ("a votação também envolveu pontos relacionados a X"). Detalhes acessórios —
qual partido apresentou o destaque, placar de cada destaque, número da lei, nome de cada deputado — normalmente
ficam de fora. Exceção: quando a matéria trata da atuação de um partido ou político no tema (ex.: o centrão
articulou a derrubada de um trecho, um partido muda de posição), cite-o, porque aí ele é parte do fato.

PROVENTOS (dividendos, JCP, recompra): o leitor quer o serviço — valor por ação, divisão entre JCP e dividendos,
data-com (último dia com direito), data ex e datas de pagamento; ponha as datas no "anote". Se o material não trouxer
algum desses dados, NÃO invente: liste o que falta em "em_aberto".

REGRA DOS QUADROS (muito importante): os quadros são COMPLEMENTO útil, nunca eco do corpo. Cada item tem de fazer pelo menos uma destas:
(a) DETALHAR — o número ou fato do corpo visto mais de perto (composição, quem votou como, faixa anterior, tamanho em reais);
(b) SOMAR — informação do material que não coube no corpo (comparação histórica, o que mudou desde a última vez, próximos passos);
(c) ENSINAR — explicar um conceito para quem não é do mercado.
Pergunte-se: "o leitor que acabou de ler o corpo aprende algo novo aqui?". Se não, o item sai. Quadro sem item bom = lista vazia ou null.

Material das fontes:
{json.dumps(itens, ensure_ascii=False)}

Resultado da checagem:
{json.dumps(checagem, ensure_ascii=False)}

Hoje (Brasília): {_hoje_brasilia()}. Diferenças de horário em relação a Brasília neste momento (use para converter): {_fusos()}

Fotos ilustrativas genéricas disponíveis (escolha uma SOMENTE se combinar claramente com o assunto; se houver qualquer dúvida, use null):
{json.dumps(fotos_ok, ensure_ascii=False)}

Devolva JSON:
{{"completo": true, "falta": "", "seu_bolso": false,
"titulo_pt": "até 90 caracteres, informativo, sem sensacionalismo; frase gramatical com sujeito claro — se começar por um rótulo (ex.: Petróleo russo), separe com dois-pontos: 'Petróleo russo: Vostok Oil muda rota...'; nunca empilhe substantivos",
  "linha_fina_pt": "1 frase",
  "corpo_pt": ["parágrafos curtos (até ~70 palavras cada), palavras próprias, na extensão pedida acima"],
  "por_que_importa_pt": "1 a 2 frases que o corpo NÃO diz: o que muda na prática e por qual mecanismo (juros, inflação, câmbio, contas públicas, crédito, setor); efeitos em termos gerais, sem prever preço de ativo nem citar ação específica",
  "o_que_nao_se_confirmou_pt": ["só no formato checagem; senão lista vazia"],
  "contexto_pt": ["1 a 3 itens que APROFUNDAM, somando NO MÁXIMO 6 linhas no total (cerca de 90 palavras) — um item pode ocupar as 6 linhas se precisar. Prioridade: (1) dados do material ou da checagem — comparação histórica, o que mudou desde a última decisão/dado, trajetória, tamanho do efeito; (2) se o material não trouxer isso, uma contextualização breve: a causa por trás do fato e os cenários possíveis para o Brasil, em linguagem condicional ('tende a', 'pode', 'se... então'), ex.: 'Juros mais altos nos EUA tendem a atrair capital para lá; se o movimento se mantiver, pode pressionar o dólar e a bolsa brasileira.' Sem números novos inventados, sem previsão categórica, sem citar ação específica. É quadrinho, não outra matéria"],
  "entenda_pt": ["0 a 3 explicações curtas para o leitor leigo sobre conceitos da notícia que o corpo NÃO explica (ex.: o que significa a 'faixa' de juros do Fed; por que juros americanos mexem com o dólar no Brasil; o que é CSLL). Conhecimento geral e estável é permitido aqui, mas SEM números ou fatos novos sobre o caso. Lista vazia se o assunto for autoexplicativo"],
  "anote_pt": [{{"quando": "data e hora do evento em ISO com fuso de Brasília (ex.: 2026-12-09T16:00:00-03:00), ou null se não for evento datado", "texto": "item de SERVIÇO que NÃO está no corpo: próximo evento, horário (Brasília, com o local entre parênteses), quem anuncia, número esperado e quem espera. Sempre DATA ABSOLUTA (ex.: '10/12, 16h'), nunca 'hoje', 'amanhã' ou 'nesta quarta'. SÓ com dados do material; 0 a 4 itens; lista vazia se nada útil"}}],
  "sabemos_pt": ["SÓ no formato checagem: 2 a 4 fatos confirmados; no formato padrão, lista vazia (o corpo já diz o que se sabe)"],
  "em_aberto_pt": ["0 a 3 pontos que AINDA dependem de confirmação ou de próximos passos concretos (votação, regulamentação, efeito final, números não divulgados); nunca especule sobre preços de ativos; lista vazia se não houver"],
  "titulo_en": "...", "linha_fina_en": "...", "corpo_en": ["..."], "por_que_importa_en": "...",
  "o_que_nao_se_confirmou_en": ["..."], "sabemos_en": ["..."], "anote_en": [{{"quando": "mesmo ISO", "texto": "mesmo conteúdo em inglês"}}], "entenda_en": ["..."], "contexto_en": ["..."], "em_aberto_en": ["..."],
  "chapeu_pt": "{'tipo do evento corporativo em 1 a 3 palavras (ex.: Fato relevante, Resultado, Aquisição, Dividendos, Joint venture)' if decisao.get('empresa') else '1 a 3 palavras que situam o assunto, estilo chapéu de jornal (ex.: Petróleo, STF, Juros, Guerra na Ucrânia)'}",
  "chapeu_en": "...",
  "tags": ["3 a 6 assuntos em minúsculas e sem acento, ex.: petroleo, juros, china, ucrania, copom, dolar"],
  "entidades": ["pessoas, países, empresas e órgãos citados"],
  "foto_id": "id da foto ou null"}}"""
    resp, _ = ai.ask(prompt, system=SISTEMA, tarefa="redigir")
    resp["formato"] = formato
    resp["_material"] = itens  # o revisor confere o rascunho contra exatamente este material
    return resp


def _sem_acento(x):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (x or "").lower()) if unicodedata.category(c) != "Mn")


_B3 = None
_GENERICAS = {"banco", "brasil", "brasileira", "brasileiro", "grupo", "companhia", "cia", "sa", "s", "a", "do", "da", "de",
              "dos", "das", "e", "energia", "participacoes", "holding", "seguros", "seguridade", "industria", "industrias",
              "comercio", "servicos", "investimentos", "nacional", "geral", "central", "sul", "norte", "novo", "nova",
              "ltda", "on", "pn", "unt", "vale"}


def _b3():
    """Lista oficial da B3 (config/b3_empresas.json, atualizada todo mês): [{codigo, pregao, razao, tickers}]."""
    global _B3
    if _B3 is None:
        try:
            _B3 = json.load(open("config/b3_empresas.json", encoding="utf-8"))
        except Exception:
            _B3 = [{"codigo": e["ticker"][:4], "pregao": e["nome"], "razao": e["nome"]} for e in load_empresas()]
    return _B3


def _nomes(emp):
    alias = {e["ticker"][:4]: e["nome"] for e in load_empresas()}
    out = {emp.get("pregao") or "", re.sub(r"\b(s\.?/?a\.?|ltda\.?)\s*$", "", (emp.get("razao") or ""), flags=re.I),
           alias.get(emp["codigo"], "")}
    out |= set(re.findall(r"\(([^)]+)\)", alias.get(emp["codigo"], "")))
    out = {re.sub(r"\s*\([^)]*\)", "", n) for n in out}
    return {_sem_acento(n).strip(" .") for n in out if n}


def _nome_aparece(emp, ref, estrito=False):
    """O nome da empresa aparece no texto? estrito: só o nome inteiro (pregão, razão social ou nome usual).
    Sem estrito, basta a primeira palavra distintiva do nome (para confirmar o ticker que a IA indicou)."""
    sem_esp = ref.replace(" ", "")
    for n in _nomes(emp):
        if len(n) >= 2 and re.search(rf"\b{re.escape(n)}\b", ref):
            return True
        if len(n) >= 6 and " " not in n and n in sem_esp:  # "BBSEGURIDADE" x "bb seguridade"
            return True
        if not estrito:
            toks = [w for w in re.findall(r"[a-z0-9]+", n) if len(w) >= 3 and w not in _GENERICAS]
            if toks and re.search(rf"\b{re.escape(toks[0])}\b", ref):
                return True
    return False


def empresa_valida(t, texto_ref=None):
    """Confere o ticker na lista oficial da B3. Só vale se o código existir e o nome da empresa aparecer no material.
    Se o código não bater (ex.: RENT3 numa notícia da Movida), procura na lista a empresa citada e usa o código dela."""
    t = (t or "").strip().upper()
    if not t:
        return None
    lista = _b3()
    if texto_ref is None:
        return t if any(t[:4] == e["codigo"] for e in lista) else None
    ref = _sem_acento(texto_ref)
    palavras = set(re.findall(r"[a-z0-9]+", ref))
    dono = next((e for e in lista if t[:4] == e["codigo"]), None)
    if dono and (t.lower() in palavras or _nome_aparece(dono, ref)):
        return t
    # o código citado no próprio texto (ex.: "Movida (MOVI3)"), se for de empresa listada
    codigos = {e["codigo"].lower() for e in lista}
    for m in re.findall(r"\b([a-z]{4})(\d{1,2})\b", ref):
        if m[0] in codigos:
            return (m[0] + m[1]).upper()
    # a empresa cujo nome aparece (a de nome mais longo, para não confundir "BB Seguridade" com "Banco do Brasil")
    achadas = sorted((e for e in lista if _nome_aparece(e, ref, estrito=True)), key=lambda e: -len(e.get("pregao") or ""))
    # "Embraer recua na B3": um nome curto como B3 não desempata com um nome longo
    if len(achadas) > 1 and len(achadas[0].get("pregao") or "") >= 5 and all(len(e.get("pregao") or "") <= 3 for e in achadas[1:]):
        achadas = achadas[:1]
    if achadas and len({e["codigo"] for e in achadas}) == 1:
        fim = re.sub(r"^[A-Z]{4}", "", t) or "3"
        return achadas[0]["codigo"] + fim
    return None


def montar_artigo(cluster, decisao, checagem, texto, fontes_busca, fotos):
    agora = iso(now_utc())
    ref_emp = " ".join([i.get("title", "") for i in cluster["itens"]] + [texto.get("titulo_pt") or "", texto.get("linha_fina_pt") or ""])
    fontes = []
    vistos = set()
    for i in cluster["itens"]:
        if i["link"] in vistos:
            continue
        vistos.add(i["link"])
        f = {"nome": i["publisher"], "titulo": i["title"], "url": i["link"], "tipo": "noticia"}
        via = via_agencia(f"{i['title']} {i.get('summary', '')}")
        if via and grupo(i["publisher"]) != via:
            f["via"] = via
        fontes.append(f)
    permitidas = {b["url"]: b for b in fontes_busca if b.get("url")}
    for ev in checagem.get("evidencias", []) or []:
        url = (ev.get("url") or "").strip()
        if url in permitidas and url not in vistos:  # nunca publica link que não veio da busca
            vistos.add(url)
            b = permitidas[url]
            fontes.append({"nome": b.get("fonte") or ev.get("fonte", ""), "titulo": b.get("titulo") or ev.get("descricao", ""),
                           "url": url, "tipo": "checagem"})

    foto = None
    fid = texto.get("foto_id")
    BR = {"esplanada-noite", "palacio-planalto", "stf-sede", "banco-central-brasil", "cedula-20-reais", "moeda-1-real"}
    for f in fotos:
        if f["id"] == fid and decisao.get("tema") in f.get("temas", []) and not (f["id"] in BR and decisao.get("regiao") != "brasil"):
            foto = f
    slug_base = slugify(texto.get("titulo_pt", "materia"))
    return {
        "id": slug_base[:40] + "-" + cluster["itens"][0]["id"][:6],
        "slug": slug_base + "-" + cluster["itens"][0]["id"][:6],
        "publicado_em": agora,
        "atualizado_em": agora,
        "tema": tema_valido(decisao.get("tema", "economia")),
        "regiao": decisao.get("regiao", "mundo"),
        "relevancia": decisao.get("relevancia", 6),
        "canal_impacto": decisao.get("canal_impacto"),
        "seu_bolso": bool(texto.get("seu_bolso")) and decisao.get("regiao", "mundo") == "brasil",
        "tipo": decisao.get("tipo", "fato_simples"),
        "formato": texto.get("formato", "padrao"),
        "veredito": checagem.get("veredito"),
        "origem_unica": bool(checagem.get("origem_unica")),
        "origem": checagem.get("origem"),
        "nivel_checagem": checagem.get("nivel", 1),
        "pt": {k: texto.get(k + "_pt") for k in ("titulo", "linha_fina", "corpo", "por_que_importa", "o_que_nao_se_confirmou", "sabemos", "em_aberto", "anote", "entenda", "contexto")},
        "en": {k: texto.get(k + "_en") for k in ("titulo", "linha_fina", "corpo", "por_que_importa", "o_que_nao_se_confirmou", "sabemos", "em_aberto", "anote", "entenda", "contexto")},
        "chapeu": ({"pt": f"{emp} · {texto.get('chapeu_pt') or 'Empresas'}", "en": f"{emp} · {texto.get('chapeu_en') or 'Companies'}"}
                   if (emp := empresa_valida(decisao.get("empresa"), ref_emp)) else {"pt": texto.get("chapeu_pt"), "en": texto.get("chapeu_en")}),
        "empresa": empresa_valida(decisao.get("empresa"), ref_emp),
        "tags": [slugify(t, 30) for t in (texto.get("tags") or [])][:6],
        "entidades": (texto.get("entidades") or [])[:10],
        "foto": foto,
        "fontes": fontes[:14],
        "comentario": None,
    }


COMPLETO = """PADRÃO DO CHANCE — RESUMO COMPLETO: corte só o irrelevante, mas entregue TODO o contexto para entender o fato.
Teste: quem ler depois as fontes originais deve encontrar apenas detalhes a mais, nunca uma informação que mude ou
melhore o entendimento. Inclua o que o material trouxer: números e variações, a causa, o que vem a seguir (agenda e o
que se espera de cada decisão), avaliações de analistas/autoridades ATRIBUÍDAS por nome, cargo e instituição e
parafraseadas (citação literal só curta, menos de 15 palavras, entre aspas), e visões divergentes.
Relevância 8 a 10: 250 a 450 palavras (4 a 7 parágrafos); relevância 7: 150 a 300.
DATAS: textos completos podem trazer fatos de outros dias (fechamentos anteriores, decisões passadas). Use números de
mercado só se o texto deixar claro que são do dia do fato; fato passado entra como contexto com a data dele. Mantenha
as referências de tempo do material ("esta semana" não vira "próxima semana"). Na dúvida sobre a data, não use."""


def atualizar(ai, art, itens_novos, reescrever=False):
    """Reescreve uma matéria já publicada quando chegam fontes com fatos NOVOS (desdobramento, números, reação do mercado).
    Devolve True se mudou. Mantém id, url e data de publicação; marca atualizado_em."""
    atual = {k: art["pt"].get(k) for k in ("titulo", "linha_fina", "corpo", "por_que_importa", "em_aberto", "anote", "entenda", "contexto")}
    novos = [{"fonte": i["publisher"], "titulo": i["title"], "resumo": i["summary"][:3000]} for i in itens_novos[:8]]
    modo = (f"""REESCREVA a matéria abaixo para que cumpra o padrão a seguir, usando o material (texto completo das fontes).
"mudou" deve ser true se a nova versão for mais completa que a atual.
{COMPLETO}
Relevância desta matéria: {art.get('relevancia')}.""" if reescrever else """Atualize a matéria abaixo SOMENTE se o material novo trouxer fatos relevantes que ela não tem
(números, desdobramentos, reação do mercado com horário, declarações, próximos eventos).""")
    prompt = f"""{modo}
Não repita o que já está nela,
não remova fatos corretos, não invente nada. Use só material sobre o MESMO fato da matéria; ignore e REMOVA trechos de outro assunto. O corpo tem de entregar o que o título e a linha fina anunciam; se mudar o título, mude para o que o corpo sustenta. Quadros: complemento que detalha, soma ou ensina — nunca eco do corpo. Mesmas regras: declaração atribuída, isenção, sem recomendação de investimento.
Hoje (Brasília): {_hoje_brasilia()}. Fusos: {_fusos()}

Matéria atual (PT):
{json.dumps(atual, ensure_ascii=False)}

Material novo:
{json.dumps(novos, ensure_ascii=False)}

Devolva JSON:
{{"mudou": true ou false,
  "titulo_pt": "...", "linha_fina_pt": "...", "corpo_pt": ["parágrafos, incorporando o novo"], "por_que_importa_pt": "...",
  "em_aberto_pt": ["..."], "anote_pt": [{{"quando": "ISO com fuso de Brasília ou null", "texto": "serviço que NÃO está no corpo; data absoluta, nunca 'hoje'"}}],
  "entenda_pt": ["explicações para leigo que o corpo não traz"], "contexto_pt": ["detalhe, comparação ou histórico que aprofunda"],
  "titulo_en": "...", "linha_fina_en": "...", "corpo_en": ["..."], "por_que_importa_en": "...",
  "em_aberto_en": ["..."], "anote_en": [{{"quando": "...", "texto": "..."}}], "entenda_en": ["..."], "contexto_en": ["..."]}}
Se "mudou" for false, os demais campos podem ser omitidos."""
    r, _ = ai.ask(prompt, system=SISTEMA, tarefa="atualizar")
    if not isinstance(r, dict) or not r.get("mudou") or not r.get("corpo_pt"):
        return False
    # revisor também nas atualizações: a nova versão não substitui a atual se tiver erro grave
    material = [{"materia_atual": atual}] + novos
    dec, probs, r = revisar(ai, material, {}, r, {"empresa": art.get("empresa")})
    log(f"  revisor (atualização): {dec}" + (f" — {' | '.join(probs)[:240]}" if probs else ""))
    if dec == "barrar":
        return False
    for lang in ("pt", "en"):
        for k in ("titulo", "linha_fina", "corpo", "por_que_importa", "em_aberto", "anote", "entenda", "contexto"):
            v = r.get(f"{k}_{lang}")
            if v:
                art[lang][k] = v
        art[lang]["sabemos"] = [] if art.get("formato") != "checagem" else art[lang].get("sabemos")
    art["atualizado_em"] = iso(now_utc())
    return True


def mesmo_fato(ai, cluster, recentes):
    """Pergunta à IA se o grupo novo trata do MESMO fato de alguma matéria recente (títulos diferentes, mesmo acontecimento).
    Devolve o id da matéria ou None. Só é chamada quando há matérias recentes com palavras-chave em comum."""
    if not recentes:
        return None
    novos = [i["title"] for i in cluster["itens"][:5]]
    lista = [{"id": a["id"], "titulo": a["pt"]["titulo"], "linha_fina": a["pt"].get("linha_fina")} for a in recentes[:12]]
    prompt = f"""Notícias novas (mesmo assunto entre si):
{json.dumps(novos, ensure_ascii=False)}

Matérias já publicadas nas últimas 36 horas:
{json.dumps(lista, ensure_ascii=False)}

Seja rigoroso: "mesmo acontecimento" é o mesmo agente fazendo a mesma coisa (a mesma votação, o mesmo anúncio, a mesma
visita). Dois movimentos de mercado diferentes (ex.: ouro caindo e bolsas da Ásia caindo) NÃO são o mesmo acontecimento,
mesmo que tenham a mesma causa. Na dúvida, responda null.
Alguma matéria publicada trata do MESMO acontecimento das notícias novas (o mesmo fato contado com outras palavras,
ou um detalhe novo do mesmo evento no mesmo dia)? Desdobramento com fato novo relevante e distinto (ex.: votação
depois da proposta, resultado depois da expectativa) NÃO é o mesmo acontecimento.
Devolva JSON: {{"mesmo_fato": "id da matéria ou null"}}"""
    r, _ = ai.ask(prompt, system=SISTEMA, tarefa="mesmo_fato")
    mid = r.get("mesmo_fato") if isinstance(r, dict) else None
    return mid if mid in {a["id"] for a in recentes} else None


# ---------------------------------------------------------------- revisor (antes de publicar)
CAMPOS_TEXTO = ("titulo", "linha_fina", "corpo", "por_que_importa", "o_que_nao_se_confirmou", "sabemos", "em_aberto",
                "anote", "entenda", "contexto")


def _numeros(txt):
    """Números normalizados de um texto (1.234,5 / 1,234.5 / 17,5% → '1234.5', '17.5')."""
    out = set()
    for m in re.findall(r"\d[\d.,]*\d|\d", txt or ""):
        n = m
        if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", n):
            n = n.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", n):
            n = n.replace(",", "")
        else:
            n = n.replace(",", ".")
        n = n.rstrip(".")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        out.add(re.sub(r"^0+(?=\d)", "", n))
    return out


def _plano(v):
    if isinstance(v, list):
        return " ".join(_plano(x) for x in v)
    if isinstance(v, dict):
        return " ".join(_plano(x) for x in v.values())
    return str(v or "")


_ERROS = None


def _erros_conhecidos():
    global _ERROS
    if _ERROS is None:
        try:
            import yaml
            _ERROS = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "config", "erros_conhecidos.yaml"), encoding="utf-8")) or []
        except Exception:
            _ERROS = []
    return _ERROS


def ler_paginas(cluster, n=3):
    """Texto completo das páginas das fontes, sem custo (sem Tavily): segue o link do Google Notícias e extrai o artigo."""
    import requests
    out = []
    for i in cluster["itens"][:8]:
        if len(out) >= n:
            break
        url = i.get("link") or ""
        try:
            if "news.google.com" in url:
                from googlenewsdecoder import gnewsdecoder
                r = gnewsdecoder(url, interval=1)
                url = r.get("decoded_url") if r.get("status") else ""
            if not url:
                continue
            html = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ChanceNoticias/1.0)"}, timeout=15)
            if html.status_code != 200:
                continue
            import trafilatura
            t = trafilatura.extract(html.text, favor_precision=True) or ""
            if len(t) > 400:
                out.append({"fonte": i["publisher"], "titulo": i["title"], "texto": t[:6000]})
        except Exception:
            continue
    log(f"  páginas lidas sem custo: {len(out)}")
    return out


def checagens_automaticas(texto, material_txt, empresa=None, agora=None):
    """Conferências feitas por código, que não dependem da IA. Devolve (graves, alertas).
    agora: momento de referência (na auditoria de matéria antiga, a data de publicação)."""
    graves, alertas = [], []
    agora = agora or now_utc()
    # 1. números do texto em português que não aparecem em nenhum lugar do material
    base = _numeros(material_txt)
    ano = agora.year
    for campo in ("titulo_pt", "linha_fina_pt", "corpo_pt", "anote_pt", "contexto_pt", "em_aberto_pt", "o_que_nao_se_confirmou_pt"):
        v = texto.get(campo)
        if campo == "anote_pt" and isinstance(v, list):
            v = [i.get("texto") for i in v if isinstance(i, dict)]
        soltos = sorted(n for n in _numeros(_plano(v)) - base
                        if not (n.isdigit() and (int(n) <= 31 or ano - 2 <= int(n) <= ano + 2)))
        if soltos:
            alertas.append(f"{campo}: números que não aparecem no material: {', '.join(soltos[:8])}")
    # 2. datas do quadro "Para anotar": evento já passado ou ano estranho
    for i in texto.get("anote_pt") or []:
        q = isinstance(i, dict) and i.get("quando")
        if not q:
            continue
        try:
            from datetime import datetime
            d = datetime.fromisoformat(str(q).replace("Z", "+00:00"))
            if d.tzinfo is None:
                from datetime import timezone
                d = d.replace(tzinfo=timezone.utc)
        except Exception:
            alertas.append(f"anote_pt: data ilegível {q!r}")
            continue
        if d < agora - timedelta(hours=12):
            graves.append(f"anote_pt: evento com data já passada ({q}) apresentado como próximo passo")
        elif d.year > ano + 2:
            alertas.append(f"anote_pt: data muito distante ({q})")
    # 2b. "fechou/encerrou" sem que a fonte fale em fechamento (cotação parcial vira fechamento)
    rasc = _sem_acento(_plano([texto.get("titulo_pt"), texto.get("linha_fina_pt"), texto.get("corpo_pt")]))
    # só quando fala de mercado ("Ibovespa fechou", "petróleo encerrou"), não de reunião ou acordo encerrado
    if re.search(r"\b(ibovespa|bolsas?|indices?|indice|acoes|petroleo|brent|wti|dolar|ouro|nasdaq|dow|s&p|contratos futuros|"
                 r"cotac\w+|pregao|mercados?)\b[^.]{0,80}\b(fech(ou|aram|a|am)|encerr(ou|aram)|terminou o dia)\b", rasc) and \
            not re.search(r"settle|clos(e|ed|ing)|fech|encerr|end(ed)? the (day|session)", _sem_acento(material_txt)):
        graves.append("texto diz que o mercado fechou/encerrou, mas o material não fala em fechamento")
    # 2c. erros já conhecidos (cargos desatualizados, definições erradas): config/erros_conhecidos.yaml
    for e in _erros_conhecidos():
        if re.search(e["padrao"], rasc):
            graves.append("erro conhecido: " + e["erro"])
    # 3. título com valor vago quando o corpo tem o número
    tit = texto.get("titulo_pt") or ""
    if re.search(r"\b(milh[õo]es|bilh[õo]es|trilh[õo]es)\b", tit, re.I) and not re.search(r"\d", tit):
        alertas.append("titulo_pt: fala em 'milhões/bilhões' sem o número; se o valor está confirmado, ele deve estar no título")
    # 4. ticker sem relação com o texto
    if empresa and not empresa_valida(empresa, _plano([texto.get("titulo_pt"), texto.get("corpo_pt"), material_txt])):
        alertas.append(f"empresa: ticker {empresa} não corresponde à empresa da notícia")
    return graves, alertas


def revisar(ai, material, checagem, texto, decisao, agora=None, nota=""):
    """Revisor independente: confere o rascunho contra o material antes de publicar.
    Devolve (decisao, problemas, texto). decisao: 'publicar', 'corrigido' ou 'barrar'."""
    material_txt = _plano(material) + " " + _plano(checagem)
    empresa = decisao.get("empresa")
    graves_cod, alertas = checagens_automaticas(texto, material_txt, empresa, agora)
    fatos_reais = []
    if agora is None:  # matéria nova: confronta o que ela afirma sobre preços com a cotação real
        try:
            g_real, fatos_reais = confronto_realidade(texto)
            graves_cod += g_real
        except Exception as e:
            log("confronto com cotações falhou:", repr(e)[:120])
    if graves_cod and any("cotação real" in g for g in graves_cod):
        # fora da realidade: não publica, nem tenta corrigir
        return "barrar", [f"[grave/realidade] {g}" for g in graves_cod], texto
    if agora is None and (decisao.get("relevancia") or 0) >= 8 and not getattr(ai, "_gemini_fora", False):
        # checagem de realidade com busca (cota gratuita pequena: só nas mais relevantes e com o Gemini no ar): afirmação central contradita pela realidade não vai ao ar
        g_real, a_real, _ = checar_realidade(ai, texto)
        if g_real:
            return "barrar", [f"[grave/realidade] {g}" for g in g_real], texto
        # afirmação secundária contradita: o revisor precisa corrigir ou retirar o trecho; sem correção, não publica
        graves_cod += [f"contradito por fontes atuais (corrija ou retire o trecho): {x}" for x in a_real if not x.startswith("SEM CONF")]
        alertas += [x for x in a_real if x.startswith("SEM CONF")]
    nomes = {e["codigo"]: e["pregao"] for e in _b3()}
    compacto = ai.compacto("revisar") if hasattr(ai, "compacto") else getattr(ai, "_compacto", False)
    if compacto:
        # IA de reserva com limite pequeno (Groq ~8k tokens/min): material e rascunho enxutos para caber
        def _curto(m):
            m = dict(m) if isinstance(m, dict) else {"texto": str(m)}
            for k, v in list(m.items()):
                if isinstance(v, str) and len(v) > 900:
                    m[k] = v[:900] + "…"
            return m
        material = [_curto(m) for m in (material or [])[:4]]
        checagem = {k: checagem.get(k) for k in ("veredito", "motivo")} if isinstance(checagem, dict) else {}
    rascunho = {k: texto.get(k) for k in texto if k.endswith("_pt") or (k.endswith("_en") and not compacto)}
    prompt = f"""Você é o REVISOR do Chance, um site de notícias que existe para publicar só o que é verdade e está
confirmado. Outro jornalista redigiu o rascunho abaixo. Seu trabalho é encontrar erros ANTES da publicação. Não elogie,
não reescreva por estilo: procure o que está errado. Leia o material e o rascunho com atenção, campo por campo.

Hoje (Brasília): {_hoje_brasilia() if agora is None else (agora - timedelta(hours=3)).strftime("%d/%m/%Y %H:%M")}.
{nota}
ERRO GRAVE (impede publicar como está):
- número, valor, percentual, data, horário, nome, cargo, empresa ou ticker diferente do material, ou sem base nele;
- fato de outra data ou de outro ano tratado como se fosse deste fato (ex.: proventos do ano passado, resultado de
  outro trimestre, decisão de outra reunião); "divergência" que na verdade compara anúncios diferentes;
- afirmação que o material não sustenta, ou conclusão apresentada como fato;
- contradição entre título, linha fina, corpo e quadros; título ou linha fina que o corpo não entrega;
- texto em inglês com fato diferente do português;
- data errada no quadro "Para anotar" (evento já passado, ano trocado, data-com/data-ex/pagamento invertidos);
- informação essencial que está confirmada no material mas foi omitida ou ficou vaga (ex.: "aprova milhões" quando o
  valor está no material);
- recomendação de investimento, preço-alvo ou indicação de compra/venda (Resolução CVM 20).
ERRO LEVE: redundância entre quadro e corpo, frase confusa, grafia, termo impreciso que não muda o fato.

Empresa marcada no rascunho: {empresa or "nenhuma"}{f" ({nomes.get(empresa[:4])})" if empresa else ""}.
Dados reais de mercado (cotação no momento da revisão; use para checar se o que a matéria diz sobre preços bate
com a realidade): {"; ".join(fatos_reais) if fatos_reais else "não se aplica"}
Alertas da conferência automática (confira cada um; podem ser falso alarme, como conversão de horário ou cálculo
simples correto): {json.dumps(alertas + graves_cod, ensure_ascii=False) if (alertas or graves_cod) else "nenhum"}

Material das fontes (com o que se sabe de cada uma):
{json.dumps(material, ensure_ascii=False)}

Resultado da checagem:
{json.dumps(checagem, ensure_ascii=False)}

Rascunho:
{json.dumps(rascunho, ensure_ascii=False)}

CONFERÊNCIAS OBRIGATÓRIAS (faça cada uma, uma a uma):
1. Cada número do rascunho: está no material, com o mesmo valor e a mesma unidade/moeda?
2. Tempo dos fatos: "fechou", "encerrou", "terminou o dia" só se a fonte falar em fechamento (settled, closed,
   fechamento). Cotação parcial ("by 0130 GMT", "nas primeiras negociações", "no pregão asiático", "nesta manhã")
   NÃO é fechamento. Data/dia da semana dos fatos batem com a fonte?
3. Contradição interna: um parágrafo diz o contrário de outro (ex.: "estoques acima do esperado" e depois "estoques
   caíram")? Título e linha fina dizem o mesmo que o corpo?
4. Cada nome, cargo e instituição está no material?
5. Cada citação ou opinião tem autor identificado no material?
6. Coerência e plausibilidade: a história é possível no mundo real e coerente do começo ao fim (tempos, distâncias,
   valores, sequência dos fatos, quem pode fazer o quê)? Algo impossível ou incoerente sem explicação no texto é grave.
7. O que não tem confirmação está apresentado COMO não confirmado (no texto e em "o que falta confirmar")? Afirmar como
   fato algo que as fontes só sugerem é grave; informar que não está confirmado é correto.
8. Origem e interpretação: comparação com outro período ("ano anterior", "recorde"), causa ou motivo ("reflete a saúde
   das empresas"), conclusão ou definição técnica — está no material? Se não está, é grave: a correção é RETIRAR.
   Também é grave afirmação de conhecimento geral que esteja errada (ex.: composição de índice, definição de provento).
Na dúvida entre "grave" e "leve" para um fato, é grave.

Devolva JSON:
{{"problemas": [{{"gravidade": "grave" ou "leve", "campo": "nome do campo", "trecho": "trecho curto", "problema": "o que está errado e o que o material diz"}}],
  "correcoes": {{"campo_pt ou campo_en": "valor corrigido COMPLETO do campo (mesmo formato do rascunho), só para os campos com erro grave que dá para corrigir com o material"}},
  "pode_publicar_apos_correcoes": true ou false,
  "motivo_se_nao": "se false: por que nem corrigindo dá para publicar (ex.: fato central não sustentado, datas impossíveis de confirmar)"}}
Sem erro grave: "problemas" só com os leves (ou vazio), "correcoes" vazio e "pode_publicar_apos_correcoes" true."""
    # revisor com modelo mais forte que o redator (se houver cota); senão, o padrão
    try:
        r, _ = ai.ask(prompt, system=SISTEMA, modelo=os.environ.get("REVISOR_MODEL") or "gemini-flash-latest", tarefa="revisar")
    except AIUnavailable as e:
        # sem revisor não se publica; a notícia fica de fora deste ciclo, sem derrubar as outras
        return "barrar", [f"revisor indisponível: {str(e)[:120]}"], texto
    if not isinstance(r, dict):
        return "barrar", ["revisor sem resposta válida"], texto
    probs = [p for p in (r.get("problemas") or []) if isinstance(p, dict)]
    graves = [p for p in probs if p.get("gravidade") == "grave"]
    resumo = [f"[{p.get('gravidade')}] {p.get('campo')}: {p.get('problema')}" for p in probs] + [f"[grave/código] {g}" for g in graves_cod]
    if not graves and not graves_cod:
        return "publicar", resumo, texto
    if not r.get("pode_publicar_apos_correcoes"):
        return "barrar", resumo + [f"motivo: {r.get('motivo_se_nao')}"], texto
    validos = {f"{c}_{l}" for c in CAMPOS_TEXTO for l in ("pt", "en")}
    novo = dict(texto)
    for k, v in (r.get("correcoes") or {}).items():
        if k in validos and v:
            novo[k] = v
    # confere de novo só por código; se ainda houver erro grave detectável, não publica
    g2, _ = checagens_automaticas(novo, material_txt, empresa, agora)
    if g2 or not r.get("correcoes"):
        return "barrar", resumo + [f"após correção: {x}" for x in g2] + ([] if r.get("correcoes") else ["revisor apontou erro grave sem trazer correção"]), texto
    return "corrigido", resumo, novo


def ampliar(ai, texto, rel):
    """Matéria curta com material farto: uma segunda passada para acrescentar o que agrega conhecimento (números,
    comparação, o que muda e para quem, próximo passo, contexto curto). Sem enchimento: se o material não tem mais nada
    relevante, fica como está."""
    if ai.compacto("ampliar") or getattr(ai, "_gemini_fora", False) or rel < 8:
        return texto  # poupa a cota gratuita: segunda passada só nas mais relevantes e com o Gemini no ar
    corpo = texto.get("corpo_pt") or []
    palavras = len(" ".join(corpo).split())
    alvo = 250 if rel >= 8 else 160
    material = texto.get("_material") or []
    tam_mat = len(_plano(material).split())
    if palavras >= alvo or tam_mat < palavras * 2.5 or tam_mat < 250:
        return texto
    prompt = f"""A matéria abaixo ficou curta ({palavras} palavras), mas o material das fontes tem mais. Acrescente o que
AGREGA CONHECIMENTO ao leitor, usando SÓ o material: números relevantes (valores, comparação com período anterior),
o que muda na prática e para quem, próximos passos com data, e contexto curto que ajude a entender. Integre ao texto
de forma natural, em parágrafos curtos. Proibido: enchimento, repetir o que já está dito, opinião, "analistas apontam"
sem nome, fato de outra data, recomendação de investimento. Se o material não tiver nada relevante a acrescentar,
devolva o corpo como está. Meta: até cerca de {alvo + 150} palavras, nunca inventar para chegar lá.

Material:
{json.dumps(material, ensure_ascii=False)}

Matéria atual:
{json.dumps({k: texto.get(k) for k in ("titulo_pt", "linha_fina_pt", "corpo_pt", "corpo_en")}, ensure_ascii=False)}

Devolva JSON: {{"corpo_pt": [parágrafos], "corpo_en": [mesmos parágrafos em inglês]}}"""
    try:
        r, _ = ai.ask(prompt, system=SISTEMA, tarefa="ampliar")
    except AIUnavailable:
        raise
    except Exception as e:
        log("  ampliar falhou:", repr(e)[:120])
        return texto
    if isinstance(r, dict) and isinstance(r.get("corpo_pt"), list) and isinstance(r.get("corpo_en"), list) and \
            len(" ".join(r["corpo_pt"]).split()) > palavras:
        novo = dict(texto)
        novo["corpo_pt"], novo["corpo_en"] = r["corpo_pt"], r["corpo_en"]
        log(f"  ampliada: {palavras} → {len(' '.join(r['corpo_pt']).split())} palavras")
        return novo
    return texto


# ---------------------------------------------------------------- confronto com a realidade (cotações)
ATIVOS_REAIS = [  # (padrão no texto, símbolo Yahoo, nome)
    (r"petr[oó]leo|brent", "BZ=F", "Petróleo Brent"), (r"\bwti\b", "CL=F", "Petróleo WTI"),
    (r"\bibovespa\b|bolsa brasileira|\bb3 (sobe|cai|fecha|recua|avan)", "^BVSP", "Ibovespa"),
    (r"\bd[oó]lar\b", "BRL=X", "Dólar"), (r"s&p ?500", "^GSPC", "S&P 500"), (r"\bnasdaq\b", "^IXIC", "Nasdaq"),
    (r"dow jones", "^DJI", "Dow Jones"), (r"\bouro\b", "GC=F", "Ouro"), (r"\bbitcoin\b", "BTC-USD", "Bitcoin"),
]
SOBE = r"\b(sobe|sobem|subiu|subiram|em (leve |forte )?alta|avan[çc]a|avan[çc]am|avan[çc]ou|dispara|disparou|valoriza|valorizou|ganha|ganhou|recupera|recuperou|renova m[áa]xima)\b"
DESCE = r"\b(cai|caem|caiu|ca[ií]ram|em (leve |forte )?(queda|baixa)|recua|recuam|recuou|cede|cedem|cedeu|despenca|despencou|perde|perdeu|desvaloriza|desvalorizou|recuo)\b"


def confronto_realidade(texto):
    """Se o título/linha fina afirma que um ativo subiu ou caiu, confere com a cotação real (Yahoo).
    Devolve (graves, fatos): graves = contradições claras; fatos = dados reais para o revisor."""
    from .market import variacoes
    frase = (texto.get("titulo_pt") or "") + " . " + (texto.get("linha_fina_pt") or "")
    f = frase.lower()
    graves, fatos = [], []
    for pad, sim, nome in ATIVOS_REAIS:
        if not re.search(pad, f):
            continue
        sobe, desce = bool(re.search(SOBE, f)), bool(re.search(DESCE, f))
        if sobe == desce:
            continue  # sem direção clara (ou as duas): nada a conferir
        v = variacoes(sim)
        if not v:
            continue
        corpo = _sem_acento(" ".join(texto.get("corpo_pt") or []) + " " + frase)
        fechou = bool(re.search(r"\b(fech(ou|aram|a|am)|encerr(ou|aram|a|am)|terminou o dia)\b", corpo))
        agora = now_utc() - timedelta(hours=3)
        # "fechou" fala do último pregão completo: se o de hoje ainda não acabou, é o anterior
        if fechou and v["dia_atual"] == agora.date().isoformat() and agora.hour < 19:
            pct, dia = v["anterior"], v["dia_anterior"]
        else:
            pct, dia = v["atual"], v["dia_atual"]
        fatos.append(f"{nome}: variação real de {pct:+.2f}% no pregão de {dia} (cotação {v['preco']:.2f}); "
                     f"pregão anterior: {v['anterior'] if pct == v['atual'] else v['atual']:+.2f}%")
        if (desce and pct > 0.15) or (sobe and pct < -0.15):
            graves.append(f"a matéria diz que {nome} {'caiu' if desce else 'subiu'}, mas a cotação real "
                          f"{'subiu' if pct > 0 else 'caiu'} {abs(pct):.2f}% no pregão de {dia}")
        break
    return graves, fatos


# ---------------------------------------------------------------- checagem de realidade (busca na web)
def checar_realidade(ai, texto):
    """Confere o que a matéria afirma contra o mundo real, com busca no Google, além do material de origem.
    Pega erros de contexto que o material não revela: fato relatado de forma equivocada, data ou desfecho trocado,
    situação que já mudou, opinião/conclusão apoiada em dado errado. Devolve (graves, alertas, fontes)."""
    rasc = {k: texto.get(k) for k in ("titulo_pt", "linha_fina_pt", "corpo_pt", "por_que_importa_pt", "contexto_pt")}
    prompt = f"""Você é o checador de realidade do Chance. Hoje (Brasília): {_hoje_brasilia()}.
Leia a matéria abaixo e identifique as afirmações centrais (o fato principal, números-chave, datas, quem fez o quê,
desfechos) e também as premissas em que conclusões e explicações se apoiam. Use a busca para verificar se cada uma
condiz com a realidade ATUAL: o fato aconteceu como descrito? na data descrita? a situação ainda é essa? o dado em que
a explicação se apoia está certo? Considere o contexto inteiro, não só frases soltas: uma matéria pode ter cada frase
"plausível" e ainda assim contar uma história que não aconteceu (ex.: dizer que um preço caiu quando subiu; tratar
como novo um fato antigo; atribuir a alguém algo que outra pessoa disse; tirar conclusão de um número errado).

Matéria:
{json.dumps(rasc, ensure_ascii=False)}

Devolva SÓ um JSON:
{{"afirmacoes": [{{"afirmacao": "resumo curto", "central": true ou false,
   "resultado": "confirmada" | "contradita" | "nao_verificavel",
   "evidencia": "o que as fontes encontradas dizem, em uma frase (com data)"}}]}}
"contradita" só com evidência clara e atual; falta de informação é "nao_verificavel"."""
    try:
        r, fontes = ai.ask(prompt, system=SISTEMA, search=True)
    except Exception as e:  # inclui Gemini fora: a busca só existe no Gemini; não pode derrubar o ciclo
        log("checagem de realidade indisponível:", repr(e)[:120])
        return [], [], []
    if not fontes or not isinstance(r, dict):
        log("checagem de realidade sem busca disponível; seguindo só com o revisor")
        return [], [], []
    graves, alertas = [], []
    for a in r.get("afirmacoes") or []:
        if isinstance(a, dict) and a.get("central") and a.get("resultado") == "nao_verificavel":
            alertas.append(f"SEM CONFIRMAÇÃO NA WEB (pode publicar, mas a matéria precisa dizer que não está confirmado): "
                           f"{a.get('afirmacao')}")
        if not isinstance(a, dict) or a.get("resultado") != "contradita":
            continue
        msg = f"{a.get('afirmacao')} — realidade: {a.get('evidencia')}"
        (graves if a.get("central") else alertas).append(msg)
    return graves, alertas, fontes
