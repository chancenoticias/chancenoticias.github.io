"""Relatório do Google Search Console via API (conta de serviço, só leitura). Imprime no log; nada vai para o repositório.
Uso: GSC_KEY='<json>' python tools/relatorio_gsc.py [dias] [urls_para_inspecionar...]"""
import os, sys, json
from datetime import date, timedelta
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

info = json.loads(os.environ["GSC_KEY"])
cred = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
s = AuthorizedSession(cred)
API = "https://searchconsole.googleapis.com/webmasters/v3"
print("Conta de serviço:", info.get("client_email"))

r = s.get(f"{API}/sites").json()
sites = [x["siteUrl"] for x in r.get("siteEntry", [])]
print("Propriedades acessíveis:", sites or r)
if not sites:
    print("\nNENHUMA propriedade: falta adicionar o e-mail da conta de serviço como usuário no Search Console.")
    sys.exit(0)
site = next((x for x in sites if x.startswith("sc-domain:")), sites[0])
print("Usando:", site)

dias = int(sys.argv[1]) if len(sys.argv) > 1 else 28
fim = date.today()
ini = fim - timedelta(days=dias)


def consulta(dims, limite=50, fresh=True):
    body = {"startDate": ini.isoformat(), "endDate": fim.isoformat(), "dimensions": dims, "rowLimit": limite}
    if fresh:
        body["dataState"] = "all"  # inclui os dados preliminares dos últimos dias
    from urllib.parse import quote
    r = s.post(f"{API}/sites/{quote(site, safe='')}/searchAnalytics/query", json=body).json()
    if "error" in r:
        return None, r["error"].get("message")
    return r.get("rows", []), None


def tabela(titulo, dims, limite=50):
    rows, erro = consulta(dims, limite)
    print(f"\n=== {titulo} ===")
    if erro:
        print("  erro:", erro); return
    if not rows:
        print("  (sem dados)"); return
    for x in rows:
        print(f"  {x['impressions']:>6} impr {x['clicks']:>4} cliques  pos {x['position']:5.1f}  | " + " | ".join(x.get("keys", [])))


print(f"Período: {ini} a {fim} (inclui dados preliminares)")
tot, erro = consulta([], 1)
if tot:
    t = tot[0]; print(f"TOTAL: {t['impressions']} impressões, {t['clicks']} cliques, CTR {t['ctr']*100:.1f}%, posição média {t['position']:.1f}")
else:
    print("TOTAL:", erro or "sem dados")
tabela("Por dia", ["date"], 60)
tabela("Buscas (o que as pessoas digitaram)", ["query"], 60)
tabela("Páginas", ["page"], 60)
tabela("Países", ["country"], 20)
tabela("Dispositivos", ["device"], 5)
tabela("Busca x página", ["query", "page"], 80)

# inspeção de URLs: situação de indexação página a página (até 20 por execução para não gastar cota)
from urllib.parse import quote
urls = sys.argv[2:] or []
if not urls:
    rows, _ = consulta(["page"], 10)
    urls = [x["keys"][0] for x in rows or []]
    urls += ["https://chancenoticias.com.br/", "https://chancenoticias.com.br/en/"]
print("\n=== Inspeção de indexação ===")
for u in urls[:20]:
    r = s.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", json={"inspectionUrl": u, "siteUrl": site}).json()
    ix = (r.get("inspectionResult") or {}).get("indexStatusResult") or {}
    if "error" in r:
        print("  erro:", u, r["error"].get("message")); continue
    print(f"  {ix.get('verdict','?'):8} | {ix.get('coverageState','?')} | rastreio {ix.get('lastCrawlTime','-')[:10]} | canônica Google: {ix.get('googleCanonical','-')} | {u}")
