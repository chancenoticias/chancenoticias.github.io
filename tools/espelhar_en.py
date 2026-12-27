"""Traduz para o EN campos corrigidos à mão no PT. Lê data/espelhar_en.json: {"<slug ou fim do slug>": ["corpo", "titulo", ...]}.
Aplica em data/articles.json e esvazia a fila."""
import json, sys
sys.path.insert(0, ".")
from pipeline.ai import Gemini, AIUnavailable

FILA = "data/espelhar_en.json"
fila = json.load(open(FILA))
arts = json.load(open("data/articles.json"))
ai = Gemini({})
restante = {}
for chave, campos in fila.items():
    a = next((x for x in arts if x["slug"].endswith(chave)), None)
    if not a:
        continue
    pt = {c: a["pt"].get(c) for c in campos}
    prompt = ("Translate these Portuguese news fields into clear, natural English (AP style, Brazilian context kept). "
              "Keep exactly the same JSON keys and structure (lists stay lists, objects keep their keys; translate only text values, "
              "keep dates and 'quando' unchanged). Do not add or remove any fact.\n\n" + json.dumps(pt, ensure_ascii=False))
    try:
        r, _ = ai.ask(prompt, tarefa="traducao")
    except AIUnavailable:
        restante[chave] = campos; continue
    ok = isinstance(r, dict) and all(c in r and type(r[c]) is type(pt[c]) for c in campos if pt[c] is not None)
    if not ok:
        restante[chave] = campos; print("falhou:", chave); continue
    for c in campos:
        a["en"][c] = r[c]
    print("ok:", chave, campos)
json.dump(arts, open("data/articles.json", "w"), ensure_ascii=False, indent=1)
json.dump(restante, open(FILA, "w"), ensure_ascii=False, indent=1)
