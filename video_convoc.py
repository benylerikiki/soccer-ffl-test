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
DUREE_MAX = 41.73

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
    """Génère la pelouse avec tonte en bandes verticales et lignes blanches."""
    xg = np.arange(W)[None, :].repeat(H, 0).astype(float)
    bwid = W / 16.0
    tri = np.abs((xg / bwid) % 2 - 1)
    bande = 1.0 / (1.0 + np.exp(-(tri - 0.5) * 18.0))

    c_fonce = np.array([30.0, 150.0, 44.0])
    c_clair = np.array([42.0, 178.0, 56.0])
    pelouse = c_fonce * (1.0 - bande[..., None]) + c_clair * bande[..., None]

    img = Image.fromarray(np.clip(pelouse, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(img)
    blanc = (245, 248, 245)

    sc = W / 1536.0
    S = lambda v: int(v * sc)
    draw.rectangle((S(34), S(92), S(1501), S(949)), outline=blanc, width=4)
    draw.line((S(768), S(92), S(768), S(949)), fill=blanc, width=4)
    draw.ellipse((S(768 - 125), S(512 - 118), S(768 + 125), S(512 + 118)), outline=blanc, width=4)
    draw.ellipse((S(768 - 5), S(512 - 5), S(768 + 5), S(512 + 5)), fill=blanc)
    return img.filter(ImageFilter.GaussianBlur(0.5))


def appliquer_halo_uniforme(image_rgb: Image.Image, masque_cartes: np.ndarray, equipe: str = "BLEU") -> Image.Image:
    """Applique un halo lumineux uniforme de 7 pixels autour des cartes sans altérer l'intérieur."""
    arr = np.array(image_rgb).astype(float)
    dist_ext = ndi.distance_transform_edt(~masque_cartes)

    largeur_halo = 7.0
    intensite = np.clip(1.0 - (dist_ext / largeur_halo), 0.0, 1.0) ** 1.5
    intensite[masque_cartes] = 0.0

    couleur = np.array(BLEU_CYAN if equipe == "BLEU" else ORANGE_DORE, dtype=float)
    halo = intensite[..., None] * couleur * 0.70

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


def _build_player_card_pil(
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
    if tpl_path and os.path.isfile(tpl_path):
        try:
            card_img = Image.open(tpl_path).convert("RGBA").resize((cw, ch), Image.Resampling.LANCZOS)
        except Exception:
            tpl_path = ""

    if not tpl_path:
        top_c, bot_c, border_c = (
            ((250, 215, 55), (205, 145, 15), (255, 240, 145, 255))
            if team_kind == "JOKER"
            else (
                ((30, 120, 235), (15, 45, 130), (135, 210, 255, 255))
                if team_kind == "BLEU"
                else ((245, 115, 25), (155, 35, 20), (255, 195, 95, 255))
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
            gdraw.line([(0, y), (cw, y)], fill=(r, g, b, 248))
        shield = [
            (cw * 0.50, ch * 0.02),
            (cw * 0.94, ch * 0.11),
            (cw * 0.94, ch * 0.87),
            (cw * 0.50, ch * 0.98),
            (cw * 0.06, ch * 0.87),
            (cw * 0.06, ch * 0.11),
        ]
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).polygon(shield, fill=255)
        card_img.paste(grad, (0, 0), mask)
        ImageDraw.Draw(card_img, "RGBA").polygon(shield, outline=border_c, width=max(2, cw // 45))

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
        pil_sz = max(9, int(round(cfg_name_px * 0.85 * (cw / 118.0))))
        if len(nom_txt) > 10:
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
            stroke_fill=(15, 15, 15, 240),
        )

    return card_img


def _ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, _safe_float(x, 0.0)))
    return 1.0 - (1.0 - x) ** 3


def generer_video_convocation_bytes(
    team1_cards: list[dict] | None = None,
    team2_cards: list[dict] | None = None,
    photo_cfg: dict | None = None,
    audio_path: str = "Signatune.mp3",
    font_path: str = "",
    duree_sec: float = 15.0,
) -> tuple[bytes | None, str]:
    """
    Génère la vidéo MP4 de convocation dans un répertoire temporaire isolé,
    lit les octets en mémoire puis supprime immédiatement tout fichier temporaire.
    """
    t1_list = list(team1_cards or [])[:5]
    t2_list = list(team2_cards or [])[:5]
    eff_dur = min(DUREE_MAX, max(5.0, _safe_float(duree_sec, 15.0)))
    total_frames = int(eff_dur * FPS)
    base_terrain = generer_terrain()

    cw, ch = 114, 152
    t1_rendered = [
        _build_player_card_pil(
            p,
            (cw, ch),
            "JOKER" if bool((p or {}).get("is_joker")) else "BLEU",
            photo_cfg or {},
            font_path,
        )
        for p in t1_list
    ]
    t2_rendered = [
        _build_player_card_pil(
            p,
            (cw, ch),
            "JOKER" if bool((p or {}).get("is_joker")) else "ORANGE",
            photo_cfg or {},
            font_path,
        )
        for p in t2_list
    ]

    pos_t1 = [(165, 200), (315, 290), (315, 535), (465, 250), (465, 575)]
    pos_t2 = [(W - 165, 568), (W - 315, 478), (W - 315, 233), (W - 465, 518), (W - 465, 193)]

    font_big = _load_pil_font(font_path, 46)
    font_sub = _load_pil_font(font_path, 22)
    font_vs = _load_pil_font(font_path, 58)

    intro_end = min(2.4, eff_dur * 0.18)
    reveal_end = eff_dur * 0.78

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
                beat_pulse = 0.5 + 0.5 * math.sin(2.0 * math.pi * (t / BEAT))

                frame = base_terrain.copy().convert("RGBA")
                draw = ImageDraw.Draw(frame, "RGBA")

                if t < intro_end:
                    prog = _ease_out_cubic(t / max(0.01, intro_end))
                    alpha_bg = int(195 * (1.0 - 0.35 * prog))
                    draw.rectangle([0, 0, W, H], fill=(10, 16, 28, alpha_bg))
                    scale_y = int(H * 0.46)
                    draw.text(
                        (W // 2, scale_y),
                        "SOCCER FFL KOMPO",
                        fill=(255, 255, 255, 255),
                        font=font_big,
                        anchor="mm",
                        stroke_width=3,
                        stroke_fill=(0, 0, 0, 230),
                    )
                    draw.text(
                        (W // 2, scale_y + 52),
                        "FEUILLE DE MATCH OFFICIELLE",
                        fill=(0, 240, 255, 255),
                        font=font_sub,
                        anchor="mm",
                    )
                else:
                    bh = int(48 + 6 * beat_pulse)
                    draw.rectangle([0, 0, W, bh], fill=(10, 16, 28, 200))
                    draw.text(
                        (W // 2, bh // 2),
                        "SOCCER FFL — CONVOCATION",
                        fill=(255, 255, 255, 255),
                        font=font_sub,
                        anchor="mm",
                    )

                    total_cards = len(t1_rendered) + len(t2_rendered)
                    span = max(0.5, reveal_end - intro_end)
                    step_t = span / max(1, total_cards)

                    masque_bleu = np.zeros((H, W), dtype=bool)
                    masque_orange = np.zeros((H, W), dtype=bool)

                    ordered_items = []
                    for i in range(max(len(t1_rendered), len(t2_rendered))):
                        if i < len(t1_rendered):
                            ordered_items.append(("BLEU", t1_rendered[i], pos_t1[i]))
                        if i < len(t2_rendered):
                            ordered_items.append(("ORANGE", t2_rendered[i], pos_t2[i]))

                    for order_idx, (side, c_img, (tx, ty)) in enumerate(ordered_items):
                        t_start = intro_end + order_idx * step_t
                        if t < t_start:
                            continue
                        local_prog = _ease_out_cubic((t - t_start) / max(0.25, step_t * 1.15))
                        start_x = -cw if side == "BLEU" else (W + cw)
                        cur_x = int(start_x + (tx - start_x) * local_prog)
                        cur_y = int(ty - 14 * (1.0 - local_prog))

                        flip_w = max(8, int(cw * (0.25 + 0.75 * local_prog)))
                        c_scaled = c_img.resize((flip_w, ch), Image.Resampling.LANCZOS)

                        x0 = cur_x - flip_w // 2
                        y0 = cur_y - ch // 2
                        frame.alpha_composite(c_scaled, (x0, y0))

                        x1 = max(0, x0)
                        y1 = max(0, y0)
                        x2 = min(W, x0 + flip_w)
                        y2 = min(H, y0 + ch)
                        if x2 > x1 and y2 > y1:
                            if side == "BLEU":
                                masque_bleu[y1:y2, x1:x2] = True
                            else:
                                masque_orange[y1:y2, x1:x2] = True

                    out_rgb = frame.convert("RGB")
                    if masque_bleu.any():
                        out_rgb = appliquer_halo_uniforme(out_rgb, masque_bleu, equipe="BLEU")
                    if masque_orange.any():
                        out_rgb = appliquer_halo_uniforme(out_rgb, masque_orange, equipe="ORANGE")

                    if t >= reveal_end:
                        vs_prog = _ease_out_cubic((t - reveal_end) / max(0.3, eff_dur - reveal_end))
                        vs_draw = ImageDraw.Draw(out_rgb, "RGBA")
                        glow_r = int(42 + 10 * beat_pulse)
                        vs_draw.ellipse(
                            [W // 2 - glow_r, H // 2 - glow_r, W // 2 + glow_r, H // 2 + glow_r],
                            fill=(15, 23, 42, int(210 * vs_prog)),
                            outline=(0, 240, 255, int(240 * vs_prog)),
                            width=3,
                        )
                        vs_draw.text(
                            (W // 2, H // 2),
                            "VS",
                            fill=(255, 230, 75, int(255 * vs_prog)),
                            font=font_vs,
                            anchor="mm",
                            stroke_width=3,
                            stroke_fill=(0, 0, 0, 240),
                        )

                    final_frame = out_rgb.resize((OW, OH), Image.Resampling.LANCZOS)
                    proc.stdin.write(final_frame.tobytes())
                    continue

                final_frame = frame.convert("RGB").resize((OW, OH), Image.Resampling.LANCZOS)
                proc.stdin.write(final_frame.tobytes())

            proc.stdin.close()
            _, stderr_out = proc.communicate(timeout=240)

            if proc.returncode != 0 or not os.path.isfile(tmp_mp4):
                err_tail = stderr_out.decode("utf-8", errors="ignore")[-400:]
                return None, f"Erreur ffmpeg (code {proc.returncode}) : {err_tail}"

            with open(tmp_mp4, "rb") as f:
                video_bytes = f.read()

            return video_bytes, ""

        except FileNotFoundError:
            return None, "`ffmpeg` est introuvable. Ajoute `ffmpeg` dans `packages.txt`."
        except Exception as exc:
            return None, f"Erreur lors de la génération vidéo : {exc}"
