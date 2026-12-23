"""Confere se o IG_TOKEN funciona: mostra a conta e se pode publicar (não publica nada)."""
import os, requests
t = "".join(os.environ.get("IG_TOKEN", "").split())
if not t:
    raise SystemExit("IG_TOKEN ausente")
print("token: tamanho", len(t), "começa com", t[:4] + "…")
for host in ("https://graph.instagram.com", "https://graph.facebook.com/v21.0"):
    r = requests.get(f"{host}/me", params={"fields": "id,name,username,user_id", "access_token": t}, timeout=20)
    print(host, "me:", r.status_code, r.text[:250])
r = requests.get("https://graph.facebook.com/v21.0/me/accounts", params={"fields": "name,instagram_business_account{id,username}", "access_token": t}, timeout=20)
print("paginas/IG:", r.status_code, r.text[:300])
r = requests.get("https://graph.facebook.com/v21.0/me", params={"fields": "instagram_business_account,businesses{name,instagram_business_accounts{id,username}}", "access_token": t}, timeout=20)
print("negocios/IG:", r.status_code, r.text[:300])
