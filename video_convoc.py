import math
import os
import subprocess
import tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage as ndi

OW, OH = 1620, 1080
W, H = 1152, 768
FPS = 30
BPM = 123.047
BEAT = 60.0 / BPM
DUREE_MAX = 41.733

BLEU_CYAN = (30, 160, 255)
ORANGE_DORE = (255, 135, 25)


def _safe_float(val, default: float) -> float:
    if val is None or isinstance(val, bool) or val == "":
        return float(default)
    try:
        res = float(val)
        return res if math.isfinite(res) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _safe_str(val, default: str = "") -> str:
    if val is None:
        return default
    s = str(val).strip()
    return s if s else default


def generer_terrain() -> Image.Image:
    """Génère le terrain vert à bandes verticales et lignes blanches."""
    xg = np.arange(W)[None, :].repeat(H, 0).astype(float)
    bwid = W / 14.0
    tri = np.abs((xg / bwid) % 2 - 1)
    bande = 1.0 / (1.0 + np.exp(-(tri - 0.5) * 14.0))

    c_fonce = np.array([34.0, 138.0, 42.0])
    c_clair = np.array([56.0, 172.0, 58.0])
    pelouse = c_fonce * (1.0 - bande[..., None]) + c_clair * bande[..., None]

    img = Image.fromarray(np.clip(pelouse, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(img)
    blanc = (242, 248, 242)

    pad_x, pad_y = int(W * 0.045), int(H * 0.065)
    x0, y0, x1, y1 = pad_x, pad_y, W - pad_x, H - pad_y
    draw.rectangle((x0, y0, x1, y1), outline=blanc, width=4)

    mid_x = W // 2
    mid_y = H // 2
    draw.line((mid_x, y0, mid_x, y1), fill=blanc, width=4)

    r_circle = int(min(W, H) * 0.145)
    draw.ellipse((mid_x - r_circle, mid_y - r_circle, mid_x + r_circle, mid_y + r_circle), outline=blanc, width=4)
    draw.ellipse((mid_x - 5, mid_y - 5, mid_x + 5, mid_y + 5), fill=blanc)

    box_w = int((x1 - x0) * 0.14)
    box_h = int((y1 - y0) * 0.52)
    draw.rectangle((x0, mid_y - box_h // 2, x0 + box_w, mid_y + box_h // 2), outline=blanc, width=3)
    draw.rectangle((x1 - box_w, mid_y - box_h // 2, x1, mid_y + box_h // 2), outline=blanc, width=3)

    return img.filter(ImageFilter.GaussianBlur(0.5))


def appliquer_halo_uniforme(image_rgb: Image.Image, masque_cartes: np.ndarray, equipe: str = "BLEU") -> Image.Image:
    """Ajoute un halo lumineux autour du contour extérieur des cartes."""
    if not masque_cartes.any():
        return image_rgb
    arr = np.array(image_rgb).astype(float)
    dist_ext = ndi.distance_transform_edt(~masque_cartes)

    largeur_halo = 8.0
    intensite = np.clip(1.0 - (dist_ext / largeur_halo), 0.0, 1.0) ** 1.4
    intensite[masque_cartes] = 0.0

    couleur = np.array(BLEU_CYAN if equipe == "BLEU" else ORANGE_DORE, dtype=float)
    halo = intensite[..., None] * couleur * 0.75

    bord_contact = np.clip(1.0 - (dist_ext / 2.5), 0.0, 1.0)[..., None] * (dist_ext > 0)[..., None]
    arr = arr * (1.0 - 0.45 * bord_contact) + couleur * (0.45 * bord_contact) + halo
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def _load_pil_font(font_path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fp = _safe_str(font_path)
    if fp and os.path.isfile(fp):
        try:
            return ImageFont.truetype(fp, size=max(8, int(round(size))))
        except Exception:
            pass
    return ImageFont.load_default()


def _shield_polygon(cw: int, ch: int) -> list[tuple[float, float]]:
    return [
        (cw * 0.50, ch * 0.02),
        (cw * 0.94, ch * 0.11),
        (cw * 0.94, ch * 0.86),
        (cw * 0.50, ch * 0.98),
        (cw * 0.06, ch * 0.86),
        (cw * 0.06, ch * 0.11),
    ]


def _build_card_back_pil(numero: int, card_wh: tuple[int, int], team_kind: str, font_path: str) -> Image.Image:
    cw, ch = int(card_wh[0]), int(card_wh[1])
    top_c, bot_c, border_c = (
        ((30, 125, 240), (14, 42, 125), (135, 215, 255, 255))
        if team_kind == "BLEU"
        else ((245, 115, 25), (150, 32, 15), (255, 200, 95, 255))
    )
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad, "RGBA")
    for y in range(ch):
        r_mix = y / max(1, ch - 1)
        r = int(top_c[0] + (bot_c[0] - top_c[0]) * r_mix)
        g = int(top_c[1] + (bot_c[1] - top_c[1]) * r_mix)
        b = int(top_c[2] + (bot_c[2] - top_c[2]) * r_mix)
        gdraw.line([(0, y), (cw, y)], fill=(r, g, b, 250))

    poly = _shield_polygon(cw, ch)
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)
    img.paste(grad, (0, 0), mask)
    ImageDraw.Draw(img, "RGBA").polygon(poly, outline=border_c, width=max(2, cw // 42))

    f_num = _load_pil_font(font_path, max(24, int(ch * 0.34)))
    ImageDraw.Draw(img, "RGBA").text(
        (cw // 2, ch // 2),
        str(numero),
        fill=(255, 255, 255, 215),
        font=f_num,
        anchor="mm",
        stroke_width=2,
        stroke_fill=(0, 0, 0, 160),
    )
    return img


def _build_card_front_pil(
    player_entry: dict,
    card_wh: tuple[int, int],
    team_kind: str,
    photo_cfg: dict,
    font_path: str,
) -> Image.Image:
    entry = player_entry if isinstance(player_entry, dict) else {}
    cfg = photo_cfg if isinstance(photo_cfg, dict) else {}
    cw, ch = int(card_wh[0]), int(card_wh[1])

    tpl_path = _safe_str(entry.get("card_bg_path"))
    card_img = None
    if tpl_path and os.path.isfile(tpl_path):
        try:
            card_img = Image.open(tpl_path).convert("RGBA").resize((cw, ch), Image.Resampling.LANCZOS)
        except Exception:
            card_img = None

    if card_img is None:
        top_c, bot_c, border_c = (
            ((250, 215, 55), (205, 145, 15), (255, 240, 145, 255))
            if team_kind == "JOKER"
            else (
                ((35, 130, 245), (15, 45, 130), (140, 215, 255, 255))
                if team_kind == "BLEU"
                else ((245, 115, 25), (155, 35, 18), (255, 195, 95, 255))
            )
        )
        card_img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad, "RGBA")
        for y in range(ch):
            ratio = y / max(1, ch - 1)
            r = int(top_c[0] + (bot_c[0] - top_c[0]) * ratio)
            g = int(top_c[1] + (bot_c[1] - top_c[1]) * ratio)
            b = int(top_c[2] + (bot_c[2] - top_c[2]) * ratio)
            gdraw.line([(0, y), (cw, y)], fill=(r, g, b, 250))
        poly = _shield_polygon(cw, ch)
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).polygon(poly, fill=255)
        card_img.paste(grad, (0, 0), mask)
        ImageDraw.Draw(card_img, "RGBA").polygon(poly, outline=border_c, width=max(2, cw // 42))

    photo_path = _safe_str(entry.get("image"))
    if photo_path and os.path.isfile(photo_path):
        try:
            p_size_pct = _safe_float(cfg.get("size_pct"), 65.0)
            p_x_pct = _safe_float(cfg.get("x_pct"), 50.0)
            p_y_pct = _safe_float(cfg.get("y_pct"), 43.0)

            p_img = Image.open(photo_path).convert("RGBA")
            target_pw = max(16, int(cw * (p_size_pct / 100.0)))
            ratio = target_pw / max(1, p_img.width)
            target_ph = min(int(ch * 0.62), max(16, int(p_img.height * ratio)))
            target_pw = max(16, int(p_img.width * (target_ph / max(1, p_img.height))))
            p_img = p_img.resize((target_pw, target_ph), Image.Resampling.LANCZOS)

            px = int(cw * (p_x_pct / 100.0) - target_pw / 2.0)
            py = int(ch * (p_y_pct / 100.0) - target_ph / 2.0)
            card_img.alpha_composite(p_img, (px, py))
        except Exception:
            pass

    nom_txt = _safe_str(entry.get("nom")).upper()
    if nom_txt:
        name_x_pct = _safe_float(cfg.get("name_x_pct"), 50.0)
        name_y_pct = _safe_float(cfg.get("name_y_pct"), 84.0)
        cfg_name_px = _safe_float(cfg.get("name_size_px"), 18.0)
        pil_sz = max(9, int(round(cfg_name_px * 0.85 * (cw / 128.0))))
        if len(nom_txt) > 9:
            pil_sz = max(8, pil_sz - 2)
        f_name = _load_pil_font(font_path, pil_sz)
        cdraw = ImageDraw.Draw(card_img, "RGBA")
        cdraw.text(
            (cw * (name_x_pct / 100.0), ch * (name_y_pct / 100.0)),
            nom_txt,
            fill=(255, 255, 255, 255),
            font=f_name,
            anchor="mm",
            stroke_width=2,
            stroke_fill=(12, 12, 16, 245),
        )

    return card_img


def _draw_team_banner(draw: ImageDraw.ImageDraw, label: str, cx: int, cy: int, side: str, font) -> None:
    bw, bh = 230, 44
    x0, y0 = cx - bw // 2, cy - bh // 2
    x1, y1 = cx + bw // 2, cy + bh // 2
    fill_col = (20, 95, 215, 235) if side == "BLEU" else (225, 85, 15, 235)
    out_col = (140, 220, 255, 255) if side == "BLEU" else (255, 210, 110, 255)
    draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=fill_col, outline=out_col, width=3)
    draw.text((cx, cy), label, fill=(255, 255, 255, 255), font=font, anchor="mm")


def _ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, _safe_float(x, 0.0)))
    return 1.0 - (1.0 - x) ** 3


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, t))


def generer_video_convocation_bytes(
    team1_cards: list[dict] | None = None,
    team2_cards: list[dict] | None = None,
    photo_cfg: dict | None = None,
    audio_path: str = "Signatune.mp3",
    font_path: str = "",
    duree_sec: float = 24.0,
) -> tuple[bytes | None, str]:
    """
    Génère la vidéo MP4 dans un dossier temporaire isolé (supprimé à la sortie)
    en reproduisant l'enchaînement : intro titre -> révélation 3D des cartes ->
    alignement par équipe -> formation finale + VS.
    """
    t1_list = list(team1_cards or [])[:5]
    t2_list = list(team2_cards or [])[:5]
    eff_dur = min(DUREE_MAX, max(8.0, _safe_float(duree_sec, 24.0)))
    total_frames = int(eff_dur * FPS)
    base_terrain = generer_terrain()

    cw, ch = 126, 168
    t1_fronts = [
        _build_card_front_pil(p, (cw, ch), "JOKER" if bool((p or {}).get("is_joker")) else "BLEU", photo_cfg or {}, font_path)
        for p in t1_list
    ]
    t2_fronts = [
        _build_card_front_pil(p, (cw, ch), "JOKER" if bool((p or {}).get("is_joker")) else "ORANGE", photo_cfg or {}, font_path)
        for p in t2_list
    ]
    t1_backs = [_build_card_back_pil(i + 1, (cw, ch), "BLEU", font_path) for i in range(len(t1_fronts))]
    t2_backs = [_build_card_back_pil(i + 1, (cw, ch), "ORANGE", font_path) for i in range(len(t2_fronts))]

    # Ligne horizontale de 5 cartes (référence ~00:17 et ~00:30)
    line_xs = [210, 392, 576, 760, 942]
    line_y = H // 2 + 12

    # Formation finale 2-3 de chaque côté du terrain (référence ~00:33..00:41)
    final_t1 = [(145, 265), (145, 535), (320, 210), (320, 415), (320, 620)]
    final_t2 = [(W - 145, 265), (W - 145, 535), (W - 320, 210), (W - 320, 415), (W - 320, 620)]

    f_intro_1 = _load_pil_font(font_path, 66)
    f_intro_2 = _load_pil_font(font_path, 58)
    f_banner = _load_pil_font(font_path, 22)
    f_vs = _load_pil_font(font_path, 64)

    # Découpage temporel proportionnel à eff_dur
    t_intro_end = eff_dur * 0.10
    t_t1_start = t_intro_end
    t_t1_line = eff_dur * 0.43
    t_t2_start = eff_dur * 0.45
    t_t2_line = eff_dur * 0.76
    t_final_start = eff_dur * 0.78

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_mp4 = os.path.join(tmpdir, "convocation_match.mp4")

        cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{OW}x{OH}", "-r", str(FPS), "-i", "-",
        ]
        clean_audio = _safe_str(audio_path)
        has_audio = bool(clean_audio and os.path.isfile(clean_audio))
        if has_audio:
            cmd += ["-i", clean_audio]

        cmd += [
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "veryfast",
            "-crf", "21",
        ]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "160k", "-t", str(eff_dur), "-shortest"]
        else:
            cmd += ["-t", str(eff_dur)]

        cmd.append(tmp_mp4)

        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            for frame_idx in range(total_frames):
                t = frame_idx / float(FPS)
                pulse = 0.5 + 0.5 * math.sin(2.0 * math.pi * (t / BEAT))

                frame = base_terrain.copy().convert("RGBA")
                draw = ImageDraw.Draw(frame, "RGBA")
                masque_bleu = np.zeros((H, W), dtype=bool)
                masque_orange = np.zeros((H, W), dtype=bool)

                if t < t_intro_end:
                    # 1. Titre d'ouverture "COMPOSITION DES ÉQUIPES !"
                    prog = _ease_out_cubic(t / max(0.01, t_intro_end))
                    draw.rectangle([0, 0, W, H], fill=(12, 24, 38, int(115 * (1.0 - 0.3 * prog))))
                    draw.text(
                        (W // 2, int(H * 0.39)),
                        "COMPOSITION",
                        fill=(90, 195, 255, 255),
                        font=f_intro_1,
                        anchor="mm",
                        stroke_width=4,
                        stroke_fill=(15, 45, 110, 230),
                    )
                    draw.text(
                        (W // 2, int(H * 0.53)),
                        "DES ÉQUIPES !",
                        fill=(255, 165, 45, 255),
                        font=f_intro_2,
                        anchor="mm",
                        stroke_width=4,
                        stroke_fill=(130, 45, 5, 230),
                    )
                else:
                    # Placement final ou révélation équipe par équipe
                    if t >= t_final_start:
                        f_prog = _ease_out_cubic((t - t_final_start) / max(0.25, (eff_dur - t_final_start) * 0.35))
                        _draw_team_banner(draw, "ÉQUIPE 1", 285, 46, "BLEU", f_banner)
                        _draw_team_banner(draw, "ÉQUIPE 2", W - 285, 46, "ORANGE", f_banner)

                        for i, c_front in enumerate(t1_fronts):
                            sx = line_xs[i] if i < len(line_xs) else W // 2
                            sy = line_y
                            tx, ty = final_t1[i] if i < len(final_t1) else (250, H // 2)
                            cx = int(_lerp(sx, tx, f_prog))
                            cy = int(_lerp(sy, ty, f_prog))
                            x0, y0 = cx - cw // 2, cy - ch // 2
                            frame.alpha_composite(c_front, (x0, y0))
                            masque_bleu[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + cw)] = True

                        for i, c_front in enumerate(t2_fronts):
                            sx = line_xs[i] if i < len(line_xs) else W // 2
                            sy = line_y
                            tx, ty = final_t2[i] if i < len(final_t2) else (W - 250, H // 2)
                            cx = int(_lerp(sx, tx, f_prog))
                            cy = int(_lerp(sy, ty, f_prog))
                            x0, y0 = cx - cw // 2, cy - ch // 2
                            frame.alpha_composite(c_front, (x0, y0))
                            masque_orange[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + cw)] = True

                    elif t < t_t2_start:
                        # Révélation + alignement ÉQUIPE 1
                        _draw_team_banner(draw, "ÉQUIPE 1", 330, 46, "BLEU", f_banner)
                        n1 = max(1, len(t1_fronts))
                        slot_dur = max(0.35, (t_t1_line - t_t1_start) / n1)
                        line_prog = _ease_out_cubic((t - t_t1_line) / max(0.25, t_t2_start - t_t1_line))

                        for i in range(n1):
                            c_start = t_t1_start + i * slot_dur
                            if t < c_start:
                                continue
                            local_t = (t - c_start) / slot_dur
                            flip_phase = min(1.0, local_t / 0.55)
                            scale_x = abs(math.cos(math.pi * flip_phase))
                            cur_img = t1_backs[i] if flip_phase < 0.5 else t1_fronts[i]

                            # Centre puis alignement sur la ligne de 5 cartes
                            center_x, center_y = W // 2, H // 2 + 10
                            target_x = line_xs[i] if i < len(line_xs) else W // 2
                            target_y = line_y
                            cx = int(_lerp(center_x, target_x, line_prog))
                            cy = int(_lerp(center_y, target_y, line_prog))

                            eff_w = max(6, int(cw * max(0.05, scale_x)))
                            resized = cur_img.resize((eff_w, ch), Image.Resampling.LANCZOS)
                            x0, y0 = cx - eff_w // 2, cy - ch // 2
                            frame.alpha_composite(resized, (x0, y0))
                            masque_bleu[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + eff_w)] = True

                    else:
                        # Révélation + alignement ÉQUIPE 2
                        _draw_team_banner(draw, "ÉQUIPE 2", W - 330, 46, "ORANGE", f_banner)
                        n2 = max(1, len(t2_fronts))
                        slot_dur = max(0.35, (t_t2_line - t_t2_start) / n2)
                        line_prog = _ease_out_cubic((t - t_t2_line) / max(0.25, t_final_start - t_t2_line))

                        for i in range(n2):
                            c_start = t_t2_start + i * slot_dur
                            if t < c_start:
                                continue
                            local_t = (t - c_start) / slot_dur
                            flip_phase = min(1.0, local_t / 0.55)
                            scale_x = abs(math.cos(math.pi * flip_phase))
                            cur_img = t2_backs[i] if flip_phase < 0.5 else t2_fronts[i]

                            center_x, center_y = W // 2, H // 2 + 10
                            target_x = line_xs[i] if i < len(line_xs) else W // 2
                            target_y = line_y
                            cx = int(_lerp(center_x, target_x, line_prog))
                            cy = int(_lerp(center_y, target_y, line_prog))

                            eff_w = max(6, int(cw * max(0.05, scale_x)))
                            resized = cur_img.resize((eff_w, ch), Image.Resampling.LANCZOS)
                            x0, y0 = cx - eff_w // 2, cy - ch // 2
                            frame.alpha_composite(resized, (x0, y0))
                            masque_orange[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + eff_w)] = True

                out_rgb = frame.convert("RGB")
                if masque_bleu.any():
                    out_rgb = appliquer_halo_uniforme(out_rgb, masque_bleu, equipe="BLEU")
                if masque_orange.any():
                    out_rgb = appliquer_halo_uniforme(out_rgb, masque_orange, equipe="ORANGE")

                if t >= t_final_start:
                    vs_draw = ImageDraw.Draw(out_rgb, "RGBA")
                    glow_r = int(46 + 10 * pulse)
                    vs_draw.ellipse(
                        [W // 2 - glow_r, H // 2 - glow_r, W // 2 + glow_r, H // 2 + glow_r],
                        fill=(12, 22, 42, 210),
                        outline=(80, 210, 255, 245),
                        width=3,
                    )
                    vs_draw.text(
                        (W // 2, H // 2),
                        "VS",
                        fill=(255, 215, 70, 255),
                        font=f_vs,
                        anchor="mm",
                        stroke_width=3,
                        stroke_fill=(0, 0, 0, 240),
                    )

                final_frame = out_rgb.resize((OW, OH), Image.Resampling.LANCZOS)
                proc.stdin.write(final_frame.tobytes())

            proc.stdin.close()
            _, stderr_out = proc.communicate(timeout=240)

            if proc.returncode != 0 or not os.path.isfile(tmp_mp4):
                err_tail = stderr_out.decode("utf-8", errors="ignore")[-400:]
                return None, f"Erreur ffmpeg (code {proc.returncode}) : {err_tail}"

            with open(tmp_mp4, "rb") as f:
                video_bytes = f.read()

            # tmp_mp4 et tmpdir sont supprimés automatiquement dès la sortie du bloc with
            return video_bytes, ""

        except FileNotFoundError:
            return None, "`ffmpeg` est introuvable. Ajoute `ffmpeg` dans `packages.txt`."
        except Exception as exc:
            return None, f"Erreur lors de la génération vidéo : {exc}"
