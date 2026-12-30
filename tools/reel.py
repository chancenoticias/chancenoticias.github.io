"""Gera um Reel (vídeo vertical curto, sem narração) da coluna do Tabuleiro Geopolítico."""
import os, re, subprocess
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

W, H, FPS = 720, 1280, 30
LARANJA = (242, 140, 40)
F = lambda w, s: ImageFont.truetype(f"tools/fonts/Inter-{w}.otf", s)


def _wrap(d, t, f, maxw):
    out, cur = [], ""
    for w in t.split():
        tt = (cur + " " + w).strip()
        if d.textlength(tt, font=f) <= maxw:
            cur = tt
        else:
            out.append(cur); cur = w
    out.append(cur)
    return [l for l in out if l]


def _frase(t, lim=210):
    t = re.sub(r"\s+", " ", t).strip()
    m = re.match(r"(.{60,%d}?[.!?])(\s|$)" % lim, t)
    if m:
        return m.group(1)
    return (t[:lim].rsplit(" ", 1)[0] + "…") if len(t) > lim else t


def cartoes(p):
    """(cabeçalho, frase) das primeiras seções da coluna."""
    out, cab = [], None
    for par in p["corpo"]:
        if par.startswith("## "):
            cab = par[3:].strip(); continue
        if cab:
            out.append((cab, _frase(par))); cab = None
        if len(out) == 3:
            break
    return out


def _camada():
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def gerar_reel(c, foto, destino):
    p = c["pt"]
    tmp = "/tmp/reel"; os.makedirs(tmp, exist_ok=True)
    bg = Image.open("static/fotos/" + foto).convert("RGB")
    BW, BH = W * 2, H * 2
    r = max(BW / bg.width, BH / bg.height)
    bg = bg.resize((int(bg.width * r) + 1, int(bg.height * r) + 1))
    x, y = (bg.width - BW) // 2, (bg.height - BH) // 2
    ImageEnhance.Brightness(bg.crop((x, y, x + BW, y + BH))).enhance(0.5).save(f"{tmp}/bg.png")

    camadas, t = [], 0.0
    # 1) abertura: selo + título
    im, d = _camada()
    logo = Image.open("static/icons/icon-192.png").convert("RGBA").resize((60, 60))
    im.paste(logo, (40, 60), logo); d.text((112, 74), "CHANCE Notícias", font=F("Bold", 26), fill="white")
    fb = F("Bold", 50); ls = _wrap(d, p["titulo"], fb, 600)
    if len(ls) > 5:
        fb = F("Bold", 42); ls = _wrap(d, p["titulo"], fb, 620)
    lh = int(fb.size * 1.35); y0 = H // 2 - len(ls) * lh // 2 + 40
    fs = F("Bold", 24); tag = "TABULEIRO GEOPOLÍTICO"
    d.rounded_rectangle((40, y0 - 64, 40 + d.textlength(tag, font=fs) + 28, y0 - 22), radius=6, fill=LARANJA)
    d.text((54, y0 - 59), tag, font=fs, fill="white")
    for i, l in enumerate(ls):
        yy = y0 + i * lh; d.rectangle((40, yy, 40 + d.textlength(l, font=fb) + 22, yy + lh - 6), fill="white")
        d.text((51, yy + 3), l, font=fb, fill=(17, 17, 17))
    camadas.append((im, 6.0))
    # 2) até três cartões com os pontos da coluna
    for cab, frase in cartoes(p):
        im, d = _camada()
        fh, ft = F("Bold", 30), F("Bold", 40)
        hl = _wrap(d, cab.upper(), fh, 600); tl = _wrap(d, frase, ft, 600)
        alt = len(hl) * 42 + 30 + len(tl) * 56
        y0 = H // 2 - alt // 2
        d.rounded_rectangle((24, y0 - 40, W - 24, y0 + alt + 40), radius=18, fill=(10, 10, 10, 200))
        for i, l in enumerate(hl):
            d.text((52, y0 + i * 42), l, font=fh, fill=LARANJA)
        y1 = y0 + len(hl) * 42 + 30
        for i, l in enumerate(tl):
            d.text((52, y1 + i * 56), l, font=ft, fill="white")
        camadas.append((im, 5.5))
    # 3) fecho
    im, d = _camada()
    logo = Image.open("static/icons/icon-192.png").convert("RGBA").resize((120, 120))
    im.paste(logo, (W // 2 - 60, H // 2 - 220), logo)
    for txt, f, yy in (("Siga @chancenoticias", F("Bold", 46), H // 2 - 50), ("Análise geopolítica todo dia", F("Bold", 32), H // 2 + 20),
                       ("Coluna completa: link na bio", F("Regular", 28), H // 2 + 70)):
        d.text(((W - d.textlength(txt, font=f)) // 2, yy), txt, font=f, fill="white")
    camadas.append((im, 4.0))

    entradas, filtros, ultimo = ["-i", f"{tmp}/bg.png"], [], None
    total = sum(dur for _, dur in camadas)
    filtros.append(f"[0]zoompan=z='min(zoom+0.0004,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(total * FPS)}:s={W}x{H}:fps={FPS}[v0]")
    for i, (im, dur) in enumerate(camadas, 1):
        im.save(f"{tmp}/c{i}.png"); entradas += ["-i", f"{tmp}/c{i}.png"]
        filtros.append(f"[{i}]format=rgba,fade=in:st=0:d=0.4:alpha=1,setpts=PTS+{t}/TB[o{i}]") if False else None
        filtros.append(f"[v{i-1}][{i}]overlay=enable='between(t,{t:.2f},{t + dur:.2f})'[v{i}]")
        t += dur
    n = len(camadas)
    cmd = (["ffmpeg", "-y", "-loglevel", "error"] + entradas + (["-i", "tools/audio/tema.m4a"] if os.path.exists("tools/audio/tema.m4a") else ["-f", "lavfi", "-t", f"{total}", "-i", "anullsrc=r=44100:cl=stereo"]) + [
           "-filter_complex", ";".join(f for f in filtros if f), "-map", f"[v{n}]", "-map", f"{n + 1}:a", "-af", f"volume=1.4,alimiter=limit=0.9,afade=t=out:st={total - 1.2}:d=1.2", "-t", f"{total}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", destino])
    subprocess.run(cmd, check=True)
    return destino
