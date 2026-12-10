"""Carteiras teóricas da B3 (Ibovespa por setor de atuação + índices setoriais), usadas para os tickers da página
"Impacto no mercado (B3)". Atualiza no máximo uma vez por semana; se a B3 não responder, fica a última versão salva.
As carteiras mudam a cada 4 meses (1ª segunda-feira de jan, mai e set)."""
import base64
import json
from datetime import timedelta

import requests

from .util import iso, load_json, log, now_utc, parse_iso, save_json

URL = "https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/{}"
ARQ = "b3_setores.json"
SETORIAIS = {"IFNC": "Financeiro", "ICON": "Consumo", "IMAT": "Materiais básicos", "INDX": "Industrial",
             "IEEX": "Energia elétrica", "UTIL": "Utilidade pública", "IMOB": "Imobiliário", "IAGRO": "Agronegócio"}
HEADERS = {"User-Agent": "Mozilla/5.0 (ChanceNoticiasBot/1.0; +https://chancenoticias.github.io)"}


def _num(x):
    try:
        return float(str(x).replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def carteira(indice, segmento="1"):
    q = {"language": "pt-br", "pageNumber": 1, "pageSize": 200, "index": indice, "segment": segmento}
    r = requests.get(URL.format(base64.b64encode(json.dumps(q).encode()).decode()), headers=HEADERS, timeout=30)
    r.raise_for_status()
    out = []
    for i in r.json().get("results") or []:
        cod = (i.get("cod") or "").strip().upper()
        if cod:
            out.append({"cod": cod, "nome": (i.get("asset") or "").strip(), "setor": (i.get("segment") or "").strip(),
                        "peso": _num(i.get("part"))})
    return sorted(out, key=lambda x: -x["peso"])


def atualizar(forcar=False):
    atual = load_json(ARQ, {})
    if not forcar and atual.get("atualizado_em") and now_utc() - parse_iso(atual["atualizado_em"]) < timedelta(days=7):
        return atual
    try:
        ibov = carteira("IBOV", "2")  # segmento 2 = por setor de atuação
        if len(ibov) < 50:
            raise ValueError(f"Ibovespa veio com {len(ibov)} ativos")
        por_setor = {}
        for a in ibov:
            por_setor.setdefault(a["setor"] or "Outros", []).append(a["cod"])
        indices = {}
        for cod, nome in SETORIAIS.items():
            try:
                indices[f"{nome} ({cod})"] = [a["cod"] for a in carteira(cod)][:8]
            except Exception as e:
                log(f"B3: índice {cod} falhou:", repr(e)[:100])
        novo = {"atualizado_em": iso(now_utc()), "ibovespa": [a["cod"] for a in ibov],
                "nomes": {a["cod"]: a["nome"] for a in ibov}, "ibov_por_setor": por_setor, "indices_setoriais": indices}
        save_json(ARQ, novo)
        log(f"B3: carteiras atualizadas ({len(ibov)} ativos no Ibovespa, {len(indices)} índices setoriais)")
        return novo
    except Exception as e:
        log("B3: não consegui baixar as carteiras:", repr(e)[:200])
        return atual


if __name__ == "__main__":
    d = atualizar(forcar=True)
    print(json.dumps({k: d.get(k) for k in ("atualizado_em", "ibov_por_setor", "indices_setoriais")}, ensure_ascii=False, indent=1)[:4000])
