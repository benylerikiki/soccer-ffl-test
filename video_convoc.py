import math
import os
import subprocess
import tempfile
from io import BytesIO
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage as ndi

OW, OH = 1620, 1080
W, H = 1152, 768
FPS = 30
BPM = 123.047
BEAT = 60.0 / BPM
DUREE_TOTALE = 41.73

BLEU_CYAN = (30, 160, 255)
ORANGE_DORE = (255, 135, 25)


def generer_terrain() -> Image.Image:
    xg = np.arange(W)[None, :].repeat(H, 0).astype(float)
    bwid = W / 16.0
    tri = np.abs((xg / bwid) % 2 - 1)
    bande = 1 / (1 + np.exp(-(tri - 0.5) * 18))

    c_fonce = np.array([30, 150, 44.0])
    c_clair = np.array([42, 178, 56.0])
    pelouse = c_fonce * (1 - bande[..., None]) + c_clair * bande[..., None]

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
    arr = np.array(image_rgb).astype(float)
    dist_ext = ndi.distance_transform_edt(~masque_cartes)

    largeur_halo = 7.0
    intensite = np.clip(1.0 - (dist_ext / largeur_halo), 0, 1) ** 1.5
    intensite[masque_cartes] = 0.0

    couleur = np.array(BLEU_CYAN if equipe == "BLEU" else ORANGE_DORE)
    halo = intensite[..., None] * couleur * 0.70

    bord_contact = np.clip(1.0 - (dist_ext / 2.5), 0, 1)[..., None] * (dist_ext > 0)[..., None]
    arr = arr * (1 - 0.45 * bord_contact) + couleur * (0.45 * bord_contact) + halo
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def _load_card_img(path_str: str, size_wh: tuple[int, int], fallback_color: tuple[int, int, int]) -> Image.Image:
    if path_str and os.path.isfile(path_str):
        try:
            return Image.open(path_str).convert("RGBA").resize(size_wh, Image.Resampling.LANCZOS)
        except Exception:
            pass
    card = Image.new("RGBA", size_wh, (*fallback_color, 235))
    draw = ImageDraw.Draw(card)
    draw.rectangle([2, 2, size_wh[0] - 3, size_wh[1] - 3], outline=(255, 255, 255, 220), width=2)
    return card


