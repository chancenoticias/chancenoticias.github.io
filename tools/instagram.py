"""Publica no Instagram (@chancenoticias) a coluna Tabuleiro geopolítico mais recente ainda não postada.
Gera a imagem (1080x1350) e a legenda, sobe a imagem para o repositório (URL pública), e publica pela API da Meta.
Uso: python tools/instagram.py gerar   -> só gera imagem/legenda (static/ig/)
     python tools/instagram.py publicar -> publica a imagem já enviada ao repositório e registra em data/instagram.json"""
import json, os, sys, time, re
import requests, yaml
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
RAW = "https://raw.githubusercontent.com/chancenoticias/chancenoticias.github.io/main/"
LOG = "data/instagram.json"
FOTO_TEMA = [(r"chip|semicondut|tecnolog|nvidia", "chips-semicondutores.jpg"), (r"petr[óo]leo|ormuz|brent|opep", "navio-petroleiro.jpg"),
             (r"china|pequim|xi ", "pequim.jpg"), (r"r[úu]ssia|kremlin|ucr[âa]nia|putin", "kremlin.jpg"),
             (r"fed\b|juro|tesouro americano|treasur", "federal-reserve.jpg"), (r"soja|agro|gr[ãa]o", "colheita-graos.jpg"),
             (r"tarifa|com[ée]rcio|exporta", "porto-conteineres.jpg"), (r"bce|europ", "banco-central-europeu.jpg"),
             (r"selic|copom|banco central", "banco-central-brasil.jpg")]


def carregar():
    colunas = [c for c in json.load(open("data/colunas.json")) if c.get("status") == "publicada"]
    feitos = json.load(open(LOG)) if os.path.exists(LOG) else []
    postadas = {f["slug"] for f in feitos}
    pend = [c for c in colunas if c["slug"] not in postadas]
    return (pend[0] if pend else None), feitos


def escolher_foto(c):
    texto = (c["pt"]["titulo"] + " " + c["pt"].get("linha_fina", "")).lower()
    for pad, f in FOTO_TEMA:
        if re.search(pad, texto):
            return f
    return "esplanada-noite.jpg"


def gerar(c):
    p = c["pt"]
    fotos = {f["arquivo"]: f for f in yaml.safe_load(open("config/fotos_aprovadas.yaml"))["fotos"]}
    foto = escolher_foto(c)
    cred = fotos.get(foto, {}).get("credito", "")
    W, H = 1080, 1350
    bg = Image.open("static/fotos/" + foto).convert("RGB")
    r = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * r) + 1, int(bg.height * r) + 1))
    x, y = (bg.width - W) // 2, (bg.height - H) // 2
    bg = ImageEnhance.Brightness(bg.crop((x, y, x + W, y + H))).enhance(0.62)
    d = ImageDraw.Draw(bg)
    F = lambda w, s: ImageFont.truetype(f"tools/fonts/Inter-{w}.otf", s)
    fb = F("Bold", 62)

    def wrap(t, f, maxw):
        out, cur = [], ""
        for w in t.split():
            tt = (cur + " " + w).strip()
            if d.textlength(tt, font=f) <= maxw:
                cur = tt
            else:
                out.append(cur); cur = w
        out.append(cur)
        return out
    linhas = wrap(p["titulo"], fb, 860)
    if len(linhas) > 5:
        fb = F("Bold", 52); linhas = wrap(p["titulo"], fb, 880)
    lh = int(fb.size * 1.35)
    y0 = H - 130 - len(linhas) * lh
    fs = F("Bold", 30)
    d.rounded_rectangle((60, y0 - 80, 60 + d.textlength("TABULEIRO GEOPOLÍTICO", font=fs) + 36, y0 - 30), radius=6, fill=(242, 140, 40))
    d.text((78, y0 - 75), "TABULEIRO GEOPOLÍTICO", font=fs, fill="white")
    for i, l in enumerate(linhas):
        tw = d.textlength(l, font=fb); yy = y0 + i * lh
        d.rectangle((60, yy, 60 + tw + 28, yy + lh - 8), fill="white")
        d.text((74, yy + 4), l, font=fb, fill=(17, 17, 17))
    logo = Image.open("static/icons/icon-192.png").convert("RGBA").resize((84, 84))
    bg.paste(logo, (60, 60), logo)
    d.text((160, 82), "CHANCE Notícias", font=F("Bold", 34), fill="white")
    d.text((60, H - 58), ("Imagem ilustrativa · " + cred)[:110], font=F("Regular", 22), fill=(210, 210, 210))
    os.makedirs("static/ig", exist_ok=True)
    caminho = f"static/ig/{c['slug']}.jpg"
    bg.save(caminho, quality=90)
    partes, cab = [p["titulo"].upper(), "", p.get("linha_fina", ""), ""], None
    for par in p["corpo"]:
        if par.startswith("## "):
            cab = par[3:].strip(); continue
        if cab:
            bloco = cab.upper() + "\n" + par; cab = None
            if sum(len(s) + 1 for s in partes) + len(bloco) > 1850:
                break
            partes += [bloco, ""]
    partes += ["Matéria completa: link na bio 👆", "", "#geopolitica #economia #mercado #brasil"]
    legenda = "\n".join(partes)
    open(f"static/ig/{c['slug']}.txt", "w").write(legenda)
    print("gerado:", caminho, len(legenda), "caracteres")


def publicar(c, feitos):
    t = "".join(os.environ["IG_TOKEN"].split())
    url = RAW + f"static/ig/{c['slug']}.jpg"
    legenda = open(f"static/ig/{c['slug']}.txt").read()
    for _ in range(10):  # a imagem acabou de subir; espera estar acessível
        if requests.head(url, timeout=20).status_code == 200:
            break
        time.sleep(15)
    r = requests.post(f"{API}/{IG}/media", data={"image_url": url, "caption": legenda, "access_token": t}, timeout=60).json()
    if "id" not in r:
        sys.exit(f"falha ao criar o post: {r}")
    cid = r["id"]
    for _ in range(20):
        st = requests.get(f"{API}/{cid}", params={"fields": "status_code", "access_token": t}, timeout=20).json().get("status_code")
        if st == "FINISHED":
            break
        if st == "ERROR":
            sys.exit("a Meta recusou a imagem")
        time.sleep(6)
    r = requests.post(f"{API}/{IG}/media_publish", data={"creation_id": cid, "access_token": t}, timeout=60).json()
    if "id" not in r:
        sys.exit(f"falha ao publicar: {r}")
    feitos.append({"slug": c["slug"], "media_id": r["id"], "em": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    json.dump(feitos, open(LOG, "w"), ensure_ascii=False, indent=1)
    print("publicado no Instagram:", c["slug"], r["id"])


if __name__ == "__main__":
    c, feitos = carregar()
    if not c:
        print("nenhuma coluna nova para o Instagram"); sys.exit(0)
    if sys.argv[1:] == ["gerar"]:
        gerar(c)
    else:
        publicar(c, feitos)
