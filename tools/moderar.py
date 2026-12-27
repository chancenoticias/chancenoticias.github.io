"""Moderação dos comentários do Instagram do Chance (posts dos últimos 30 dias).
Remove só violação clara da política (chancenoticias.com.br/comentarios.html), avisa no post e registra em data/moderacao.json."""
import json, os, sys, time
import requests
sys.path.insert(0, ".")
from pipeline.ai import Gemini

IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
T = "".join(os.environ["IG_TOKEN"].split())
LOG = "data/moderacao.json"
POLITICA = "chancenoticias.com.br/comentarios.html"


def get(path, **p):
    p["access_token"] = T
    return requests.get(f"{API}/{path}", params=p, timeout=30).json()


def main():
    log = json.load(open(LOG)) if os.path.exists(LOG) else {"vistos": [], "removidos": []}
    vistos = set(log["vistos"])
    novos = []
    limite = time.time() - 30 * 86400
    for m in get(f"{IG}/media", fields="id,timestamp,caption", limit=30).get("data", []):
        if time.mktime(time.strptime(m["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")) < limite:
            continue
        for c in get(f"{m['id']}/comments", fields="id,text,username,replies{id,text,username}", limit=100).get("data", []):
            for x in [c] + (c.get("replies", {}).get("data") or []):
                if x["id"] not in vistos and x.get("username") != "chancenoticias":
                    novos.append({"post": m["id"], "legenda": (m.get("caption") or "")[:200], **x})
    print("comentários novos:", len(novos))
    if novos:
        ai = Gemini({})
        prompt = f"""Você modera os comentários do perfil de notícias CHANCE no Instagram. Política: remover SÓ violação CLARA de:
ofensa pessoal (xingamento ou ataque a pessoa, incluindo autoridades, jornalistas e leitores), discurso de ódio, ameaça ou
incitação à violência, golpe ou promessa de ganho fácil (investimento milagroso, sinais, pirâmide, pedido de dinheiro), spam
ou link suspeito, exposição de dados pessoais, conteúdo sexual ou ilegal.
NUNCA remover: discordância, crítica (ao governo, à oposição, a empresas ou ao Chance), ironia sem ofensa, correção, pergunta,
opinião política de qualquer lado. Na dúvida, NÃO remova.

Comentários:
{json.dumps([{'id': n['id'], 'texto': n.get('text', '')} for n in novos], ensure_ascii=False)}

Devolva JSON: {{"remover": [{{"id": "...", "motivo": "categoria da política, curta"}}]}}"""
        r, _ = ai.ask(prompt, tarefa="moderacao")
        remover = {x["id"]: x.get("motivo", "") for x in (r or {}).get("remover", []) if isinstance(x, dict)}
        for n in novos:
            if n["id"] in remover:
                d = requests.delete(f"{API}/{n['id']}", params={"access_token": T}, timeout=30).json()
                ok = d.get("success")
                if ok:
                    requests.post(f"{API}/{n['post']}/comments", data={"message": f"@{n['username']}, um comentário foi removido por não seguir nossa política de comentários ({remover[n['id']]}). Entenda: {POLITICA}", "access_token": T}, timeout=30)
                log["removidos"].append({"em": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "usuario": n.get("username"),
                                         "texto": n.get("text"), "motivo": remover[n["id"]], "removido": bool(ok)})
                print("removido:" if ok else "falha ao remover:", n.get("username"), "|", remover[n["id"]])
            vistos.add(n["id"])
    log["vistos"] = sorted(vistos)[-5000:]
    log["removidos"] = log["removidos"][-500:]
    json.dump(log, open(LOG, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
