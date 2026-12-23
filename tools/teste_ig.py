"""Confere se o IG_TOKEN funciona com a conta do Chance (não publica nada)."""
import os, requests
t = "".join(os.environ.get("IG_TOKEN", "").split())
IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
print("token: tamanho", len(t))
r = requests.get(f"{API}/me", params={"fields": "id,name", "access_token": t}, timeout=20)
print("dono do token:", r.status_code, r.text[:200])
r = requests.get(f"{API}/{IG}", params={"fields": "username,name,media_count", "access_token": t}, timeout=20)
print("conta:", r.status_code, r.text[:250])
r = requests.get(f"{API}/{IG}/content_publishing_limit", params={"fields": "quota_usage,config", "access_token": t}, timeout=20)
print("cota de publicação:", r.status_code, r.text[:250])
