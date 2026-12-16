"""Testa cada IA da fila com um pedido curto e imprime o resultado (sem mostrar chaves)."""
import os, sys, time, json
sys.path.insert(0, ".")
from pipeline.ai import Gemini as AI
ai = AI({})
p = 'Responda em JSON: {"ok": true, "capital_do_brasil": "..."}'
for nome, f in [("Cloudflare", lambda: ai._ask_cf(p, "", True, 0.1)), ("Groq", lambda: ai._ask_groq(p, "", True, 0.1))]:
    t = time.time()
    try:
        print(nome, "OK", round(time.time() - t, 1), "s:", json.dumps(f(), ensure_ascii=False)[:200])
    except Exception as e:
        print(nome, "FALHOU:", str(e)[:300])
