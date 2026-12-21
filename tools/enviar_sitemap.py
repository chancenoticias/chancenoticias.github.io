"""Reenvia os sitemaps ao Google Search Console (convida o Google a rastrear de novo) e mostra o estado de cada um."""
import os, json
from urllib.parse import quote
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

info = json.loads(os.environ["GSC_KEY"])
cred = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/webmasters"])
s = AuthorizedSession(cred)
SITE = quote("https://chancenoticias.com.br/", safe="")
API = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{SITE}/sitemaps"
for sm in ("https://chancenoticias.com.br/sitemap.xml", "https://chancenoticias.com.br/sitemap-news.xml"):
    r = s.put(f"{API}/{quote(sm, safe='')}")
    print("envio", sm, r.status_code, r.text[:200])
# remove envios com endereço errado (ex.: "sitemap-news.xml." com ponto no fim, enviado à mão em 11/12)
for x in (s.get(API).json().get("sitemap") or []):
    if x.get("path", "").endswith("."):
        print("removendo", x["path"], s.delete(f"{API}/{quote(x['path'], safe='')}").status_code)
for x in (s.get(API).json().get("sitemap") or []):
    print(x.get("path"), "| enviado:", x.get("lastSubmitted"), "| lido:", x.get("lastDownloaded"),
          "| erros:", x.get("errors"), "| avisos:", x.get("warnings"),
          "| URLs:", [(c.get("type"), c.get("submitted"), c.get("indexed")) for c in x.get("contents") or []])
