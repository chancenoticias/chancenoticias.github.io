"""Relatório do Instagram do Chance: seguidores, alcance e desempenho de cada post."""
import os, requests
IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
T = "".join(os.environ["IG_TOKEN"].split())
g = lambda path, **p: requests.get(f"{API}/{path}", params={**p, "access_token": T}, timeout=30).json()
c = g(IG, fields="followers_count,media_count")
print("seguidores:", c.get("followers_count"), "| posts:", c.get("media_count"))
r = g(f"{IG}/insights", metric="reach,accounts_engaged,profile_views,website_clicks", period="day", metric_type="total_value", since=int(__import__('time').time()) - 7 * 86400)
for x in r.get("data", []):
    print(x["name"], "(7 dias):", x.get("total_value", {}).get("value"))
for m in g(f"{IG}/media", fields="id,timestamp,caption,like_count,comments_count", limit=20).get("data", []):
    ins = {x["name"]: x["values"][0]["value"] for x in g(f"{m['id']}/insights", metric="reach,saved,shares,total_interactions").get("data", [])}
    print(m["timestamp"][:10], "| alcance", ins.get("reach"), "| curtidas", m.get("like_count"), "| comentários", m.get("comments_count"),
          "| salvos", ins.get("saved"), "| compartilh.", ins.get("shares"), "|", (m.get("caption") or "").split("\n")[0][:70])
