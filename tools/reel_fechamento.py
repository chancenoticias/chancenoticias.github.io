"""Reel diário do fechamento (sem IA): números do fechamento do Chance em vídeo vertical, com o tema musical.
Uso: python tools/reel_fechamento.py  (gera e publica se houver fechamento de hoje ainda não postado)."""
import json, os, subprocess, sys, time
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "tools")
import requests
from PIL import Image, ImageDraw, ImageEnhance
from reel import F, W, H, FPS, LARANJA, _camada, _wrap
from instagram import API, IG, RAW, _container, _esperar

BRT = timezone(timedelta(hours=-3))
LOG = "data/instagram.json"


def montar(art, destino):
    m, d = art["mercado"], datetime.fromisoformat(art["mercado"]["data"])
    tab = m["tabela"]
    br = [r for r in tab if r["simbolo"] in ("^BVSP", "USDBRL")]
    fora = [r for r in tab if r["simbolo"] in ("^GSPC", "^IXIC", "^DJI", "^STOXX", "^GDAXI", "^FTSE", "^N225", "^HSI")][:6]
    tmp = "/tmp/reelf"; os.makedirs(tmp, exist_ok=True)
    # fundo neutro desenhado (sem foto: nada de bandeira ou marca de bolsa estrangeira atrás dos números do Brasil)
    bg = Image.new("RGB", (2 * W, 2 * H))
    px = ImageDraw.Draw(bg)
    for yy in range(2 * H):
        k = yy / (2 * H)
        px.line([(0, yy), (2 * W, yy)], fill=(int(12 + 10 * k), int(18 + 14 * k), int(32 + 26 * k)))
    for xx in range(0, 2 * W, 80):
        px.line([(xx, 0), (xx, 2 * H)], fill=(28, 36, 56))
    for yy in range(0, 2 * H, 80):
        px.line([(0, yy), (2 * W, yy)], fill=(28, 36, 56))
    bg.save(f"{tmp}/bg.png")
    cam = []

    def cartao(titulo, linhas, dur):
        im, dr = _camada()
        dr.text((48, 170), titulo, font=F("Bold", 34), fill=LARANJA)
        yy = 250
        for nome, valor, pct, sobe in linhas:
            dr.text((48, yy), nome, font=F("Bold", 34), fill="white")
            dr.text((48, yy + 46), valor, font=F("Regular", 30), fill=(220, 220, 220))
            cor = (60, 200, 120) if sobe else (240, 90, 80)
            dr.text((W - 48 - dr.textlength(pct, font=F("Bold", 40)), yy + 18), pct, font=F("Bold", 40), fill=cor)
            yy += 118
        cam.append((im, dur))
    # abertura
    im, dr = _camada()
    logo = Image.open("static/icons/icon-192.png").convert("RGBA").resize((60, 60)); im.paste(logo, (40, 60), logo)
    dr.text((112, 74), "CHANCE Notícias", font=F("Bold", 26), fill="white")
    dr.rounded_rectangle((40, H // 2 - 140, 40 + dr.textlength("FECHAMENTO DO DIA", font=F("Bold", 24)) + 28, H // 2 - 98), radius=6, fill=LARANJA)
    dr.text((54, H // 2 - 135), "FECHAMENTO DO DIA", font=F("Bold", 24), fill="white")
    ib = next(r for r in br if r["simbolo"] == "^BVSP")
    for i, l in enumerate(_wrap(dr, f"Ibovespa {'sobe' if ib['sobe'] else 'cai'} {ib['pct'].lstrip('+-')} em {d.strftime('%d/%m')}", F("Bold", 54), 620)):
        dr.text((40, H // 2 - 70 + i * 72), l, font=F("Bold", 54), fill="white")
    cam.append((im, 4.0))
    cartao("NO BRASIL", [(r["nome_pt"], r["valor"], r["pct"], r["sobe"]) for r in br], 4.5)
    if fora:
        cartao("LÁ FORA", [(r["nome_pt"], r["valor"], r["pct"], r["sobe"]) for r in fora], 5.5)
    if m.get("altas") or m.get("baixas"):
        cartao("DESTAQUES DO IBOVESPA", [(a["ticker"], "alta", a["pct"], True) for a in m.get("altas", [])[:3]] +
               [(a["ticker"], "baixa", a["pct"], False) for a in m.get("baixas", [])[:3]], 5.0)
    im, dr = _camada()
    logo = Image.open("static/icons/icon-192.png").convert("RGBA").resize((120, 120)); im.paste(logo, (W // 2 - 60, H // 2 - 220), logo)
    for txt, f, yy in (("Siga @chancenoticias", F("Bold", 46), H // 2 - 50), ("Fechamento todo dia útil", F("Bold", 32), H // 2 + 20),
                       ("Dados: Yahoo Finanças e brapi", F("Regular", 24), H // 2 + 70)):
        dr.text(((W - dr.textlength(txt, font=f)) // 2, yy), txt, font=f, fill="white")
    cam.append((im, 3.5))
    total = sum(dd for _, dd in cam)
    ent, fil, t = ["-i", f"{tmp}/bg.png"], [f"[0]zoompan=z='min(zoom+0.0003,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(total * FPS)}:s={W}x{H}:fps={FPS}[v0]"], 0.0
    for i, (im, dd) in enumerate(cam, 1):
        im.save(f"{tmp}/c{i}.png"); ent += ["-i", f"{tmp}/c{i}.png"]
        fil.append(f"[v{i-1}][{i}]overlay=enable='between(t,{t:.2f},{t + dd:.2f})'[v{i}]"); t += dd
    n = len(cam)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error"] + ent + ["-i", "tools/audio/tema.m4a", "-filter_complex", ";".join(fil),
                    "-map", f"[v{n}]", "-map", f"{n + 1}:a", "-af", f"volume=1.4,alimiter=limit=0.9,afade=t=out:st={total - 1.2}:d=1.2",
                    "-t", f"{total}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-r", str(FPS),
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", destino], check=True)


def legenda(art):
    m = art["mercado"]
    ib = next(r for r in m["tabela"] if r["simbolo"] == "^BVSP")
    linhas = [f"FECHAMENTO DO DIA ({datetime.fromisoformat(m['data']).strftime('%d/%m')})", "",
              "📌 Siga @chancenoticias: abertura, fechamento e geopolítica todo dia.", ""]
    linhas += [f"{r['nome_pt']}: {r['valor']} ({r['pct']})" for r in m["tabela"][:8]]
    linhas += ["", "Matéria completa: link na bio 👆", "",
               "#ibovespa #dolar #bolsadevalores #mercadofinanceiro #b3 #investimentos #economia"]
    return "\n".join(linhas)


if __name__ == "__main__":
    hoje = datetime.now(BRT).date().isoformat()
    arts = [a for a in json.load(open("data/articles.json")) if a["id"] == f"fechamento-{hoje}"]
    feitos = json.load(open(LOG)) if os.path.exists(LOG) else []
    if not arts or any(f.get("slug") == f"fechamento-{hoje}" for f in feitos):
        sys.exit(print("nada a fazer (sem fechamento de hoje ou já postado)"))
    art = arts[0]
    os.makedirs("static/ig", exist_ok=True)
    destino = f"static/ig/fechamento-{hoje}.mp4"
    if sys.argv[1:] == ["gerar"]:
        montar(art, destino); print("gerado:", destino); sys.exit()
    t = "".join(os.environ["IG_TOKEN"].split())
    url = RAW + destino
    if not _esperar(url):
        sys.exit("vídeo não acessível")
    cid = _container(t, {"media_type": "REELS", "video_url": url, "caption": legenda(art), "share_to_feed": "true"}, 40)
    if not cid:
        sys.exit("não foi possível criar o Reel")
    r = requests.post(f"{API}/{IG}/media_publish", data={"creation_id": cid, "access_token": t}, timeout=60).json()
    if "id" not in r:
        sys.exit(f"falha ao publicar: {r}")
    feitos.append({"slug": f"fechamento-{hoje}", "media_id": r["id"], "formato": "reel", "foto": "fechamento",
                   "em": datetime.now(timezone.utc).isoformat()})
    json.dump(feitos, open(LOG, "w"), ensure_ascii=False, indent=1)
    print("publicado:", r["id"])
