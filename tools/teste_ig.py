"""Confere o IG_TOKEN: conta, métricas e acesso a comentários (não publica nada)."""
import os, requests
t = "".join(os.environ.get("IG_TOKEN", "").split())
IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
print("token: tamanho", len(t))
r = requests.get(f"{API}/{IG}", params={"fields": "username,followers_count,follows_count,media_count", "access_token": t}, timeout=20)
print("conta:", r.status_code, r.text[:250])
r = requests.get(f"{API}/{IG}/insights", params={"metric": "reach", "period": "day", "access_token": t}, timeout=20)
print("metricas:", r.status_code, r.text[:250])
m = requests.get(f"{API}/{IG}/media", params={"fields": "id,comments_count,like_count", "limit": 3, "access_token": t}, timeout=20).json()
print("posts:", str(m)[:250])
if m.get("data"):
    r = requests.get(f"{API}/{m['data'][0]['id']}/comments", params={"fields": "id,text,username", "access_token": t}, timeout=20)
    print("comentarios:", r.status_code, r.text[:250])
