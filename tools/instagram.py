"""Publica no Instagram (@chancenoticias) a coluna Tabuleiro geopolítico mais recente ainda não postada.
Gera a imagem (1080x1350) e a legenda, sobe a imagem para o repositório (URL pública), e publica pela API da Meta.
Uso: python tools/instagram.py gerar   -> só gera imagem/legenda (static/ig/)
     python tools/instagram.py publicar -> publica a imagem já enviada ao repositório e registra em data/instagram.json"""
import io, json, os, sys, time, re
import requests, yaml
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

IG = os.environ.get("IG_USER_ID") or "17841477224606595"
API = "https://graph.facebook.com/v21.0"
RAW = "https://raw.githubusercontent.com/chancenoticias/chancenoticias.github.io/main/"
LOG = "data/instagram.json"
FOTO_TEMA = {  # foto -> padrões; vence a que mais casa com o texto da coluna, evitando as usadas nos últimos posts
    "chips-semicondutores.jpg": r"chip|semicondut|nvidia|terras raras",
    "data-center.jpg": r"intelig[êe]ncia artificial|\bia\b|data center|nuvem|tecnolog",
    "navio-petroleiro.jpg": r"petr[óo]leo|ormuz|brent|opep|venezuela|caribe",
    "pequim.jpg": r"china|chin[êe]s|pequim|\bxi\b",
    "kremlin.jpg": r"r[úu]ssia|kremlin|ucr[âa]nia|putin",
    "federal-reserve.jpg": r"\bfed\b|federal reserve|treasur|tesouro americano",
    "bolsa-nova-york.jpg": r"wall street|nova york|s&p|nasdaq|bolsas? americana",
    "colheita-graos.jpg": r"soja|agro|gr[ãa]os?|milho|safra",
    "gado-pasto.jpg": r"carne|gado|frigor[íi]fic|pecu[áa]ri",
    "porto-conteineres.jpg": r"tarifa|com[ée]rcio|exporta|importa|tr[ée]gua",
    "banco-central-europeu.jpg": r"\bbce\b|europ|\bue\b|bruxelas",
    "banco-central-brasil.jpg": r"selic|copom|banco central do brasil|galípolo|galipolo",
    "palacio-planalto.jpg": r"\blula\b|planalto|governo federal|itamaraty|diplomacia",
    "esplanada-noite.jpg": r"congresso|c[âa]mara|senado|bras[íi]lia",
    "stf-sede.jpg": r"\bstf\b|supremo",
    "cedula-20-reais.jpg": r"\breal\b|c[âa]mbio|d[óo]lar",
    "usina-itaipu.jpg": r"energia el[ée]trica|hidrel[ée]tric|itaipu",
    "energia-eolica.jpg": r"clima|cop\d*|transi[çc][ãa]o energ|e[óo]lic|renov[áa]ve",
    "prateleiras-supermercado.jpg": r"infla[çc][ãa]o|pre[çc]os? dos alimentos|supermercado",
}


# Lugares citados nas colunas -> busca de foto no Wikimedia Commons (só paisagens e prédios, nunca pessoas).
LUGARES = {
    "cuba": (r"\bcuba|havana|cuban", "Havana Malecon skyline"),
    "caribe": (r"caribe|caribbean", "Caribbean sea coast aerial"),
    "venezuela": (r"venezuel|caracas|maduro", "Caracas skyline"),
    "eua": (r"\beua\b|estados unidos|washington|casa branca|trump|americano", "United States Capitol building"),
    "japao": (r"jap[ãa]o|t[óo]quio|japon", "Tokyo skyline"),
    "golfo": (r"golfo|ormuz|ir[ãa]\b|iraniano|ar[áa]bia", "Strait of Hormuz satellite"),
    "israel": (r"israel|gaza|jerusal[ée]m", "Jerusalem old city skyline"),
    "ucrania": (r"ucr[âa]ni|kiev|kyiv", "Kyiv skyline"),
    "india": (r"\b[íi]ndia\b|nova d[ée]li", "New Delhi skyline"),
    "argentina": (r"argentin|buenos aires|milei", "Buenos Aires Casa Rosada"),
    "coreia": (r"coreia|seul|pyongyang", "Seoul skyline"),
    "taiwan": (r"taiwan|taip[ée]", "Taipei skyline"),
    "mexico": (r"m[ée]xico|mexican", "Mexico City skyline"),
    "europa": (r"\bue\b|uni[ãa]o europeia|bruxelas|comiss[ãa]o europeia", "Berlaymont building Brussels"),
    "reino-unido": (r"reino unido|londres|brit[âa]nic", "Westminster London skyline"),
    "franca": (r"fran[çc]a|paris|franc[êe]s", "Paris skyline Seine"),
    "alemanha": (r"alemanha|berlim|alem[ãa]", "Reichstag building Berlin"),
    "canada": (r"canad[áa]|ottawa", "Parliament Hill Ottawa"),
    "africa": (r"[áa]frica|nig[ée]ria|[áa]frica do sul", "Johannesburg skyline"),
}
LICENCAS_OK = ("cc0", "public domain", "pd", "cc by", "cc-by")


