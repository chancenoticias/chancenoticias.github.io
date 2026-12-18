"""Busca fotos de licença livre no Wikimedia Commons para o banco de imagens ilustrativas.
Salva candidatas (1200 px) em fotos_candidatas/ com metadados (autor, licença) para revisão humana."""
import json, re, sys, time, requests
from pathlib import Path
from io import BytesIO
from PIL import Image

API = "https://commons.wikimedia.org/w/api.php"
H = {"User-Agent": "ChanceNoticias/1.0 (https://chancenoticias.com.br; contato via site)"}
OK = re.compile(r"^(CC0|Public domain|PD|CC BY(-SA)? [0-9.]+)", re.I)
BUSCAS = json.loads(Path("tools/fotos_buscas.json").read_text())
out = Path("fotos_candidatas"); out.mkdir(exist_ok=True)
mp = out / "candidatas.json"
meta = json.loads(mp.read_text()) if mp.exists() else {}
feitas = {k.rsplit("-", 1)[0] for k in meta}
def get(url, **kw):
    for t in range(4):
        r = requests.get(url, headers=H, timeout=60, **kw)
        if r.status_code != 429:
            return r
        time.sleep(10 * (t + 1))
    return r
for chave, termo in BUSCAS.items():
    if chave in feitas:
        continue
    r = get(API, params={"action": "query", "format": "json", "generator": "search", "gsrsearch": f"{termo} filetype:bitmap",
        "gsrnamespace": 6, "gsrlimit": 15, "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1200}, timeout=60).json()
    pags = sorted((r.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    n = 0
    for p in pags:
        ii = (p.get("imageinfo") or [{}])[0]
        em = ii.get("extmetadata", {})
        lic = (em.get("LicenseShortName") or {}).get("value", "")
        if not OK.match(lic) or ii.get("width", 0) < 1000 or ii.get("width", 0) < ii.get("height", 1) * 1.2:
            continue
        try:
            img = Image.open(BytesIO(get(ii["thumburl"]).content)).convert("RGB")
        except Exception:
            continue
        img.thumbnail((1200, 800))
        nome = f"{chave}-{n}.jpg"
        img.save(out / nome, quality=82)
        autor = re.sub("<[^>]+>", "", (em.get("Artist") or {}).get("value", "")).strip()
        meta[nome] = {"titulo": p["title"], "licenca": lic, "autor": autor[:120], "pagina": ii.get("descriptionurl")}
        n += 1
        if n >= 3:
            break
        time.sleep(2)
    print(chave, n)
(out / "candidatas.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
