"""Imagens de prévia (1200x630, PNG) para WhatsApp, Telegram, Google etc.
Ficam em cache (og-cache/) para não serem refeitas a cada ciclo."""
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .util import ROOT

W, H = 1200, 630
CACHE = ROOT / "og-cache"
FONTES = ROOT / "assets" / "fonts"
VERDE, LARANJA = (27, 77, 46), (232, 121, 43)
COR_TEMA = {"economia": (242, 194, 48), "mercados": (143, 209, 106), "politica": (47, 111, 214), "geopolitica": (138, 92, 199)}
VERSAO = "v1"  # mude para refazer todas as imagens após alterar o desenho


def _fonte(nome, tam):
    try:
        return ImageFont.truetype(str(FONTES / nome), tam)
    except Exception:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", tam)


def _faixa(d, a, b, cor):
    d.polygon([(0, a), (a, 0), (b, 0), (0, b)], fill=cor)


def _quebrar(d, texto, fonte, largura, max_linhas):
    palavras, linhas, atual = texto.split(), [], ""
    for p in palavras:
        teste = (atual + " " + p).strip()
        if d.textlength(teste, font=fonte) <= largura:
            atual = teste
        else:
            linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    if len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        while d.textlength(linhas[-1] + "…", font=fonte) > largura and " " in linhas[-1]:
            linhas[-1] = linhas[-1].rsplit(" ", 1)[0]
        linhas[-1] += "…"
    return linhas


def desenhar(titulo, rotulo, tema, destino: Path):
    img = Image.new("RGB", (W, H), (29, 37, 40))
    d = ImageDraw.Draw(img)
    cor = COR_TEMA.get(tema, (154, 165, 177))
    _faixa(d, 70, 104, VERDE)
    _faixa(d, 118, 152, LARANJA)
    _faixa(d, 166, 200, cor)
    # marca
    f_marca = _fonte("Poppins-Bold.ttf", 40)
    d.ellipse((W - 268, 62, W - 238, 92), outline=LARANJA, width=5)
    d.ellipse((W - 258, 72, W - 248, 82), fill=LARANJA)
    d.text((W - 226, 50), "Crivo", font=f_marca, fill=(255, 255, 255))
    # rótulo (tema/chapéu)
    f_rot = _fonte("Poppins-Medium.ttf", 34)
    d.text((80, 250), rotulo.upper(), font=f_rot, fill=LARANJA)
    d.rectangle((80, 300, 160, 306), fill=cor)
    # título
    tam = 62
    while tam >= 44:
        f_tit = _fonte("Poppins-Bold.ttf", tam)
        linhas = _quebrar(d, titulo, f_tit, W - 160, 3)
        if not linhas[-1].endswith("…") or tam == 44:
            break
        tam -= 6
    y = 330
    for l in linhas:
        d.text((80, y), l, font=f_tit, fill=(255, 255, 255))
        y += int(tam * 1.22)
    f_pe = _fonte("Poppins-Medium.ttf", 24)
    d.text((80, H - 60), "portalcrivo.github.io  ·  notícias checadas", font=f_pe, fill=(170, 180, 185))
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino, "PNG", optimize=True)


def gerar(a, out_dir: Path, rotulo: str, lang: str) -> str:
    """Gera (ou reaproveita do cache) a imagem da matéria; devolve o caminho relativo no site."""
    nome = f"{a['id']}-{lang}-{VERSAO}.png"
    cache = CACHE / nome
    titulo = (a.get(lang) or {}).get("titulo") or ""
    marca = CACHE / (nome + ".titulo")
    if not cache.exists() or not marca.exists() or marca.read_text(encoding="utf-8") != titulo:
        desenhar(titulo, rotulo, a.get("tema"), cache)
        marca.write_text(titulo, encoding="utf-8")
    destino = out_dir / "og" / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cache, destino)
    return f"og/{nome}"


def gerar_capa_site(out_dir: Path):
    destino = out_dir / "og" / f"site-{VERSAO}.png"
    desenhar("Notícias de política, economia e finanças que passaram pela checagem", "Crivo", "economia", destino)
    return f"og/site-{VERSAO}.png"