def _commons(consulta, n=3):
    """Até n fotos de licença livre do Wikimedia Commons, largas o bastante para 1080 px."""
    import html as H
    r = requests.get("https://commons.wikimedia.org/w/api.php", timeout=30, headers={"User-Agent": "ChanceNoticias/1.0 (contato@chancenoticias.com.br)"},
                     params={"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                             "gsrsearch": consulta + " filetype:bitmap", "gsrlimit": 25, "prop": "imageinfo",
                             "iiprop": "url|size|extmetadata", "iiurlwidth": 1600})
    out = []
    for pg in sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        ii = (pg.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName", {}).get("value") or "").lower()
        nome = pg.get("title", "").lower()
        if ii.get("width", 0) < 1600 or ii.get("width", 0) < ii.get("height", 1) or not any(l in lic for l in LICENCAS_OK):
            continue
        if re.search(r"\b1[89]\d\d\b|map|mapa|drawing|engraving|painting", nome):
            continue  # foto histórica, mapa ou ilustração não serve
        if any(x in nome for x in ("portrait", "retrato", "president", "minister", "meeting", "crowd", "protest")):
            continue  # nada de pessoas identificáveis nem de evento específico
        autor = re.sub(r"<[^>]+>", "", H.unescape(meta.get("Artist", {}).get("value") or "autor desconhecido")).strip()[:60]
        out.append({"url": ii.get("thumburl") or ii["url"], "credito": f"Foto: {autor} / Wikimedia Commons ({meta['LicenseShortName']['value']})",
                    "fonte": ii.get("descriptionurl")})
        if len(out) >= n:
            break
    return out


def fotos_do_lugar(chave):
    """Fotos já baixadas para o lugar; se ainda não há, baixa 3 do Commons (o acervo cresce aos poucos)."""
    os.makedirs("static/fotos/ig", exist_ok=True)
    reg = yaml.safe_load(open(REG_IG)) if os.path.exists(REG_IG) else {"fotos": []}
    tem = [f["arquivo"] for f in reg["fotos"] if f.get("lugar") == chave]
    if tem:
        return tem
    try:
        q = LUGARES[chave][1]
        achadas = []
        for consulta in (q, q.split()[0] + " skyline", q.split()[0] + " city", q.split()[0]):  # da busca mais precisa para a mais ampla
            for f in _commons(consulta, 3 - len(achadas)):
                if f["fonte"] not in {a["fonte"] for a in achadas}:
                    achadas.append(f)
            if len(achadas) >= 3:
                break
    except Exception as e:
        print("busca de foto falhou:", repr(e)[:120]); return []
    for n, f in enumerate(achadas, 1):
        try:
            img = requests.get(f["url"], timeout=60, headers={"User-Agent": "ChanceNoticias/1.0"}).content
            arq = f"ig/{chave}-{n}.jpg"
            Image.open(io.BytesIO(img)).convert("RGB").save("static/fotos/" + arq, quality=88)
            reg["fotos"].append({"arquivo": arq, "lugar": chave, "credito": f["credito"], "fonte": f["fonte"]})
            tem.append(arq)
        except Exception as e:
            print("download de foto falhou:", repr(e)[:120])
    yaml.safe_dump(reg, open(REG_IG, "w"), allow_unicode=True, sort_keys=False)
    print(f"fotos novas para '{chave}':", len(tem))
    return tem


REG_IG = "config/fotos_ig.yaml"


def carregar():
    colunas = [c for c in json.load(open("data/colunas.json")) if c.get("status") == "publicada"]
    feitos = json.load(open(LOG)) if os.path.exists(LOG) else []
    postadas = {f["slug"] for f in feitos}
    pend = [c for c in colunas if c["slug"] not in postadas]
    # Coluna com mais de 3h pode ter sido superada pelos fatos (ex.: 01/01, ataque ao Irã horas depois): não vira Reel.
    from datetime import datetime, timezone
    def recente(c):
        t = datetime.fromisoformat(c["publicado_em"].replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - t).total_seconds() < 3 * 3600
    for c in [c for c in pend if not recente(c)]:
        feitos.append({"slug": c["slug"], "formato": "pulado_antigo"})
    pend = [c for c in pend if recente(c)]
    return (pend[0] if pend else None), feitos


def escolher_foto(c, feitos=()):
    p = c["pt"]
    corpo = json.dumps({k: v for k, v in p.items() if k not in ("titulo", "linha_fina")}, ensure_ascii=False)
    texto = (p["titulo"] + " " + p.get("linha_fina", "")).lower()
    recentes = [f.get("foto") for f in list(feitos)[-6:]]
    # 1º: o lugar mais citado no título e na linha fina, com foto buscada na hora (acervo cresce aos poucos)
    notas = {k: 3 * len(re.findall(pad, texto)) + len(re.findall(pad, corpo.lower())) for k, (pad, _) in LUGARES.items()}
    lugar = max(notas, key=notas.get)
    if notas[lugar] >= 3:
        opcoes = [f for f in fotos_do_lugar(lugar) if f not in recentes] or fotos_do_lugar(lugar)
        if opcoes:
            return opcoes[0]
    def nota(item):
        f, pad = item
        return 3 * len(re.findall(pad, texto)) + len(re.findall(pad, corpo.lower()))
    cands = sorted(FOTO_TEMA.items(), key=nota, reverse=True)
    for f, pad in cands:  # melhor foto que não apareceu nos últimos 6 posts
        if f not in recentes and nota((f, pad)) > 0:
            return f
    for f, _ in cands:
        if f not in recentes:
            return f
    return cands[0][0]


def gerar(c):
    p = c["pt"]
    fotos = {f["arquivo"]: f for f in yaml.safe_load(open("config/fotos_aprovadas.yaml"))["fotos"]}
    if os.path.exists(REG_IG):
        fotos.update({f["arquivo"]: f for f in yaml.safe_load(open(REG_IG))["fotos"]})
    foto = escolher_foto(c, json.load(open(LOG)) if os.path.exists(LOG) else [])
    c["_foto"] = foto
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
    from datetime import datetime, timedelta
    _t = datetime.fromisoformat(c["publicado_em"].replace("Z", "+00:00")) - timedelta(hours=3)
    partes, cab = [p["titulo"].upper(), "", f"🕒 Análise de {_t.strftime('%d/%m/%y, %Hh%M')}: até esse momento, esta é a nossa leitura.", "", p.get("linha_fina", ""), "",
                   "📌 Siga @chancenoticias: análise geopolítica todo dia às 19h40.", ""], None
    for par in p["corpo"]:
        if par.startswith("## "):
            cab = par[3:].strip(); continue
        if cab:
            bloco = cab.upper() + "\n" + par; cab = None
            if sum(len(s) + 1 for s in partes) + len(bloco) > 1850:
                break
            partes += [bloco, ""]
    # hashtags específicas: lugares citados na coluna ajudam a busca do Instagram
    txt = (p["titulo"] + " " + p.get("linha_fina", "") + " " + " ".join(p["corpo"])).lower()
    tags = ["#geopolitica", "#tabuleirogeopolitico"] + ["#" + k.replace("-", "") for k, (pad, _) in LUGARES.items()
                                                          if re.search(pad, txt)][:4] + ["#economia", "#mercadofinanceiro"]
    partes += ["Matéria completa: link na bio 👆", "", " ".join(dict.fromkeys(tags))]
    legenda = "\n".join(partes)
    open(f"static/ig/{c['slug']}.txt", "w").write(legenda)
    try:
        from reel import gerar_reel
        gerar_reel(c, foto, f"static/ig/{c['slug']}.mp4")
    except Exception as e:  # sem vídeo, publica só a imagem
        print("reel não gerado:", repr(e)[:200])
    print("gerado:", caminho, len(legenda), "caracteres")


def _esperar(url):
    for _ in range(10):  # o arquivo acabou de subir; espera estar acessível
        if requests.head(url, timeout=20).status_code == 200:
            return True
        time.sleep(15)
    return False


def _container(t, dados, tentativas):
    r = requests.post(f"{API}/{IG}/media", data={**dados, "access_token": t}, timeout=120).json()
    if "id" not in r:
        print("falha ao criar o post:", r); return None
    for _ in range(tentativas):
        st = requests.get(f"{API}/{r['id']}", params={"fields": "status_code", "access_token": t}, timeout=20).json().get("status_code")
        if st == "FINISHED":
            return r["id"]
        if st == "ERROR":
            print("a Meta recusou o arquivo"); return None
        time.sleep(10)
    return None


def publicar(c, feitos):
    t = "".join(os.environ["IG_TOKEN"].split())
    legenda = open(f"static/ig/{c['slug']}.txt").read()
    cid, formato = None, None
    video = RAW + f"static/ig/{c['slug']}.mp4"
    if os.path.exists(f"static/ig/{c['slug']}.mp4") and _esperar(video):  # Reel alcança quem ainda não segue
        cid = _container(t, {"media_type": "REELS", "video_url": video, "caption": legenda, "share_to_feed": "true"}, 40)
        formato = "reel" if cid else None
    if not cid:  # sem vídeo ou vídeo recusado: posta a imagem
        url = RAW + f"static/ig/{c['slug']}.jpg"
        _esperar(url)
        cid = _container(t, {"image_url": url, "caption": legenda}, 20)
        formato = "imagem"
    if not cid:
        sys.exit("não foi possível criar o post")
    r = requests.post(f"{API}/{IG}/media_publish", data={"creation_id": cid, "access_token": t}, timeout=60).json()
    if "id" not in r:
        sys.exit(f"falha ao publicar: {r}")
    feitos.append({"slug": c["slug"], "media_id": r["id"], "formato": formato, "foto": c.get("_foto") or escolher_foto(c, feitos), "em": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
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
