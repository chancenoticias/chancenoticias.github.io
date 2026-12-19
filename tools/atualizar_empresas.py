"""Baixa da B3 a lista de companhias listadas (nome + códigos de negociação) e grava em config/b3_empresas.json.
Fonte: sistema de empresas listadas da B3 (público). Roda no GitHub Actions (mensal)."""
import base64, json, sys, time
import requests

URL = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/"
H = {"User-Agent": "Mozilla/5.0"}


def call(rota, params):
    b = base64.b64encode(json.dumps(params).encode()).decode()
    for t in range(4):
        try:
            r = requests.get(URL + rota + "/" + b, headers=H, timeout=30)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(3 * (t + 1))
    return None


def main():
    emissores, pag = [], 1
    while True:
        r = call("GetInitialCompanies", {"language": "pt-br", "pageNumber": pag, "pageSize": 120})
        if not r or not r.get("results"):
            break
        emissores += r["results"]
        if pag >= r.get("page", {}).get("totalPages", 1):
            break
        pag += 1
    print("emissores:", len(emissores))
    out = []
    for i, e in enumerate(emissores):
        det = call("GetDetail", {"codeCVM": e.get("codeCVM"), "language": "pt-br"}) or {}
        cods = sorted({c.get("code") for c in (det.get("otherCodes") or []) if c.get("code")})
        if not cods:
            continue
        out.append({"codigo": e.get("issuingCompany"), "pregao": (e.get("tradingName") or "").strip(),
                    "razao": (e.get("companyName") or "").strip(), "tickers": cods})
        if i % 50 == 0:
            print(i, e.get("issuingCompany"), cods)
        time.sleep(0.2)
    if len(out) < 200:
        sys.exit(f"lista curta demais ({len(out)}); não grava")
    json.dump(sorted(out, key=lambda x: x["codigo"]), open("config/b3_empresas.json", "w"), ensure_ascii=False, indent=0)
    print("gravadas:", len(out))


if __name__ == "__main__":
    main()