def _composer_frame_pil(
    numero_frame: int,
    base_terrain: Image.Image,
    team1_cards: list[dict],
    team2_cards: list[dict],
    font_path: str = "",
) -> Image.Image:
    t = numero_frame / float(FPS)
    pulse = 0.5 + 0.5 * math.sin(2.0 * math.pi * (t / BEAT))
    frame = base_terrain.copy().convert("RGBA")
    draw = ImageDraw.Draw(frame, "RGBA")

    try:
        font_title = ImageFont.truetype(font_path, 34) if (font_path and os.path.isfile(font_path)) else ImageFont.load_default()
        font_name = ImageFont.truetype(font_path, 15) if (font_path and os.path.isfile(font_path)) else ImageFont.load_default()
    except Exception:
        font_title = ImageFont.load_default()
        font_name = ImageFont.load_default()

    # Bandeau supérieur dynamique calé sur le beat
    bar_h = int(52 + 6 * pulse)
    draw.rectangle([0, 0, W, bar_h], fill=(10, 15, 28, 210))
    draw.text((W // 2, bar_h // 2), "SOCCER FFL — CONVOCATION", fill=(255, 255, 255, 255), font=font_title, anchor="mm")

    cw, ch = 104, 138
    masque_bleu = np.zeros((H, W), dtype=bool)
    masque_orange = np.zeros((H, W), dtype=bool)

    positions_e1 = [(170, 210), (310, 310), (310, 520), (450, 270), (450, 560)]
    positions_e2 = [(W - 170, 560), (W - 310, 460), (W - 310, 250), (W - 450, 500), (W - 450, 210)]

    # Apparition progressive selon le temps t
    reveal_count = min(5, max(1, int((t / max(0.1, DUREE_TOTALE * 0.7)) * 6))) if t < 31.5 else 5

    for idx in range(min(reveal_count, len(team1_cards), len(positions_e1))):
        p = team1_cards[idx]
        cx, cy = positions_e1[idx]
        x0, y0 = int(cx - cw // 2), int(cy - ch // 2)
        card_img = _load_card_img(p.get("image", ""), (cw, ch), BLEU_CYAN)
        frame.alpha_composite(card_img, (x0, y0))
        masque_bleu[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + cw)] = True
        draw.text((cx, min(H - 12, y0 + ch + 10)), str(p.get("nom", "")).upper(), fill=(255, 255, 255, 255), font=font_name, anchor="mm")

    for idx in range(min(reveal_count, len(team2_cards), len(positions_e2))):
        p = team2_cards[idx]
        cx, cy = positions_e2[idx]
        x0, y0 = int(cx - cw // 2), int(cy - ch // 2)
        card_img = _load_card_img(p.get("image", ""), (cw, ch), ORANGE_DORE)
        frame.alpha_composite(card_img, (x0, y0))
        masque_orange[max(0, y0):min(H, y0 + ch), max(0, x0):min(W, x0 + cw)] = True
        draw.text((cx, min(H - 12, y0 + ch + 10)), str(p.get("nom", "")).upper(), fill=(255, 255, 255, 255), font=font_name, anchor="mm")

    out_rgb = frame.convert("RGB")
    if masque_bleu.any():
        out_rgb = appliquer_halo_uniforme(out_rgb, masque_bleu, equipe="BLEU")
    if masque_orange.any():
        out_rgb = appliquer_halo_uniforme(out_rgb, masque_orange, equipe="ORANGE")

    if t >= 31.5:
        draw_final = ImageDraw.Draw(out_rgb, "RGBA")
        draw_final.text((W // 2, H // 2), "VS", fill=(255, 235, 80, 240), font=font_title, anchor="mm")

    return out_rgb.resize((OW, OH), Image.Resampling.LANCZOS)


def generer_video_convocation_bytes(
    team1_cards: list[dict],
    team2_cards: list[dict],
    audio_path: str = "Signatune.mp3",
    font_path: str = "",
    duree_sec: float = 12.0,
) -> tuple[bytes | None, str]:
    """
    Génère la vidéo MP4 dans un répertoire temporaire automatiquement supprimé
    à la fin de l'exécution, et retourne les octets MP4 en mémoire.
    """
    eff_dur = min(DUREE_TOTALE, max(3.0, float(duree_sec)))
    total_frames = int(eff_dur * FPS)
    base_terrain = generer_terrain()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_mp4 = os.path.join(tmpdir, "convoc_temp.mp4")

        cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OW}x{OH}", "-r", str(FPS), "-i", "-"]
        has_audio = bool(audio_path and os.path.isfile(audio_path))
        if has_audio:
            cmd += ["-i", audio_path]

        cmd += [
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "ultrafast",
            "-crf", "23",
        ]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "128k", "-t", str(eff_dur), "-shortest"]
        else:
            cmd += ["-t", str(eff_dur)]

        cmd.append(tmp_mp4)

        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for frame_idx in range(total_frames):
                pil_rgb = _composer_frame_pil(
                    numero_frame=frame_idx,
                    base_terrain=base_terrain,
                    team1_cards=team1_cards,
                    team2_cards=team2_cards,
                    font_path=font_path,
                )
                proc.stdin.write(pil_rgb.tobytes())
            proc.stdin.close()
            _, stderr_out = proc.communicate(timeout=180)

            if proc.returncode != 0 or not os.path.isfile(tmp_mp4):
                return None, f"Erreur ffmpeg (code {proc.returncode}) : {stderr_out.decode('utf-8', errors='ignore')[-400:]}"

            with open(tmp_mp4, "rb") as f:
                video_bytes = f.read()

            return video_bytes, ""
        except FileNotFoundError:
            return None, "`ffmpeg` est introuvable sur l'environnement. Ajoute `ffmpeg` dans `packages.txt`."
        except Exception as exc:
            return None, f"Erreur génération vidéo : {exc}"