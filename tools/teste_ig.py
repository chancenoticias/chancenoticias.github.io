"""Confere se o IG_TOKEN funciona: mostra a conta e se pode publicar (não publica nada)."""
import os, requests
t = os.environ.get("IG_TOKEN", "").strip()
if not t:
    raise SystemExit("IG_TOKEN ausente")
r = requests.get("https://graph.instagram.com/me", params={"fields": "user_id,username,account_type,media_count", "access_token": t}, timeout=20)
print("conta:", r.status_code, r.text[:300])
r = requests.get("https://graph.instagram.com/me/content_publishing_limit", params={"fields": "quota_usage,config", "access_token": t}, timeout=20)
print("cota de publicação:", r.status_code, r.text[:300])
