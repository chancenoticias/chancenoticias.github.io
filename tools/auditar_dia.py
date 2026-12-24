"""Auditoria de matérias JÁ publicadas, um dia por vez: confere cada matéria contra as próprias fontes com o revisor.
Não altera nada no site; grava o relatório em data/auditoria/AAAA-MM-DD.json para correção manual.
Uso: python tools/auditar_dia.py [AAAA-MM-DD]   (sem data: o dia mais recente ainda não auditado, antes de hoje)"""
import json, os, re, sys, time
from datetime import datetime, timedelta, timezone
sys.path.insert(0, ".")
import requests
from pipeline.ai import Gemini, AIUnavailable
from pipeline.newsroom import revisar
from pipeline.util import load_json, log

PASTA = "data/auditoria"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}


def dia_brt(iso_):
    return (datetime.fromisoformat(iso_.replace("Z", "+00:00")) - timedelta(hours=3)).strftime("%Y-%m-%d")


def escolher_dia(artigos):
    hoje = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%d")
    feitos = {f[:10] for f in os.listdir(PASTA)} if os.path.isdir(PASTA) else set()
    dias = sorted({dia_brt(a["publicado_em"]) for a in artigos}, reverse=True)
    return next((d for d in dias if d < hoje and d not in feitos), None)


def resolver(url):
    if "news.google.com" not in url:
        return url
    try:
        from googlenewsdecoder import gnewsdecoder
        r = gnewsdecoder(url, interval=1)
        return r.get("decoded_url") if r.get("status") else None
    except Exception:
        return None


def texto_da_pagina(url):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        if r.status_code != 200:
            return ""
        import trafilatura
        return (trafilatura.extract(r.text, favor_precision=True) or "")[:6000]
    except Exception:
        return ""


def material(art):
    out, com_texto = [], 0
    for f in art.get("fontes", [])[:6]:
        item = {"fonte": f.get("nome"), "titulo": f.get("titulo")}
        if com_texto < 3 and f.get("url"):
            u = resolver(f["url"])
            t = texto_da_pagina(u) if u else ""
            if len(t) > 400:
                item["texto_completo"] = t
                com_texto += 1
        out.append(item)
    return out, com_texto


def main():
    artigos = load_json("articles.json", [])
    dia = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else escolher_dia(artigos)
    if not dia:
        print("Nada pendente.")
        return
    do_dia = [a for a in artigos if dia_brt(a["publicado_em"]) == dia]
    so_pendentes = len(sys.argv) > 2 and sys.argv[2] == "pendentes"
    anterior = None
    if so_pendentes:  # refaz só as que o revisor não conseguiu avaliar (IA fora) e junta ao relatório existente
        anterior = json.load(open(f"{PASTA}/{dia}.json", encoding="utf-8"))
        pend = {i["slug"] for i in anterior["itens"] if i["decisao"] == "pendente"
                or any("revisor indispon" in str(p) for p in i["problemas"])}
        do_dia = [a for a in do_dia if a["slug"] in pend]
    print(f"Auditoria de {dia}: {len(do_dia)} matérias")
    ai = Gemini({})
    itens, cont = [], {"publicar": 0, "corrigido": 0, "barrar": 0, "erro": 0}
    for a in do_dia:
        mat, n = material(a)
        texto = {f"{k}_{l}": a[l].get(k) for l in ("pt", "en") for k in a[l]}
        nota = (f"ATENÇÃO: esta matéria JÁ FOI PUBLICADA em {a['publicado_em']}; a data acima é a da publicação. "
                + ("O material abaixo tem só os títulos das fontes (o texto completo não pôde ser lido): aponte erro grave SÓ "
                   "com evidência clara — contradição interna, ticker ou empresa trocada, data impossível, fato de outro ano, "
                   "título que o corpo não sustenta. Falta de detalhe nos títulos NÃO é erro." if n == 0 else ""))
        try:
            dec, probs, novo = revisar(ai, mat, {"veredito": a.get("veredito")}, texto, {"empresa": a.get("empresa")},
                                       agora=datetime.fromisoformat(a["publicado_em"].replace("Z", "+00:00")), nota=nota)
        except AIUnavailable as e:
            print("IA indisponível, parando:", str(e)[:120])
            break
        except Exception as e:
            cont["erro"] += 1
            print("  erro:", a["slug"][-6:], repr(e)[:120])
            continue
        if dec == "barrar" and any("revisor indispon" in p for p in probs):
            dec = "pendente"
        cont[dec] = cont.get(dec, 0) + 1
        graves = [p for p in probs if p.startswith("[grave")]
        print(f"  {dec:9} textos={n} {a['pt']['titulo'][:80]}")
        for p in graves:
            print("      ", p[:220])
        if graves or dec != "publicar":
            corr = {k: v for k, v in novo.items() if texto.get(k) != v}
            itens.append({"slug": a["slug"], "titulo": a["pt"]["titulo"], "decisao": dec, "textos_lidos": n,
                          "problemas": probs, "correcoes_sugeridas": corr})
        time.sleep(2)
    if sum(cont.values()) == 0:
        return
    if anterior:
        feitos = {i["slug"] for i in itens} | {a["slug"] for a in do_dia[:sum(cont.values())]}
        itens = [i for i in anterior["itens"] if i["slug"] not in feitos] + itens
        c = {}
        for i in itens:
            c[i["decisao"]] = c.get(i["decisao"], 0) + 1
        cont = {**c, "publicar": anterior["total"] - len(itens)}
        do_dia = [None] * anterior["total"]
    os.makedirs(PASTA, exist_ok=True)
    with open(f"{PASTA}/{dia}.json", "w", encoding="utf-8") as f:
        json.dump({"dia": dia, "total": len(do_dia), "contagem": cont, "itens": itens}, f, ensure_ascii=False, indent=1)
    print("Resumo:", cont)


if __name__ == "__main__":
    main()
