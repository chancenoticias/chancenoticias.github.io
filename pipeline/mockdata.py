"""Matérias FICTÍCIAS só para testar o visual (python -m pipeline.run --mock). Nunca vão para data/."""
from datetime import timedelta

from .util import iso, now_utc


def _a(i, tema, regiao, tags, ents, titulo, veredito="confirmado", formato="padrao", comentario=False, horas=1):
    t = iso(now_utc() - timedelta(hours=horas))
    corpo = ["[EXEMPLO] Parágrafo de teste para conferir tipografia, espaçamento e leitura no celular. "
             "Nas matérias reais, este texto é um resumo próprio, escrito a partir das fontes listadas abaixo.",
             "[EXEMPLO] Segundo parágrafo de teste com mais algumas linhas para ver como o bloco se comporta."]
    return {
        "id": f"exemplo-{i}", "slug": f"exemplo-{i}", "publicado_em": t, "atualizado_em": t,
        "tema": tema, "regiao": regiao, "relevancia": 8, "tipo": "fato_simples", "formato": formato,
        "veredito": veredito, "nivel_checagem": 3 if formato == "checagem" else 1,
        "pt": {"titulo": "[EXEMPLO] " + titulo, "linha_fina": "Linha fina de teste.", "corpo": corpo,
               "por_que_importa": "Texto de teste do bloco 'Por que importa'.",
               "o_que_nao_se_confirmou": ["Item de teste não confirmado."] if formato == "checagem" else []},
        "en": {"titulo": "[SAMPLE] " + titulo, "linha_fina": "Test standfirst.", "corpo": ["[SAMPLE] Test paragraph."],
               "por_que_importa": "Test 'why it matters' text.",
               "o_que_nao_se_confirmou": ["Test unconfirmed item."] if formato == "checagem" else []},
        "tags": tags, "entidades": ents, "foto": None,
        "fontes": [{"nome": "Fonte de teste", "titulo": "Matéria de teste", "url": "https://example.com", "tipo": "noticia"},
                   {"nome": "Documento oficial de teste", "titulo": "", "url": "https://example.org", "tipo": "checagem"}],
        "comentario": {"pt": "[EXEMPLO] Comentário do editor de teste.", "en": "[SAMPLE] Test editor comment.", "em": t} if comentario else None,
    }


def exemplos():
    return [
        _a(1, "geopolitica", "mundo", ["ucrania", "russia", "petroleo"], ["Ucrânia", "Rússia"], "Título de teste sobre conflito e mercado", comentario=True, horas=0.3),
        _a(2, "energia", "mundo", ["petroleo", "opep", "brent"], ["Opep"], "Título de teste sobre petróleo", horas=0.8),
        _a(3, "mercados", "brasil", ["petrobras", "petroleo", "bolsas"], ["Petrobras"], "Título de teste sobre ações de petroleira", horas=1.5),
        _a(4, "economia", "brasil", ["juros", "copom", "inflacao"], ["Banco Central"], "Título de teste sobre juros", horas=2),
        _a(5, "politica", "brasil", ["fiscal", "congresso", "orcamento"], ["Congresso"], "Título de teste de checagem de boato", veredito="falso", formato="checagem", horas=3),
        _a(6, "economia", "mundo", ["fed", "juros", "dolar"], ["Fed"], "Título de teste sobre banco central americano", horas=4),
        _a(7, "tecnologia", "mundo", ["chips", "china", "tarifas"], ["China"], "Título de teste sobre tecnologia e comércio", veredito="parcialmente_confirmado", horas=6),
        _a(8, "empresas", "brasil", ["vale", "minerio", "china"], ["Vale"], "Título de teste sobre mineradora", horas=9),
    ]
