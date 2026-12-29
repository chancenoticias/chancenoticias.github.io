"""Publica a Abertura escrita pelo Claude. Uso: python tools/publicar_abertura.py data/abertura/AAAA-MM-DD-texto.json
O texto tem titulo_pt, linha_fina_pt, corpo_pt, titulo_en, linha_fina_en, corpo_en. Confere cada número contra os dados."""
import json, re, sys
sys.path.insert(0, ".")
from pipeline.util import iso, now_utc

arq = sys.argv[1]
texto = json.load(open(arq))
d = arq.split("/")[-1][:10]
dados = json.load(open(f"data/abertura/{d}-dados.json"))
num = lambda s: set(re.findall(r"\d+(?:\.\d{3})*,\d+", s))
validos = set()
for r in dados["tabela"]:
    validos |= num(r["valor"]) | num(r["pct"])
validos |= num(json.dumps(dados["destaques"] + dados["agenda_oficial"] + dados["manchetes_agenda"], ensure_ascii=False))
todo = " ".join([texto["titulo_pt"], texto["linha_fina_pt"]] + texto["corpo_pt"])
fora = sorted(num(todo) - validos)
if fora:
    sys.exit(f"NÃO PUBLICADA: números fora dos dados: {fora}")
if re.search(r"encerrou fechad|está em negociação em", todo):
    sys.exit("NÃO PUBLICADA: construção proibida no texto")
arts = json.load(open("data/articles.json"))
arts = [a for a in arts if a["id"] != f"abertura-{d}"]
fontes = [{"nome": "Yahoo Finanças (cotações, dados não oficiais)", "titulo": "Cotações", "url": "https://finance.yahoo.com/", "tipo": "checagem"}]
if dados["agenda_oficial"]:
    fontes.append({"nome": "IBGE", "titulo": "Calendário de divulgações", "url": "https://www.ibge.gov.br/calendario-indicadores-novoportal.html", "tipo": "oficial"})
fontes += [{"nome": "Chance", "titulo": x["titulo"], "url": f"https://chancenoticias.com.br/materia/{x['slug']}.html", "tipo": "noticia"}
           for x in dados["destaques"]][:8]
agora = iso(now_utc())
art = {"id": f"abertura-{d}", "slug": f"abertura-do-dia-{d}", "publicado_em": agora, "atualizado_em": agora,
       "tema": "mercados", "regiao": "brasil", "relevancia": 8, "tipo": "fato_simples", "formato": "abertura",
       "veredito": "dados", "nivel_checagem": 1,
       "pt": {k: texto[k + "_pt"] for k in ("titulo", "linha_fina", "corpo")},
       "en": {k: texto[k + "_en"] for k in ("titulo", "linha_fina", "corpo")},
       "chapeu": {"pt": "Abertura do dia", "en": "Morning brief"},
       "tags": ["abertura", "agenda", "ibovespa", "dolar", "bolsas"], "entidades": [], "foto": None, "fontes": fontes,
       "comentario": None,
       "mercado": {"tabela": dados["tabela"], "altas": [], "baixas": [], "hora": dados["hora"], "data": d,
                   "titulo_pt": "Cotações às", "titulo_en": "Prices at"}}
for lg in ("pt", "en"):
    art[lg].update({"por_que_importa": None, "o_que_nao_se_confirmou": [], "sabemos": [], "em_aberto": [], "anote": [],
                    "entenda": [], "contexto": []})
arts.append(art)
json.dump(arts, open("data/articles.json", "w"), ensure_ascii=False, indent=1)
st = json.load(open("data/state.json")); st["abertura_dia"] = d; json.dump(st, open("data/state.json", "w"), ensure_ascii=False, indent=1)
print("publicada:", art["pt"]["titulo"])
