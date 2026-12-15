"""Verifica o site para a conta de serviço via Site Verification API (método META).
Uso: python tools/verificar_gsc.py token   -> imprime a meta tag a colocar no site
     python tools/verificar_gsc.py confirmar -> confirma (depois da meta no ar)"""
import os, sys, json
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

info = json.loads(os.environ["GSC_KEY"])
cred = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/siteverification"])
s = AuthorizedSession(cred)
API = "https://www.googleapis.com/siteVerification/v1"
SITE = {"type": "SITE", "identifier": "https://chancenoticias.com.br/"}
if sys.argv[1] == "adicionar":  # inclui a propriedade na lista do Search Console da conta de serviço
    from urllib.parse import quote
    c2 = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/webmasters"])
    s2 = AuthorizedSession(c2)
    r = s2.put("https://searchconsole.googleapis.com/webmasters/v3/sites/" + quote("https://chancenoticias.com.br/", safe=""))
    print("ADICIONAR:", r.status_code, r.text[:300])
    print("SITES:", s2.get("https://searchconsole.googleapis.com/webmasters/v3/sites").text[:500])
    sys.exit(0)
if sys.argv[1] == "token":
    r = s.post(f"{API}/token", json={"site": SITE, "verificationMethod": "META"}).json()
    print("META:", r.get("token") or r)
else:
    r = s.post(f"{API}/webResource?verificationMethod=META", json={"site": SITE}).json()
    print("RESULTADO:", json.dumps(r)[:600])
