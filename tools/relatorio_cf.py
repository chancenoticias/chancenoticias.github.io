"""Relatório do Cloudflare Web Analytics (RUM) — imprime no log, não grava nada no repositório (repo é público).
Uso: CF_API_TOKEN=... python tools/relatorio_cf.py [dias]"""
import os, sys, json, requests
from datetime import datetime, timedelta, timezone

TOKEN = os.environ["CF_API_TOKEN"]
H = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
DIAS = int(sys.argv[1]) if len(sys.argv) > 1 else 7
API = "https://api.cloudflare.com/client/v4"

conta = os.environ.get("CF_ACCOUNT_ID", "").strip()
if not conta:  # descobre a conta: lista de contas ou, se o token não puder, pela zona do site
    for url in (f"{API}/accounts", f"{API}/zones"):
        r = requests.get(url, headers=H, timeout=30).json()
        res = r.get("result") or []
        if res:
            conta = res[0]["id"] if url.endswith("accounts") else res[0]["account"]["id"]
            break
        print(f"{url.rsplit('/',1)[1]}: sem acesso ({(r.get('errors') or [{}])[0].get('message', 'lista vazia')})")
if not conta:
    print("Não deu para descobrir a conta: definir a variável CF_ACCOUNT_ID."); sys.exit(1)
print("Conta encontrada.")

fim = datetime.now(timezone.utc)
ini = fim - timedelta(days=DIAS)
f = {"datetime_geq": ini.strftime("%Y-%m-%dT%H:%M:%SZ"), "datetime_leq": fim.strftime("%Y-%m-%dT%H:%M:%SZ")}


def gql(dims, dataset="rumPageloadEventsAdaptiveGroups", campos="count sum { visits }", limite=500, ordem=None):
    ordem = ordem or ["count_DESC"]
    q = """query($a:String!,$f:AccountRumPageloadEventsAdaptiveGroupsFilter_InputObject){viewer{accounts(filter:{accountTag:$a}){
      %s(limit:%d, filter:$f, orderBy:%s){ %s %s } }}}""" % (dataset, limite, json.dumps(ordem).replace('"', ''), campos, ("dimensions{ " + " ".join(dims) + " }") if dims else "")
    if dataset != "rumPageloadEventsAdaptiveGroups":
        q = q.replace("AccountRumPageloadEventsAdaptiveGroupsFilter_InputObject", "AccountRumPerformanceEventsAdaptiveGroupsFilter_InputObject")
    r = requests.post(f"{API}/graphql", headers=H, json={"query": q, "variables": {"a": conta, "f": f}}, timeout=60).json()
    if r.get("errors"):
        return None, r["errors"][0].get("message")
    return r["data"]["viewer"]["accounts"][0][dataset], None


def tabela(titulo, dims, limite=30):
    linhas, erro = gql(dims, limite=limite)
    print(f"\n=== {titulo} ===")
    if erro:
        print("  (indisponível:", erro, ")"); return
    for l in linhas:
        d = l.get("dimensions") or {}
        print(f"  {l['sum']['visits']:>5} visitas {l['count']:>5} págs  | " + " | ".join(str(d.get(k) or '-') for k in dims))


print(f"Período: {ini:%d/%m %H:%M} a {fim:%d/%m %H:%M} UTC ({DIAS} dias)")
tot, erro = gql([], limite=1)
if erro:
    print("Erro:", erro); sys.exit(1)
print(f"TOTAL: {tot[0]['sum']['visits'] if tot else 0} visitas, {tot[0]['count'] if tot else 0} páginas vistas")
tabela("Por dia", ["date"], 60)
tabela("Por país", ["countryName"])
tabela("Por origem (referer)", ["refererHost"])
tabela("Páginas", ["requestPath"], 50)
tabela("Navegador / versão / sistema / dispositivo", ["userAgentBrowser", "userAgentOS", "deviceType"], 50)
tabela("País x origem x dispositivo", ["countryName", "refererHost", "deviceType"], 50)
tabela("Detalhe (para separar robôs): país, sistema, navegador, página", ["countryName", "userAgentOS", "userAgentBrowser", "requestPath"], 100)
tabela("Por hora (UTC)", ["datetimeHour"], 200)
