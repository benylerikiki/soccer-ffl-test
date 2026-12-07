import base64
import datetime
import glob
from io import BytesIO
import json
import os
import random
import re
import sqlite3
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import streamlit as st
import streamlit.components.v1 as components

from video_convoc import generer_video_convocation_bytes
from db_sync import (
    DEFAULT_PHOTO_SIZE_PCT,
    DEFAULT_PHOTO_X_PCT,
    DEFAULT_PHOTO_Y_PCT,
    delete_field_catalog_item,
    delete_field_position,
    init_database,
    insert_history_match,
    load_cards_config_df,
    load_field_positions_df,
    load_fields_catalog_df,
    load_generations_config_df,
    load_history_df,
    load_injuries_states_df,
    load_jokers_df,
    load_players_df,
    rename_field_display_name,
    resolve_field_image_src,
    save_cards_config_df,
    save_field_position,
    save_injuries_states_df,
    save_jokers_df,
    save_players_df,
    text_to_score,
    upsert_field_catalog_item,
)

DB_PATH = "soccer_ffl.db"
FIELDS_DIR = "terrains"
FONTS_DIR = "fonts"
DRAG_COMP_DIR = "drag_calib"
FONT_PICKER_DIR = "font_picker_comp"
PHOTOS_DIRS = ["photo_joueur", "photos", "images", "joueurs", "."]
CARD_DIRS = ["carte_fut", "cards_fut", "."]
DEFAULT_FONT_FILENAME = "Dusha-FIFA WorldCup 2018.ttf"

DEFAULT_NAME_SIZE_PX = 18.0
DEFAULT_NAME_X_PCT = 50.0
DEFAULT_NAME_Y_PCT = 84.0
DEFAULT_PITCH_CARD_SIZE_PCT = 9.0

CARD_NUM_COLS = [
    "Taille (%)",
    "Pos_X (%)",
    "Pos_Y (%)",
    "Nom_Taille (px)",
    "Nom_Pos_X (%)",
    "Nom_Pos_Y (%)",
]

INTRO_CANDIDATES = [
    "Intro.jpeg",
    "Intro.jpg",
    "intro.jpeg",
    "intro.jpg",
    os.path.join("images", "Intro.jpeg"),
    os.path.join("assets", "Intro.jpeg"),
]

os.makedirs(FIELDS_DIR, exist_ok=True)
os.makedirs(FONTS_DIR, exist_ok=True)
os.makedirs(DRAG_COMP_DIR, exist_ok=True)
os.makedirs(FONT_PICKER_DIR, exist_ok=True)

DEFAULT_SLOTS = [
    ("T1_1", "Équipe 1 — Poste 1", 14.0, 24.0, 1.0),
    ("T1_2", "Équipe 1 — Poste 2", 28.0, 34.0, 1.0),
    ("T1_3", "Équipe 1 — Poste 3", 28.0, 68.0, 1.0),
    ("T1_4", "Équipe 1 — Poste 4", 42.0, 28.0, 1.0),
    ("T1_5", "Équipe 1 — Poste 5", 42.0, 72.0, 1.0),
    ("T2_1", "Équipe 2 — Poste 1", 86.0, 76.0, 1.0),
    ("T2_2", "Équipe 2 — Poste 2", 72.0, 66.0, 1.0),
    ("T2_3", "Équipe 2 — Poste 3", 72.0, 32.0, 1.0),
    ("T2_4", "Équipe 2 — Poste 4", 58.0, 72.0, 1.0),
    ("T2_5", "Équipe 2 — Poste 5", 58.0, 28.0, 1.0),
]

DEFAULT_SERIES = ["card", "fc-26", "fc-27", "fut-20", "fut-21", "fut-22", "fut-23", "fut-24", "fut-25"]

st.set_page_config(
    page_title="Soccer FFL Kompo",
    page_icon="⚽",
    layout="wide",
)

init_database()


# ==============================================================================
# COMPOSANT BIDIRECTIONNEL SOURIS + TACTILE MOBILE (POINTER EVENTS)
# ==============================================================================
_DRAG_COMPONENT_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: transparent;
    overflow: hidden;
    user-select: none;
    -webkit-user-select: none;
  }
  * { box-sizing: border-box; }
  #stage {
    position: relative;
    width: 100%;
    height: 100%;
    margin: 0 auto;
    overflow: hidden;
    touch-action: none;
  }
  .draggable-item {
    cursor: grab;
    touch-action: none;
  }
  .draggable-item.dragging {
    cursor: grabbing;
    z-index: 99 !important;
    filter: drop-shadow(0 0 8px rgba(0, 240, 255, 0.95));
  }
  .crosshair-h {
    position: absolute;
    left: 0;
    right: 0;
    height: 1px;
    background: rgba(0, 240, 255, 0.75);
    pointer-events: none;
    z-index: 80;
    display: none;
  }
  .crosshair-v {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 1px;
    background: rgba(0, 240, 255, 0.75);
    pointer-events: none;
    z-index: 80;
    display: none;
  }
  .coord-badge {
    position: absolute;
    top: 8px;
    right: 8px;
    background: rgba(15, 23, 42, 0.86);
    color: #00f0ff;
    border: 1px solid rgba(0, 240, 255, 0.55);
    border-radius: 8px;
    padding: 4px 9px;
    font-size: 12px;
    font-family: monospace;
    z-index: 100;
    pointer-events: none;
  }
</style>
</head>
<body>
<div id="stage"></div>
<script>
  function sendToStreamlit(type, data) {
    window.parent.postMessage(Object.assign({
      isStreamlitMessage: true,
      type: type
    }, data), "*");
  }

  let dragCounter = 0;

  function renderStage(args) {
    const stage = document.getElementById("stage");
    const h = args.height || 400;
    stage.style.height = h + "px";
    if (args.max_width) {
      stage.style.maxWidth = args.max_width;
    } else {
      stage.style.maxWidth = "100%";
    }
    if (args.aspect_ratio) {
      stage.style.aspectRatio = args.aspect_ratio;
    } else {
      stage.style.aspectRatio = "auto";
    }

    stage.innerHTML = (args.html || "") +
      "<div id='ch-h' class='crosshair-h'></div>" +
      "<div id='ch-v' class='crosshair-v'></div>" +
      "<div id='coord-badge' class='coord-badge'>" + (args.badge_text || "Glisse à la souris ou au doigt") + "</div>";

    const chH = document.getElementById("ch-h");
    const chV = document.getElementById("ch-v");
    const badge = document.getElementById("coord-badge");
    const items = stage.querySelectorAll("[data-drag-id]");

    items.forEach((el) => {
      el.classList.add("draggable-item");
      let activePointerId = null;
      let startClientX = 0;
      let startClientY = 0;
      let origXPct = parseFloat(el.dataset.x || "50");
      let origYPct = parseFloat(el.dataset.y || "50");
      let curXPct = origXPct;
      let curYPct = origYPct;

      el.addEventListener("pointerdown", (e) => {
        if (activePointerId !== null) return;
        e.preventDefault();
        e.stopPropagation();
        activePointerId = e.pointerId;
        el.setPointerCapture(e.pointerId);
        el.classList.add("dragging");

        startClientX = e.clientX;
        startClientY = e.clientY;
        origXPct = parseFloat(el.dataset.x || "50");
        origYPct = parseFloat(el.dataset.y || "50");
        curXPct = origXPct;
        curYPct = origYPct;

        chH.style.display = "block";
        chV.style.display = "block";
        chH.style.top = curYPct + "%";
        chV.style.left = curXPct + "%";
        badge.textContent = (el.dataset.label || el.dataset.dragId) + " : X=" + curXPct.toFixed(1) + "% | Y=" + curYPct.toFixed(1) + "%";
      });

      el.addEventListener("pointermove", (e) => {
        if (e.pointerId !== activePointerId) return;
        e.preventDefault();
        const rect = stage.getBoundingClientRect();
        if (!rect.width || !rect.height) return;

        const dxPct = ((e.clientX - startClientX) / rect.width) * 100.0;
        const dyPct = ((e.clientY - startClientY) / rect.height) * 100.0;

        const minX = parseFloat(el.dataset.minX || "0");
        const maxX = parseFloat(el.dataset.maxX || "100");
        const minY = parseFloat(el.dataset.minY || "0");
        const maxY = parseFloat(el.dataset.maxY || "100");

        curXPct = Math.max(minX, Math.min(maxX, Math.round((origXPct + dxPct) * 2) / 2));
        curYPct = Math.max(minY, Math.min(maxY, Math.round((origYPct + dyPct) * 2) / 2));

        el.style.left = curXPct + "%";
        el.style.top = curYPct + "%";
        chH.style.top = curYPct + "%";
        chV.style.left = curXPct + "%";
        badge.textContent = (el.dataset.label || el.dataset.dragId) + " : X=" + curXPct.toFixed(1) + "% | Y=" + curYPct.toFixed(1) + "%";
      });

      function finishDrag(e) {
        if (e.pointerId !== activePointerId) return;
        try { el.releasePointerCapture(e.pointerId); } catch (_) {}
        activePointerId = null;
        el.classList.remove("dragging");
        chH.style.display = "none";
        chV.style.display = "none";

        el.dataset.x = String(curXPct);
        el.dataset.y = String(curYPct);
        dragCounter += 1;

        sendToStreamlit("streamlit:setComponentValue", {
          value: {
            id: el.dataset.dragId,
            x: curXPct,
            y: curYPct,
            seq: dragCounter
          }
        });
      }

      el.addEventListener("pointerup", finishDrag);
      el.addEventListener("pointercancel", finishDrag);
    });

    sendToStreamlit("streamlit:setFrameHeight", { height: h + 4 });
  }

  window.addEventListener("message", (event) => {
    if (event.data && event.data.type === "streamlit:render") {
      renderStage(event.data.args || {});
    }
  });

  sendToStreamlit("streamlit:componentReady", { apiVersion: 1 });
  sendToStreamlit("streamlit:setFrameHeight", { height: 420 });
</script>
</body>
</html>
"""


def _get_drag_stage_component():
    index_path = os.path.join(DRAG_COMP_DIR, "index.html")
    write_needed = True
    if os.path.isfile(index_path):
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                if f.read() == _DRAG_COMPONENT_HTML:
                    write_needed = False
        except Exception:
            write_needed = True
    if write_needed:
        with open(index_path, "w", encoding="utf-8") as f:
            f.write(_DRAG_COMPONENT_HTML)
    return components.declare_component("ffl_drag_stage", path=DRAG_COMP_DIR)


_drag_stage_widget = _get_drag_stage_component()


# ==============================================================================
# COMPOSANT SÉLECTEUR VISUEL DE POLICE (CHAQUE POLICE RENDUE DANS SON STYLE)
# ==============================================================================
_FONT_PICKER_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    background: transparent;
    font-family: sans-serif;
  }
  * { box-sizing: border-box; }
  .picker-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 8px;
    padding: 4px 2px;
  }
  .font-card {
    border: 1px solid rgba(148, 163, 184, 0.35);
    background: rgba(15, 23, 42, 0.65);
    color: #f8fafc;
    border-radius: 10px;
    padding: 8px 12px;
    cursor: pointer;
    text-align: left;
    transition: all 0.15s ease;
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-height: 54px;
  }
  .font-card:hover {
    border-color: #38bdf8;
    background: rgba(30, 41, 59, 0.92);
    transform: translateY(-1px);
  }
  .font-card.active {
    border: 2px solid #00f0ff;
    background: rgba(0, 240, 255, 0.14);
    box-shadow: 0 0 12px rgba(0, 240, 255, 0.25);
  }
  .font-sample {
    font-size: 19px;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .font-meta {
    font-family: monospace;
    font-size: 10px;
    color: #94a3b8;
    margin-top: 3px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
</head>
<body>
<style id="dynamic-faces"></style>
<div id="grid" class="picker-grid"></div>
<script>
  function sendToStreamlit(type, data) {
    window.parent.postMessage(Object.assign({
      isStreamlitMessage: true,
      type: type
    }, data), "*");
  }

  let clickSeq = 0;

  function renderFonts(args) {
    const styleEl = document.getElementById("dynamic-faces");
    const grid = document.getElementById("grid");
    styleEl.textContent = args.faces_css || "";

    const items = args.items || [];
    const selectedKey = args.selected || "";
    grid.innerHTML = "";

    items.forEach((it) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "font-card" + (it.file_name === selectedKey ? " active" : "");

      const sample = document.createElement("div");
      sample.className = "font-sample";
      sample.style.fontFamily = "'" + it.family + "', sans-serif";
      sample.textContent = it.label;

      const meta = document.createElement("div");
      meta.className = "font-meta";
      meta.textContent = it.file_name;

      btn.appendChild(sample);
      btn.appendChild(meta);

      btn.addEventListener("click", () => {
        clickSeq += 1;
        sendToStreamlit("streamlit:setComponentValue", {
          value: { file_name: it.file_name, seq: clickSeq }
        });
      });

      grid.appendChild(btn);
    });

    requestAnimationFrame(() => {
      const h = Math.min(340, Math.max(72, document.body.scrollHeight + 6));
      document.body.style.overflowY = document.body.scrollHeight > 340 ? "auto" : "hidden";
      sendToStreamlit("streamlit:setFrameHeight", { height: h });
    });
  }

  window.addEventListener("message", (event) => {
    if (event.data && event.data.type === "streamlit:render") {
      renderFonts(event.data.args || {});
    }
  });

  sendToStreamlit("streamlit:componentReady", { apiVersion: 1 });
  sendToStreamlit("streamlit:setFrameHeight", { height: 180 });
</script>
</body>
</html>
"""


def _get_font_picker_component():
    index_path = os.path.join(FONT_PICKER_DIR, "index.html")
    write_needed = True
    if os.path.isfile(index_path):
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                if f.read() == _FONT_PICKER_HTML:
                    write_needed = False
        except Exception:
            write_needed = True
    if write_needed:
        with open(index_path, "w", encoding="utf-8") as f:
            f.write(_FONT_PICKER_HTML)
    return components.declare_component("ffl_font_picker", path=FONT_PICKER_DIR)


_font_picker_widget = _get_font_picker_component()


def _find_sqlite_db_path() -> str:
    if os.path.isfile(DB_PATH):
        return DB_PATH
    dbs = sorted(glob.glob("*.db"))
    return dbs[0] if dbs else DB_PATH


def _ensure_cards_tables_schema(db_file: str):
    expected_cols = {
        "Carte": ("TEXT", None),
        "Génération": ("TEXT", None),
        "Taille (%)": ("REAL", float(DEFAULT_PHOTO_SIZE_PCT)),
        "Pos_X (%)": ("REAL", float(DEFAULT_PHOTO_X_PCT)),
        "Pos_Y (%)": ("REAL", float(DEFAULT_PHOTO_Y_PCT)),
        "Nom_Taille (px)": ("REAL", float(DEFAULT_NAME_SIZE_PX)),
        "Nom_Pos_X (%)": ("REAL", float(DEFAULT_NAME_X_PCT)),
        "Nom_Pos_Y (%)": ("REAL", float(DEFAULT_NAME_Y_PCT)),
    }
    try:
        with sqlite3.connect(db_file) as conn:
            cur = conn.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            for tbl in ("cartes_config", "generation_config"):
                if tbl not in tables:
                    continue
                existing = [r[1] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()]
                for col_name, (col_type, def_val) in expected_cols.items():
                    if col_name not in existing:
                        cur.execute(f'ALTER TABLE {tbl} ADD COLUMN "{col_name}" {col_type}')
                        if def_val is not None:
                            cur.execute(f'UPDATE {tbl} SET "{col_name}" = ? WHERE "{col_name}" IS NULL', (def_val,))
                if "Carte" in existing and "Génération" not in existing:
                    cur.execute(f'UPDATE {tbl} SET "Génération" = "Carte" WHERE "Génération" IS NULL')
                if "Génération" in existing and "Carte" not in existing:
                    cur.execute(f'UPDATE {tbl} SET "Carte" = "Génération" WHERE "Carte" IS NULL')
            conn.commit()
    except Exception:
        pass


def _ensure_jokers_table_schema(db_file: str):
    expected_cols = {
        "Nom Joker": "TEXT",
        "Joueur Rattaché": "TEXT",
        "Note Globale": "INTEGER",
        "Attaque": "INTEGER",
        "Défense": "INTEGER",
        "Gardien": "INTEGER",
        "Collectif": "INTEGER",
        "Photo": "TEXT",
    }
    try:
        with sqlite3.connect(db_file) as conn:
            cur = conn.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            if "jokers" not in tables:
                return
            existing = [r[1] for r in cur.execute("PRAGMA table_info(jokers)").fetchall()]
            for col_name, col_type in expected_cols.items():
                if col_name not in existing:
                    cur.execute(f'ALTER TABLE jokers ADD COLUMN "{col_name}" {col_type}')
            conn.commit()
    except Exception:
        pass


_ensure_cards_tables_schema(_find_sqlite_db_path())
_ensure_jokers_table_schema(_find_sqlite_db_path())


def _find_intro_image_path() -> str:
    for p in INTRO_CANDIDATES:
        if os.path.isfile(p):
            return p
    return ""


def _render_home_screen() -> bool:
    if st.session_state.get("home_entered", False):
        return True

    intro_path = _find_intro_image_path()

    _, center_col, _ = st.columns([1, 1.35, 1])
    with center_col:
        st.markdown(
            """
            <style>
            div[data-testid="stImage"] img {
                border-radius: 14px;
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
            }
            div[data-testid="stButton"] button[kind="primary"] {
                font-size: 1.1rem;
                font-weight: 700;
                padding: 0.75rem 1rem;
                border-radius: 12px;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )

        if intro_path:
            st.image(intro_path, use_container_width=True)
        else:
            st.warning("Fichier `Intro.jpeg` introuvable à la racine du dépôt.")

        if st.button("Entrez faire votre Kompo", type="primary", use_container_width=True, key="btn_enter_kompo"):
            st.session_state["home_entered"] = True
            st.rerun()

    st.stop()
    return False


_render_home_screen()


def _normalize_token(txt: str) -> str:
    s = str(txt or "").lower().strip()
    replacements = {
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "à": "a", "â": "a", "ä": "a",
        "î": "i", "ï": "i",
        "ô": "o", "ö": "o",
        "ù": "u", "û": "u", "ü": "u",
        "ç": "c",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    return re.sub(r"[^a-z0-9\s]", " ", s)


def _slug_name(txt: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize_token(txt)).strip("_")


def _clamp_gk_score(val) -> int:
    try:
        num = int(round(float(str(val).replace(",", ".").strip())))
    except Exception:
        num = text_to_score(val)
    return 1 if num >= 1 else 0


def _cast_card_df_float(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    defaults = {
        "Taille (%)": float(DEFAULT_PHOTO_SIZE_PCT),
        "Pos_X (%)": float(DEFAULT_PHOTO_X_PCT),
        "Pos_Y (%)": float(DEFAULT_PHOTO_Y_PCT),
        "Nom_Taille (px)": float(DEFAULT_NAME_SIZE_PX),
        "Nom_Pos_X (%)": float(DEFAULT_NAME_X_PCT),
        "Nom_Pos_Y (%)": float(DEFAULT_NAME_Y_PCT),
    }
    for col, fb in defaults.items():
        if col in out.columns:
            out[col] = pd.to_numeric(out[col].astype(str).str.replace(",", "."), errors="coerce").fillna(fb).astype("float64")
        else:
            out[col] = pd.Series([fb] * len(out), dtype="float64")
    return out


# ==============================================================================
# CACHES DONNÉES, MÉDIAS & POLICES
# ==============================================================================
@st.cache_data(show_spinner=False)
def _cached_players_df() -> pd.DataFrame:
    return load_players_df()


@st.cache_data(show_spinner=False)
def _cached_jokers_df() -> pd.DataFrame:
    return load_jokers_df()


@st.cache_data(show_spinner=False)
def _cached_states_df() -> pd.DataFrame:
    return load_injuries_states_df()


@st.cache_data(show_spinner=False)
def _cached_field_positions_df() -> pd.DataFrame:
    return load_field_positions_df()


@st.cache_data(show_spinner=False)
def _cached_generations_cfg_df() -> pd.DataFrame:
    return load_generations_config_df()


@st.cache_data(show_spinner=False)
def _cached_cards_cfg_df() -> pd.DataFrame:
    return load_cards_config_df()


@st.cache_data(show_spinner=False)
def _cached_history_df() -> pd.DataFrame:
    return load_history_df()


def _invalidate_data_caches():
    _cached_players_df.clear()
    _cached_jokers_df.clear()
    _cached_states_df.clear()
    _cached_field_positions_df.clear()
    _cached_generations_cfg_df.clear()
    _cached_cards_cfg_df.clear()
    _cached_history_df.clear()
    _sync_local_fields_and_load_catalog.clear()
    st.session_state["cards_cfg_editor_nonce"] = int(st.session_state.get("cards_cfg_editor_nonce", 0)) + 1


# ==============================================================================
# IMPORTS / RÉPARATIONS EXCEL & SCHÉMA SQLITE
# ==============================================================================
def _import_players_from_local_excel() -> tuple[bool, str]:
    xlsx_files = sorted(glob.glob("*.xlsx"))
    alias_map = {
        "nom du joueur": "Nom du Joueur",
        "nom joueur": "Nom du Joueur",
        "joueur": "Nom du Joueur",
        "nom": "Nom du Joueur",
        "surnoms": "Surnoms",
        "surnom": "Surnoms",
        "pseudo": "Surnoms",
        "note globale": "Note Globale",
        "note": "Note Globale",
        "attaque": "Attaque",
        "att": "Attaque",
        "defense": "Défense",
        "def": "Défense",
        "gardien": "Gardien",
        "gk": "Gardien",
        "collectif": "Collectif",
        "col": "Collectif",
        "photo": "Photo",
        "image": "Photo",
    }

    for fpath in xlsx_files:
        fname_l = os.path.basename(fpath).lower()
        if "carte" in fname_l or "config" in fname_l or "joker" in fname_l:
            continue
        try:
            xl = pd.ExcelFile(fpath)
            target_sheets = [s for s in xl.sheet_names if "joueur" in s.lower() or "player" in s.lower()]
            if not target_sheets:
                target_sheets = [xl.sheet_names[0]]

            for sh in target_sheets:
                raw = pd.read_excel(fpath, sheet_name=sh)
                if raw.empty:
                    continue
                renamed = {}
                for c in raw.columns:
                    norm_c = _normalize_token(str(c)).strip()
                    if norm_c in alias_map:
                        renamed[c] = alias_map[norm_c]
                raw = raw.rename(columns=renamed)
                if "Nom du Joueur" not in raw.columns:
                    continue

                raw["Nom du Joueur"] = raw["Nom du Joueur"].fillna("").astype(str).str.strip()
                raw = raw[raw["Nom du Joueur"] != ""].copy()
                if raw.empty:
                    continue

                for col_num in ["Attaque", "Défense", "Collectif"]:
                    if col_num in raw.columns:
                        raw[col_num] = raw[col_num].apply(lambda v: text_to_score(v))
                    else:
                        raw[col_num] = 5

                if "Gardien" in raw.columns:
                    raw["Gardien"] = raw["Gardien"].apply(_clamp_gk_score)
                else:
                    raw["Gardien"] = 0

                if "Note Globale" in raw.columns:
                    raw["Note Globale"] = raw["Note Globale"].apply(lambda v: text_to_score(v))
                else:
                    raw["Note Globale"] = ((raw["Attaque"] + raw["Défense"] + raw["Collectif"]) / 3).round().astype(int)

                if "Surnoms" not in raw.columns:
                    raw["Surnoms"] = pd.Series([""] * len(raw), dtype="object")
                else:
                    raw["Surnoms"] = raw["Surnoms"].astype("object").fillna("").astype(str)

                if "Photo" not in raw.columns:
                    raw["Photo"] = pd.Series([""] * len(raw), dtype="object")
                else:
                    raw["Photo"] = raw["Photo"].astype("object").fillna("").astype(str).str.strip()

                cols_order = ["Nom du Joueur", "Surnoms", "Note Globale", "Attaque", "Défense", "Gardien", "Collectif", "Photo"]
                save_players_df(raw[cols_order])
                _invalidate_data_caches()
                return True, f"{len(raw)} joueur(s) importé(s) depuis `{fpath}` (feuille `{sh}`)."
        except Exception:
            continue

    return False, "Aucun fichier Excel joueurs valide trouvé à la racine."


def _repair_and_load_jokers() -> pd.DataFrame:
    df = _cached_jokers_df()
    has_valid_names = (
        not df.empty
        and "Nom Joker" in df.columns
        and df["Nom Joker"].astype(str).str.strip().replace({"nan": "", "None": ""}).ne("").any()
    )
    if has_valid_names:
        return df

    db_file = _find_sqlite_db_path()
    _ensure_jokers_table_schema(db_file)
    if os.path.isfile(db_file):
        try:
            with sqlite3.connect(db_file) as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                for tbl in tables:
                    if "joker" not in tbl.lower():
                        continue
                    raw_df = pd.read_sql_query(f'SELECT * FROM "{tbl}"', conn)
                    if raw_df.empty:
                        continue
                    name_col = None
                    for c in raw_df.columns:
                        nc = _normalize_token(str(c))
                        if any(k in nc for k in ("joker", "nom", "pseudo", "name")):
                            if raw_df[c].astype(str).str.strip().replace({"nan": "", "None": ""}).ne("").any():
                                name_col = c
                                break
                    if name_col is None:
                        name_col = raw_df.columns[0]
                    raw_df["Nom Joker"] = raw_df[name_col].fillna("").astype(str).str.strip()
                    raw_df = raw_df[~raw_df["Nom Joker"].str.lower().isin(["", "nan", "none"])].copy()
                    if not raw_df.empty:
                        save_jokers_df(raw_df)
                        _invalidate_data_caches()
                        return _cached_jokers_df()
        except Exception:
            pass

    if os.path.isfile("database_jokers.xlsx"):
        ok, _ = _import_jokers_from_local_excel()
        if ok:
            return _cached_jokers_df()

    return df


def _import_jokers_from_local_excel() -> tuple[bool, str]:
    db_file = _find_sqlite_db_path()
    _ensure_jokers_table_schema(db_file)

    candidates = ["database_jokers.xlsx"] + [
        f for f in sorted(glob.glob("*.xlsx"))
        if "joker" in os.path.basename(f).lower() and os.path.basename(f) != "database_jokers.xlsx"
    ]

    last_err = ""
    for fpath in candidates:
        if not os.path.isfile(fpath):
            continue
        try:
            xl = pd.ExcelFile(fpath)
            for sh in xl.sheet_names:
                raw = pd.read_excel(fpath, sheet_name=sh)
                if raw.empty:
                    continue

                raw = raw.dropna(how="all").copy()
                col_map = {}
                for c in raw.columns:
                    nc = _normalize_token(str(c)).strip()
                    if any(k in nc for k in ("joker", "nom", "pseudo", "name")) and "rattache" not in nc and "joueur" not in nc:
                        col_map[c] = "Nom Joker"
                    elif "rattache" in nc or "joueur" in nc:
                        col_map[c] = "Joueur Rattaché"
                    elif "note" in nc:
                        col_map[c] = "Note Globale"
                    elif "att" in nc:
                        col_map[c] = "Attaque"
                    elif "def" in nc:
                        col_map[c] = "Défense"
                    elif "gard" in nc or nc == "gk":
                        col_map[c] = "Gardien"
                    elif "col" in nc:
                        col_map[c] = "Collectif"
                    elif "photo" in nc or "img" in nc:
                        col_map[c] = "Photo"

                raw = raw.rename(columns=col_map)
                if "Nom Joker" not in raw.columns:
                    raw["Nom Joker"] = raw.iloc[:, 0].fillna("").astype(str).str.strip()

                raw["Nom Joker"] = raw["Nom Joker"].fillna("").astype(str).str.strip()
                raw = raw[~raw["Nom Joker"].str.lower().isin(["", "nan", "none"])].copy()
                if raw.empty:
                    continue

                for col_num in ["Attaque", "Défense", "Collectif"]:
                    if col_num in raw.columns:
                        raw[col_num] = raw[col_num].apply(lambda v: text_to_score(v))
                    else:
                        raw[col_num] = 5

                if "Gardien" in raw.columns:
                    raw["Gardien"] = raw["Gardien"].apply(_clamp_gk_score)
                else:
                    raw["Gardien"] = 0

                if "Note Globale" in raw.columns:
                    raw["Note Globale"] = raw["Note Globale"].apply(lambda v: text_to_score(v))
                else:
                    raw["Note Globale"] = ((raw["Attaque"] + raw["Défense"] + raw["Collectif"]) / 3).round().astype(int)

                if "Joueur Rattaché" not in raw.columns:
                    raw["Joueur Rattaché"] = pd.Series(["Aucun"] * len(raw), dtype="object")
                else:
                    raw["Joueur Rattaché"] = raw["Joueur Rattaché"].astype("object").fillna("Aucun").astype(str).str.strip()
                    raw.loc[raw["Joueur Rattaché"].str.lower().isin(["", "nan", "none"]), "Joueur Rattaché"] = "Aucun"

                if "Photo" not in raw.columns:
                    raw["Photo"] = pd.Series([""] * len(raw), dtype="object")
                else:
                    raw["Photo"] = raw["Photo"].astype("object").fillna("").astype(str).str.strip()
                    raw.loc[raw["Photo"].str.lower().isin(["nan", "none"]), "Photo"] = ""

                cols_order = ["Nom Joker", "Joueur Rattaché", "Note Globale", "Attaque", "Défense", "Gardien", "Collectif", "Photo"]
                clean_df = raw[cols_order].reset_index(drop=True)

                with sqlite3.connect(db_file) as conn:
                    clean_df.to_sql("jokers", conn, if_exists="replace", index=False)

                _invalidate_data_caches()
                return True, f"{len(clean_df)} joker(s) importé(s) depuis `{fpath}` (feuille `{sh}`)."
        except Exception as exc:
            last_err = f"{fpath} -> {exc}"

    return False, f"Échec de l'import de `database_jokers.xlsx`. Détail : {last_err or 'feuille vide'}"


def _persist_cards_config_full(df_to_save: pd.DataFrame):
    db_file = _find_sqlite_db_path()
    _ensure_cards_tables_schema(db_file)

    df = df_to_save.copy()
    gen_col = "Génération" if "Génération" in df.columns else ("Carte" if "Carte" in df.columns else df.columns[0])
    df["Génération"] = df[gen_col].astype("object").fillna("").astype(str).str.strip()
    df = df[df["Génération"] != ""].copy()
    df["Carte"] = df["Génération"]

    df = _cast_card_df_float(df)

    ordered_cols = [
        "Carte",
        "Génération",
        "Taille (%)",
        "Pos_X (%)",
        "Pos_Y (%)",
        "Nom_Taille (px)",
        "Nom_Pos_X (%)",
        "Nom_Pos_Y (%)",
    ]
    clean = df[ordered_cols].drop_duplicates(subset=["Génération"], keep="last").reset_index(drop=True)

    with sqlite3.connect(db_file) as conn:
        clean.to_sql("cartes_config", conn, if_exists="replace", index=False)
        clean[["Génération", "Taille (%)", "Pos_X (%)", "Pos_Y (%)", "Nom_Taille (px)", "Nom_Pos_X (%)", "Nom_Pos_Y (%)"]].to_sql(
            "generation_config", conn, if_exists="replace", index=False
        )

    _invalidate_data_caches()


def _repair_and_import_cards_config() -> tuple[bool, str]:
    db_file = _find_sqlite_db_path()
    _ensure_cards_tables_schema(db_file)

    cfg_candidates = ["database_cartes_config.xlsx"] + [
        f for f in sorted(glob.glob("*.xlsx")) if "carte" in f.lower() or "config" in f.lower()
    ]
    for fpath in cfg_candidates:
        if not os.path.isfile(fpath):
            continue
        try:
            raw = pd.read_excel(fpath, sheet_name=0)
            if raw.empty:
                continue

            col_rename = {}
            for c in raw.columns:
                nc = _normalize_token(str(c)).strip()
                if nc in ("generation", "carte", "serie", "card"):
                    col_rename[c] = "Génération"
                elif "nom" in nc and ("taille" in nc or "size" in nc):
                    col_rename[c] = "Nom_Taille (px)"
                elif "nom" in nc and ("pos x" in nc or nc.endswith("x")):
                    col_rename[c] = "Nom_Pos_X (%)"
                elif "nom" in nc and ("pos y" in nc or nc.endswith("y")):
                    col_rename[c] = "Nom_Pos_Y (%)"
                elif "taille" in nc or "size" in nc:
                    col_rename[c] = "Taille (%)"
                elif "pos x" in nc or nc == "x":
                    col_rename[c] = "Pos_X (%)"
                elif "pos y" in nc or nc == "y":
                    col_rename[c] = "Pos_Y (%)"
            raw = raw.rename(columns=col_rename)

            if "Génération" not in raw.columns:
                raw["Génération"] = raw.iloc[:, 0].astype(str)

            _persist_cards_config_full(raw)
            return True, f"Configuration des cartes importée depuis `{fpath}` ({len(raw)} ligne(s))."
        except Exception as exc:
            return False, f"Erreur lors de l'import de `{fpath}` : {exc}"

    return False, "Fichier `database_cartes_config.xlsx` introuvable à la racine du dépôt."


def _dir_signature(folders: list[str]) -> tuple:
    sig = []
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        try:
            for fname in sorted(os.listdir(folder)):
                fpath = os.path.join(folder, fname) if folder != "." else fname
                if os.path.isfile(fpath):
                    sig.append((folder, fname, os.path.getmtime(fpath)))
        except Exception:
            continue
    return tuple(sig)


@st.cache_data(show_spinner=False)
def _build_photos_file_index(_sig: tuple = ()) -> dict[str, str]:
    index: dict[str, str] = {}
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    for folder in PHOTOS_DIRS:
        if not os.path.isdir(folder):
            continue
        try:
            for fname in sorted(os.listdir(folder)):
                fpath = os.path.join(folder, fname) if folder != "." else fname
                if not os.path.isfile(fpath):
                    continue
                stem, ext = os.path.splitext(fname)
                if ext.lower() not in exts:
                    continue
                index.setdefault(fname.lower(), fpath)
                index.setdefault(stem.lower(), fpath)
                index.setdefault(_slug_name(stem), fpath)
        except Exception:
            continue
    return index


def _locate_photo_path(photo_val: str, player_name: str, photo_index: dict[str, str]) -> str:
    p = str(photo_val or "").strip()
    if p.lower() == "nan":
        p = ""

    if p.startswith("data:image") or p.startswith("http://") or p.startswith("https://"):
        return p

    keys_to_try: list[str] = []
    if p:
        keys_to_try.append(p.lower())
        stem_p = os.path.splitext(p)[0]
        keys_to_try.append(stem_p.lower())
        keys_to_try.append(_slug_name(stem_p))

    if player_name:
        slug_n = _slug_name(player_name)
        flat_n = re.sub(r"[^a-z0-9]", "", _normalize_token(player_name))
        keys_to_try.extend([player_name.strip().lower(), slug_n, flat_n])

    for k in keys_to_try:
        if k and k in photo_index:
            return photo_index[k]
    return ""


@st.cache_data(show_spinner=False)
def _file_to_data_url_cached(fpath: str, mtime: float) -> str:
    ext = os.path.splitext(fpath)[1].lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    mime = mime_map.get(ext, "image/png")
    with open(fpath, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _get_photo_data_url(photo_val: str, player_name: str, photo_index: dict[str, str]) -> str:
    loc = _locate_photo_path(photo_val, player_name, photo_index)
    if not loc:
        return ""
    if loc.startswith("data:image") or loc.startswith("http://") or loc.startswith("https://"):
        return loc
    if os.path.isfile(loc):
        return _file_to_data_url_cached(loc, os.path.getmtime(loc))
    return ""


@st.cache_data(show_spinner=False)
def _load_local_fonts_catalog(fonts_dir: str = FONTS_DIR, _sig: tuple = ()) -> dict[str, dict]:
    catalog: dict[str, dict] = {}
    if not os.path.isdir(fonts_dir):
        return catalog

    ext_meta = {
        ".ttf": ("font/ttf", "truetype"),
        ".otf": ("font/otf", "opentype"),
        ".woff": ("font/woff", "woff"),
        ".woff2": ("font/woff2", "woff2"),
    }

    for fname in sorted(os.listdir(fonts_dir)):
        fpath = os.path.join(fonts_dir, fname)
        if not os.path.isfile(fpath):
            continue
        stem, ext = os.path.splitext(fname)
        ext_l = ext.lower()
        if ext_l not in ext_meta:
            continue
        mime, fmt = ext_meta[ext_l]
        safe_family = "FFLFont_" + re.sub(r"[^a-zA-Z0-9]", "_", stem)
        try:
            with open(fpath, "rb") as f:
                b64_data = base64.b64encode(f.read()).decode("ascii")
            catalog[fname] = {
                "file_name": fname,
                "label": stem,
                "family": safe_family,
                "mime": mime,
                "format": fmt,
                "b64": b64_data,
            }
        except Exception:
            continue
    return catalog


@st.cache_data(show_spinner=False)
def _scan_card_images(_sig: tuple = ()) -> dict[str, str]:
    found: dict[str, str] = {}
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }

    for folder in CARD_DIRS:
        if not os.path.isdir(folder):
            continue
        for fname in sorted(os.listdir(folder)):
            fpath = os.path.join(folder, fname) if folder != "." else fname
            if not os.path.isfile(fpath):
                continue
            stem, ext = os.path.splitext(fname)
            ext_l = ext.lower()
            if ext_l not in exts:
                continue
            if folder == "." and not stem.lower().startswith("card"):
                continue
            try:
                with open(fpath, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("ascii")
                data_url = f"data:{mime_map[ext_l]};base64,{b64}"
                key_full = f"{folder}/{fname}".lower()
                found[key_full] = data_url
                found[fname.lower()] = data_url
                found[stem.lower()] = data_url
            except Exception:
                continue
    return found


@st.cache_data(show_spinner=False)
def _scan_card_files_by_series(_sig: tuple = ()) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    exts = {".png", ".jpg", ".jpeg", ".webp"}

    for folder in CARD_DIRS:
        if not os.path.isdir(folder):
            continue
        for fname in sorted(os.listdir(folder)):
            fpath = os.path.join(folder, fname) if folder != "." else fname
            if not os.path.isfile(fpath):
                continue
            stem, ext = os.path.splitext(fname)
            if ext.lower() not in exts:
                continue
            stem_l = stem.lower()
            if folder == "." and not stem_l.startswith("card"):
                continue

            if stem_l in ("card", "card_blue", "card_red", "card_yellow") or stem_l.startswith("card_"):
                series_key = "card"
            else:
                m = re.match(r"^([a-z]+-\d+)", stem_l)
                if m:
                    series_key = m.group(1)
                else:
                    series_key = stem_l.split("_")[0].split("-")[0]

            grouped.setdefault(series_key, [])
            if fpath not in grouped[series_key]:
                grouped[series_key].append(fpath)

    return grouped


def _get_three_distinct_cards_for_series(
    series_label: str,
    card_images_map: dict[str, str],
    series_files_map: dict[str, list[str]],
    roll_seed: int = 0,
) -> dict[str, str]:
    s = str(series_label or "card").strip().lower()

    if s == "card":
        def _pick_base(names: list[str]) -> str:
            for nm in names:
                if nm in card_images_map:
                    return card_images_map[nm]
            return next(iter(card_images_map.values()), "")

        return {
            "t1": _pick_base(["card_blue.png", "card_blue", "card.png", "card"]),
            "t2": _pick_base(["card_red.png", "card_red", "card.png", "card"]),
            "joker": _pick_base(["card_yellow.png", "card_yellow", "card.png", "card"]),
        }

    candidates = list(series_files_map.get(s, []))
    if not candidates:
        for k_ser, files_list in series_files_map.items():
            if s in k_ser or k_ser in s:
                for f in files_list:
                    if f not in candidates:
                        candidates.append(f)

    if not candidates:
        return _get_three_distinct_cards_for_series("card", card_images_map, series_files_map, roll_seed)

    rng = random.Random(f"{s}_{roll_seed}")
    shuffled = candidates[:]
    rng.shuffle(shuffled)

    if len(shuffled) >= 3:
        picked_paths = shuffled[:3]
    elif len(shuffled) == 2:
        picked_paths = [shuffled[0], shuffled[1], shuffled[0]]
    else:
        picked_paths = [shuffled[0], shuffled[0], shuffled[0]]

    urls = []
    for fpath in picked_paths:
        key_l = fpath.replace("\\", "/").lower()
        base_l = os.path.basename(fpath).lower()
        src = card_images_map.get(key_l) or card_images_map.get(base_l)
        if not src and os.path.isfile(fpath):
            src = _file_to_data_url_cached(fpath, os.path.getmtime(fpath))
        urls.append(src or "")

    return {
        "t1": urls[0],
        "t2": urls[1],
        "joker": urls[2],
    }


def _get_three_distinct_card_paths_for_series(
    series_label: str,
    series_files_map: dict[str, list[str]],
    roll_seed: int = 0,
) -> dict[str, str]:
    s = str(series_label or "card").strip().lower()

    def _find_exact(names: list[str]) -> str:
        for folder in CARD_DIRS:
            if not os.path.isdir(folder):
                continue
            for nm in names:
                fp = os.path.join(folder, nm) if folder != "." else nm
                if os.path.isfile(fp):
                    return fp
        return ""

    if s == "card":
        return {
            "t1": _find_exact(["card_blue.png", "card.png"]),
            "t2": _find_exact(["card_red.png", "card.png"]),
            "joker": _find_exact(["card_yellow.png", "card.png"]),
        }

    candidates = list(series_files_map.get(s, []))
    if not candidates:
        for k_ser, files_list in series_files_map.items():
            if s in k_ser or k_ser in s:
                for f in files_list:
                    if f not in candidates:
                        candidates.append(f)

    if not candidates:
        return _get_three_distinct_card_paths_for_series("card", series_files_map, roll_seed)

    rng = random.Random(f"{s}_{roll_seed}")
    shuffled = candidates[:]
    rng.shuffle(shuffled)

    if len(shuffled) >= 3:
        picked = shuffled[:3]
    elif len(shuffled) == 2:
        picked = [shuffled[0], shuffled[1], shuffled[0]]
    else:
        picked = [shuffled[0], shuffled[0], shuffled[0]]

    return {
        "t1": picked[0],
        "t2": picked[1],
        "joker": picked[2],
    }


def _get_card_photo_placement(series_label: str, cards_cfg_df: pd.DataFrame) -> dict:
    default_cfg = {
        "size_pct": float(DEFAULT_PHOTO_SIZE_PCT),
        "x_pct": float(DEFAULT_PHOTO_X_PCT),
        "y_pct": float(DEFAULT_PHOTO_Y_PCT),
        "name_size_px": float(DEFAULT_NAME_SIZE_PX),
        "name_x_pct": float(DEFAULT_NAME_X_PCT),
        "name_y_pct": float(DEFAULT_NAME_Y_PCT),
    }
    if cards_cfg_df is None or cards_cfg_df.empty:
        return default_cfg

    gen_col = None
    for c in ("Génération", "Carte"):
        if c in cards_cfg_df.columns:
            gen_col = c
            break
    if not gen_col:
        return default_cfg

    target = str(series_label or "card").strip().lower()
    matched = cards_cfg_df[cards_cfg_df[gen_col].astype(str).str.strip().str.lower() == target]
    if matched.empty:
        matched = cards_cfg_df[cards_cfg_df[gen_col].astype(str).str.strip().str.lower() == "card"]
    if matched.empty:
        return default_cfg

    row = matched.iloc[0]

    def _pick_num(col_candidates: list[str], fallback: float) -> float:
        for cname in col_candidates:
            if cname in row.index and pd.notna(row[cname]):
                try:
                    return float(str(row[cname]).replace(",", ".").strip())
                except Exception:
                    pass
        return fallback

    return {
        "size_pct": _pick_num(["Taille (%)", "Taille", "Photo_Taille", "size_pct"], float(DEFAULT_PHOTO_SIZE_PCT)),
        "x_pct": _pick_num(["Pos_X (%)", "Pos_X", "Photo_X", "x_pct"], float(DEFAULT_PHOTO_X_PCT)),
        "y_pct": _pick_num(["Pos_Y (%)", "Pos_Y", "Photo_Y", "y_pct"], float(DEFAULT_PHOTO_Y_PCT)),
        "name_size_px": _pick_num(["Nom_Taille (px)", "Nom_Taille", "name_size_px"], float(DEFAULT_NAME_SIZE_PX)),
        "name_x_pct": _pick_num(["Nom_Pos_X (%)", "Nom_Pos_X", "name_x_pct"], float(DEFAULT_NAME_X_PCT)),
        "name_y_pct": _pick_num(["Nom_Pos_Y (%)", "Nom_Pos_Y", "name_y_pct"], float(DEFAULT_NAME_Y_PCT)),
    }


def _get_font_face_css(fonts_catalog: dict[str, dict], selected_font_file: str) -> tuple[str, str]:
    font_faces_css = []
    for info in fonts_catalog.values():
        font_faces_css.append(
            f"@font-face {{"
            f"  font-family: '{info['family']}';"
            f"  src: url('data:{info['mime']};base64,{info['b64']}') format('{info['format']}');"
            f"  font-weight: normal;"
            f"  font-style: normal;"
            f"  font-display: swap;"
            f"}}"
        )

    active_info = fonts_catalog.get(selected_font_file)
    if active_info is None and DEFAULT_FONT_FILENAME in fonts_catalog:
        active_info = fonts_catalog[DEFAULT_FONT_FILENAME]
    if active_info is None and fonts_catalog:
        active_info = next(iter(fonts_catalog.values()))

    active_family = active_info["family"] if active_info else "sans-serif"
    return "".join(font_faces_css), active_family


def _apply_local_font_theme(
    fonts_catalog: dict[str, dict],
    selected_font_file: str,
    card_title_px: int,
):
    faces_css, active_family = _get_font_face_css(fonts_catalog, selected_font_file)
    name_px = max(10, int(round(card_title_px * 1.15)))
    css_block = (
        "<style>"
        f"{faces_css}"
        f"html, body, [class*='stApp'], .stMarkdown, .stButton button, .stSelectbox, .stMultiSelect, "
        f".stTextInput, .stTextArea, .ffl-raw-card {{ font-family: '{active_family}', sans-serif !important; }}"
        f".ffl-raw-card {{ position: relative; width: 100%; aspect-ratio: 3 / 4; background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important; color: #ffffff; }}"
        f".ffl-raw-card-name {{ font-size: {name_px}px; }}"
        "</style>"
    )
    st.markdown(css_block, unsafe_allow_html=True)


def _parse_whatsapp_attendance(
    raw_text: str,
    players_df: pd.DataFrame,
    jokers_df: pd.DataFrame,
) -> tuple[list[str], list[str], list[str]]:
    if not raw_text or not raw_text.strip():
        return [], [], []

    aliases: list[tuple[str, str]] = []
    if not players_df.empty:
        for _, r in players_df.iterrows():
            pname = str(r.get("Nom du Joueur", "")).strip()
            if not pname:
                continue
            aliases.append((_normalize_token(pname), pname))
            surnoms = str(r.get("Surnoms", "") or "")
            for s in re.split(r"[,;/|\n]+", surnoms):
                s_clean = _normalize_token(s)
                if len(s_clean) >= 2:
                    aliases.append((s_clean, pname))

    joker_aliases: list[tuple[str, str]] = []
    if not jokers_df.empty and "Nom Joker" in jokers_df.columns:
        for _, r in jokers_df.iterrows():
            jname = str(r.get("Nom Joker", "")).strip()
            if not jname:
                continue
            joker_aliases.append((_normalize_token(jname), jname))
            short_j = re.sub(r"^joker\s+", "", _normalize_token(jname)).strip()
            if len(short_j) >= 2:
                joker_aliases.append((f"joker {short_j}", jname))

    aliases.sort(key=lambda item: len(item[0]), reverse=True)
    joker_aliases.sort(key=lambda item: len(item[0]), reverse=True)

    detected_players: list[str] = []
    detected_jokers: list[str] = []
    unmatched_lines: list[str] = []

    absent_markers = ("absent", "pas la", "pas là", "bless", "forfait", "out", "non dispo", "je peux pas")

    for line in raw_text.splitlines():
        line_str = line.strip()
        if not line_str:
            continue
        norm_line = f" {_normalize_token(line_str)} "

        if any(m in norm_line for m in absent_markers):
            continue

        line_matched = False

        for j_alias, j_real in joker_aliases:
            if re.search(rf"(?<!\w){re.escape(j_alias)}(?!\w)", norm_line):
                if j_real not in detected_jokers:
                    detected_jokers.append(j_real)
                line_matched = True

        if not line_matched:
            joker_match = re.search(r"\bjoker\s+([a-zà-ÿ0-9_-]+)", line_str, flags=re.IGNORECASE)
            if joker_match:
                j_name = f"Joker {joker_match.group(1).strip().title()}"
                if j_name not in detected_jokers:
                    detected_jokers.append(j_name)
                line_matched = True

        for alias_norm, pname in aliases:
            if re.search(rf"(?<!\w){re.escape(alias_norm)}(?!\w)", norm_line):
                if pname not in detected_players:
                    detected_players.append(pname)
                line_matched = True

        if not line_matched and len(re.sub(r"[^a-zA-ZÀ-ÿ]", "", line_str)) >= 2:
            unmatched_lines.append(line_str)

    return detected_players, detected_jokers, unmatched_lines


@st.cache_data(show_spinner=False)
def _sync_local_fields_and_load_catalog(_sig: tuple = ()):
    local_files = sorted([
        f
        for f in os.listdir(FIELDS_DIR)
        if os.path.isfile(os.path.join(FIELDS_DIR, f))
        and os.path.splitext(f)[1].lower() in (".png", ".jpg", ".jpeg", ".webp")
    ])
    cat_df = load_fields_catalog_df()
    cat_map = {
        r["file_key"]: {
            "display_name": r["display_name"],
            "image_b64": r["image_b64"],
        }
        for _, r in cat_df.iterrows()
    }
    added_local = False
    for fname in local_files:
        if fname not in cat_map:
            with open(os.path.join(FIELDS_DIR, fname), "rb") as f:
                upsert_field_catalog_item(
                    file_key=fname,
                    display_name=os.path.splitext(fname)[0],
                    image_bytes=f.read(),
                )
            added_local = True
    if added_local:
        cat_df = load_fields_catalog_df()
        cat_map = {
            r["file_key"]: {
                "display_name": r["display_name"],
                "image_b64": r["image_b64"],
            }
            for _, r in cat_df.iterrows()
        }
    all_keys = list(dict.fromkeys(list(cat_map.keys()) + local_files))
    return all_keys, cat_map


def _find_default_basic_field(all_field_keys: list[str], cat_map: dict) -> str:
    if not all_field_keys:
        return ""
    for k in all_field_keys:
        disp = str(cat_map.get(k, {}).get("display_name") or "").strip().lower()
        stem = os.path.splitext(str(k))[0].strip().lower()
        if disp == "basic" or stem == "basic":
            return k
    for k in all_field_keys:
        disp = str(cat_map.get(k, {}).get("display_name") or "").strip().lower()
        stem = os.path.splitext(str(k))[0].strip().lower()
        if "basic" in disp or "basic" in stem:
            return k
    return all_field_keys[0]


def _compute_team_stats(team_players: list[dict]) -> tuple[int, int, int, int]:
    if not team_players:
        return (0, 0, 0, 0)
    att = round(sum(p["Attaque"] for p in team_players) / len(team_players))
    dfn = round(sum(p["Défense"] for p in team_players) / len(team_players))
    gk = sum(1 for p in team_players if int(p.get("Gardien", 0)) >= 1)
    col = round(sum(p["Collectif"] for p in team_players) / len(team_players))
    return (int(att), int(dfn), int(gk), int(col))


def _balance_teams(pool: list[dict], tries: int = 300) -> tuple[list[dict], list[dict]]:
    if not pool:
        return ([], [])
    if len(pool) == 1:
        return (list(pool), [])
    best_diff = float("inf")
    best_t1, best_t2 = [], []
    half = len(pool) // 2

    for _ in range(tries):
        shuffled = pool[:]
        random.shuffle(shuffled)
        t1 = shuffled[:half]
        t2 = shuffled[half:]
        s1 = _compute_team_stats(t1)
        s2 = _compute_team_stats(t2)
        diff = abs(s1[0] - s2[0]) + abs(s1[1] - s2[1]) + abs(s1[2] - s2[2]) * 2 + abs(s1[3] - s2[3])
        if diff < best_diff:
            best_diff = diff
            best_t1, best_t2 = t1, t2
            if best_diff == 0:
                break
    return best_t1, best_t2


def _build_raw_card_html(
    player_data: dict,
    series_label: str,
    card_images_map: dict[str, str],
    series_files_map: dict[str, list[str]],
    photo_cfg: dict,
    photo_index: dict[str, str],
    font_px: int = 12,
    extra_style: str = "",
    interactive_drag: bool = False,
    card_role: str | None = None,
    roll_seed: int = 0,
) -> str:
    nom_raw = str(player_data.get("Nom", "")).strip()
    is_joker = bool(player_data.get("IsJoker", False)) or nom_raw.lower().startswith("joker")
    role_eff = "joker" if is_joker else (card_role or "t1")

    role_cards = _get_three_distinct_cards_for_series(
        series_label=series_label,
        card_images_map=card_images_map,
        series_files_map=series_files_map,
        roll_seed=roll_seed,
    )
    card_bg_src = role_cards.get(role_eff) or role_cards.get("t1", "")

    photo_src = player_data.get("_PhotoDataUrl") or _get_photo_data_url(
        player_data.get("Photo", ""),
        nom_raw,
        photo_index,
    )

    p_size = max(10.0, min(130.0, float(photo_cfg.get("size_pct", DEFAULT_PHOTO_SIZE_PCT))))
    p_x = max(0.0, min(100.0, float(photo_cfg.get("x_pct", DEFAULT_PHOTO_X_PCT))))
    p_y = max(0.0, min(100.0, float(photo_cfg.get("y_pct", DEFAULT_PHOTO_Y_PCT))))

    cfg_name_px = float(photo_cfg.get("name_size_px", DEFAULT_NAME_SIZE_PX))
    scale_factor = (float(font_px) / 12.0) * 0.85 if font_px else 0.85
    name_px = max(9, int(round(cfg_name_px * scale_factor)))
    name_x = max(5.0, min(95.0, float(photo_cfg.get("name_x_pct", DEFAULT_NAME_X_PCT))))
    name_y = max(5.0, min(98.0, float(photo_cfg.get("name_y_pct", DEFAULT_NAME_Y_PCT))))

    bg_img_html = (
        f"<img src='{card_bg_src}' alt='{series_label}' "
        "style='position:absolute;inset:0;width:100%;height:100%;object-fit:contain;z-index:1;pointer-events:none;' />"
        if card_bg_src
        else ""
    )

    if interactive_drag:
        photo_drag_attrs = (
            f"data-drag-id='photo' data-label='Photo' data-x='{p_x}' data-y='{p_y}' "
            "data-min-x='10' data-max-x='90' data-min-y='10' data-max-y='80'"
        )
        photo_ptr_style = "pointer-events:auto;outline:1px dashed rgba(0,240,255,0.65);border-radius:6px;"
        name_drag_attrs = (
            f"data-drag-id='name' data-label='Nom' data-x='{name_x}' data-y='{name_y}' "
            "data-min-x='10' data-max-x='90' data-min-y='50' data-max-y='98'"
        )
        name_ptr_style = "pointer-events:auto;outline:1px dashed rgba(255,215,0,0.75);border-radius:4px;padding:2px 4px;"
    else:
        photo_drag_attrs = ""
        photo_ptr_style = "pointer-events:none;"
        name_drag_attrs = ""
        name_ptr_style = "pointer-events:none;"

    photo_html = (
        f"<img {photo_drag_attrs} src='{photo_src}' alt='{nom_raw}' "
        f"style='position:absolute;left:{p_x}%;top:{p_y}%;width:{p_size}%;height:auto;"
        f"max-height:62%;object-fit:contain;transform:translate(-50%,-50%);z-index:2;{photo_ptr_style}' />"
        if photo_src
        else ""
    )

    name_html = (
        f"<div {name_drag_attrs} class='ffl-raw-card-name' style='position:absolute;left:{name_x}%;top:{name_y}%;transform:translate(-50%,-50%);"
        f"width:92%;text-align:center;z-index:3;font-weight:800;font-size:{name_px}px;line-height:1.1;"
        f"color:#ffffff;text-shadow:0 2px 4px rgba(0,0,0,0.95);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;{name_ptr_style}'>"
        f"{nom_raw}</div>"
    )

    return (
        f"<div class='ffl-raw-card' style='position:relative;width:100%;aspect-ratio:3/4;"
        f"background:transparent;border:none;box-shadow:none;padding:0;color:#ffffff;{extra_style}'>"
        f"{bg_img_html}"
        f"{photo_html}"
        f"{name_html}"
        f"</div>"
    )


def _render_series_three_cards_preview(
    series_label: str,
    card_images_map: dict[str, str],
    series_files_map: dict[str, list[str]],
    photo_cfg: dict,
    font_px: int = 12,
    roll_seed: int = 0,
):
    role_cards = _get_three_distinct_cards_for_series(
        series_label=series_label,
        card_images_map=card_images_map,
        series_files_map=series_files_map,
        roll_seed=roll_seed,
    )
    roles = [
        ("t1", "ÉQUIPE 1"),
        ("t2", "ÉQUIPE 2"),
        ("joker", "JOKER"),
    ]
    _, c1, c2, c3, _ = st.columns([1.2, 1, 1, 1, 1.2])
    for col, (role_key, role_txt) in zip([c1, c2, c3], roles):
        bg_src = role_cards.get(role_key, "")
        cfg_name_px = float(photo_cfg.get("name_size_px", DEFAULT_NAME_SIZE_PX))
        scale_factor = (float(font_px) / 12.0) * 0.85 if font_px else 0.85
        name_px = max(9, int(round(cfg_name_px * scale_factor)))
        name_x = float(photo_cfg.get("name_x_pct", DEFAULT_NAME_X_PCT))
        name_y = float(photo_cfg.get("name_y_pct", DEFAULT_NAME_Y_PCT))

        bg_html = (
            f"<img src='{bg_src}' alt='{role_txt}' "
            "style='position:absolute;inset:0;width:100%;height:100%;object-fit:contain;z-index:1;pointer-events:none;' />"
            if bg_src
            else ""
        )
        lbl_html = (
            f"<div class='ffl-raw-card-name' style='position:absolute;left:{name_x}%;top:{name_y}%;transform:translate(-50%,-50%);"
            f"width:92%;text-align:center;z-index:3;font-weight:800;font-size:{name_px}px;line-height:1.1;"
            f"color:#ffffff;text-shadow:0 2px 4px rgba(0,0,0,0.95);pointer-events:none;'>"
            f"{role_txt}</div>"
        )
        card_html = (
            "<div class='ffl-raw-card' style='position:relative;width:100%;max-width:165px;margin:0 auto;aspect-ratio:3/4;"
            "background:transparent;border:none;box-shadow:none;padding:0;color:#ffffff;'>"
            f"{bg_html}{lbl_html}</div>"
        )
        with col:
            st.markdown(card_html, unsafe_allow_html=True)


def _render_empty_field_preview(
    field_key: str,
    cat_map: dict,
    height_px: int = 560,
):
    info = cat_map.get(field_key, {})
    title = info.get("display_name") or os.path.splitext(field_key)[0]
    img_src = resolve_field_image_src(field_key, info.get("image_b64", ""), FIELDS_DIR)
    if img_src:
        img_tag = (
            f"<img src='{img_src}' alt='{title}' "
            "style='position:absolute;inset:0;width:100%;height:100%;object-fit:fill;display:block;pointer-events:none;' />"
        )
    else:
        img_tag = (
            "<div style='position:absolute;inset:0;display:flex;align-items:center;justify-content:center;"
            f"color:rgba(255,255,255,0.55);font-size:14px;'>Aucun visuel pour « {title} »</div>"
        )
    full_html = (
        "<!DOCTYPE html><html><head><style>"
        "html, body { margin:0; padding:0; width:100%; height:100%; background:transparent; overflow:hidden; }"
        ".field-stage { position:relative; width:100%; max-width:1120px; height:100%; margin:0 auto; "
        "border-radius:14px; overflow:hidden; background:transparent; }"
        "</style></head><body>"
        f"<div class='field-stage'>{img_tag}</div>"
        "</body></html>"
    )
    components.html(full_html, height=height_px, scrolling=False)


def _render_card_selector_after_selection(
    prefix: str,
    series_choices: list[str],
) -> tuple[str, int]:
    w_gen_key = f"{prefix}_w_gen"
    w_seed_key = f"{prefix}_w_card_seed"
    if w_gen_key not in st.session_state or st.session_state[w_gen_key] not in series_choices:
        st.session_state[w_gen_key] = "card" if "card" in series_choices else (series_choices[0] if series_choices else "card")
    if w_seed_key not in st.session_state:
        st.session_state[w_seed_key] = 0

    st.markdown("#### 🃏 Choix de la série de cartes")

    fut_pool = [g for g in series_choices if g.startswith("fut-")]

    def _on_random_fut():
        if fut_pool:
            st.session_state[w_gen_key] = random.choice(fut_pool)
        st.session_state[w_seed_key] = int(st.session_state.get(w_seed_key, 0)) + 1

    def _on_reset_base_card():
        if "card" in series_choices:
            st.session_state[w_gen_key] = "card"
        st.session_state[w_seed_key] = 0

    def _on_change_series():
        st.session_state[w_seed_key] = int(st.session_state.get(w_seed_key, 0)) + 1

    c1, c2, c3 = st.columns([1.2, 1.3, 2.5])
    with c1:
        st.button("🃏 Base (card)", key=f"{prefix}_btn_base_card", on_click=_on_reset_base_card)
    with c2:
        st.button("🎲 Random FUT", disabled=not fut_pool, key=f"{prefix}_btn_random_fut", on_click=_on_random_fut)
    with c3:
        sel = st.selectbox("Série :", options=series_choices, key=w_gen_key, on_change=_on_change_series)

    return str(sel), int(st.session_state.get(w_seed_key, 0))


def _render_field_composition(
    field_key: str,
    cat_map: dict,
    team1: list[dict],
    team2: list[dict],
    card_size_pct: float,
    pos_dict: dict,
    fonts_catalog: dict[str, dict],
    selected_font_file: str,
    card_images_map: dict[str, str],
    series_files_map: dict[str, list[str]],
    photo_cfg: dict,
    photo_index: dict[str, str],
    card_title_px: int = 12,
    active_slot: str | None = None,
    show_grid_for_slot: bool = False,
    height_px: int = 640,
    series_label: str = "card",
    roll_seed: int = 0,
    interactive_drag: bool = False,
    widget_key: str = "field_drag_comp",
):
    info = cat_map.get(field_key, {})
    title = info.get("display_name") or os.path.splitext(field_key)[0]
    img_src = resolve_field_image_src(field_key, info.get("image_b64", ""), FIELDS_DIR)
    faces_css, active_family = _get_font_face_css(fonts_catalog, selected_font_file)

    t1_slots = [s[0] for s in DEFAULT_SLOTS if s[0].startswith("T1_")]
    t2_slots = [s[0] for s in DEFAULT_SLOTS if s[0].startswith("T2_")]

    assignments = {}
    for idx, slot_id in enumerate(t1_slots):
        assignments[slot_id] = team1[idx] if idx < len(team1) else {"Nom": f"E1-{idx + 1}", "Note": "", "Photo": ""}

    for idx, slot_id in enumerate(t2_slots):
        assignments[slot_id] = team2[idx] if idx < len(team2) else {"Nom": f"E2-{idx + 1}", "Note": "", "Photo": ""}

    overlay_parts = []
    for slot_id, slot_lbl, def_x, def_y, def_scale in DEFAULT_SLOTS:
        p_data = assignments[slot_id]
        slot_role = "t1" if slot_id.startswith("T1_") else "t2"
        p_cfg = pos_dict.get(slot_id, {})
        x = max(8.0, min(92.0, float(p_cfg.get("x", def_x))))
        y = max(10.0, min(90.0, float(p_cfg.get("y", def_y))))
        scale = max(0.5, min(1.6, float(p_cfg.get("scale", def_scale))))
        w_pct = max(4.0, min(18.0, float(card_size_pct) * scale))
        is_active = active_slot is not None and slot_id == active_slot
        z_idx = 25 if is_active else 10
        active_outline = "outline:1px dashed #00f0ff;" if is_active else ""

        card_inner = _build_raw_card_html(
            player_data=p_data,
            series_label=series_label,
            card_images_map=card_images_map,
            series_files_map=series_files_map,
            photo_cfg=photo_cfg,
            photo_index=photo_index,
            font_px=card_title_px,
            extra_style="width:100%;height:100%;overflow:hidden;",
            card_role=slot_role,
            roll_seed=roll_seed,
        )

        drag_attrs = (
            f"data-drag-id='{slot_id}' data-label='{slot_lbl}' data-x='{x}' data-y='{y}' "
            "data-min-x='8' data-max-x='92' data-min-y='10' data-max-y='90'"
            if interactive_drag
            else ""
        )
        ptr_css = "pointer-events:auto;" if interactive_drag else "pointer-events:none;"

        overlay_parts.append(
            f"<div {drag_attrs} class='slot-wrapper' style='position:absolute;transform:translate(-50%,-50%);"
            f"left:{x}%;top:{y}%;width:{w_pct}%;aspect-ratio:3/4;max-height:36%;overflow:hidden;z-index:{z_idx};{active_outline}{ptr_css}'>"
            f"{card_inner}"
            f"</div>"
        )

        if is_active and show_grid_for_slot:
            overlay_parts.append(
                f"<div style='position:absolute;left:0;right:0;top:{y}%;height:1px;background:rgba(0,240,255,0.65);z-index:15;pointer-events:none;'></div>"
                f"<div style='position:absolute;top:0;bottom:0;left:{x}%;width:1px;background:rgba(0,240,255,0.65);z-index:15;pointer-events:none;'></div>"
            )

    if img_src:
        img_tag = (
            f"<img src='{img_src}' alt='{title}' "
            "style='position:absolute;inset:0;width:100%;height:100%;object-fit:fill;display:block;pointer-events:none;z-index:1;' />"
        )
    else:
        img_tag = (
            "<div style='position:absolute;inset:0;display:flex;align-items:center;justify-content:center;"
            f"color:rgba(255,255,255,0.55);font-size:14px;z-index:1;'>Aucun visuel pour « {title} »</div>"
        )

    if interactive_drag:
        inner_html = (
            f"<style>{faces_css} * {{ font-family:'{active_family}', sans-serif; }}</style>"
            f"{img_tag}{''.join(overlay_parts)}"
        )
        return _drag_stage_widget(
            html=inner_html,
            height=height_px,
            max_width="1120px",
            badge_text="Glisse une carte à la souris ou au doigt",
            key=widget_key,
            default=None,
        )

    full_html = (
        "<!DOCTYPE html><html><head><style>"
        f"{faces_css}"
        "html, body { margin:0; padding:0; width:100%; height:100%; background:transparent; overflow:hidden; }"
        f"* {{ box-sizing:border-box; font-family:'{active_family}', sans-serif; }}"
        ".field-stage { position:relative; width:100%; max-width:1120px; height:100%; margin:0 auto; "
        "border-radius:14px; overflow:hidden; background:transparent; }"
        ".slot-wrapper { position:absolute; transform:translate(-50%,-50%); pointer-events:none; background:transparent; border:none; box-shadow:none; }"
        "</style></head><body>"
        f"<div class='field-stage'>{img_tag}{''.join(overlay_parts)}</div>"
        "</body></html>"
    )
    components.html(full_html, height=height_px, scrolling=False)
    return None


def _normalize_history_team_list(
    raw_json_str: str,
    names_csv: str,
    players_df: pd.DataFrame,
    photo_index: dict[str, str],
) -> list[dict]:
    p_lookup = {str(r["Nom du Joueur"]): r for _, r in players_df.iterrows()} if not players_df.empty else {}
    parsed = []
    if raw_json_str and str(raw_json_str).strip() not in ("", "nan", "None"):
        try:
            data = json.loads(raw_json_str)
            if isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    nom = str(item.get("Nom du Joueur") or item.get("Nom") or "").strip()
                    if not nom:
                        continue
                    att = text_to_score(item.get("Attaque", 5))
                    dfn = text_to_score(item.get("Défense", 5))
                    gk = _clamp_gk_score(item.get("Gardien", 0))
                    col = text_to_score(item.get("Collectif", 5))
                    note = item.get("Note", round((att + dfn + col) / 3))
                    ph = str(item.get("Photo") or (p_lookup[nom].get("Photo", "") if nom in p_lookup else ""))
                    parsed.append({
                        "Nom": nom,
                        "Attaque": att,
                        "Défense": dfn,
                        "Gardien": gk,
                        "Collectif": col,
                        "Note": note,
                        "Photo": ph,
                        "IsJoker": bool(item.get("IsJoker", False)) or nom.lower().startswith("joker"),
                        "HasPhoto": bool(_locate_photo_path(ph, nom, photo_index)),
                    })
        except Exception:
            parsed = []

    if parsed:
        return parsed

    fallback = []
    for raw_name in str(names_csv or "").split(","):
        nom = raw_name.strip()
        if not nom:
            continue
        if nom in p_lookup:
            r = p_lookup[nom]
            att = int(r["Attaque"])
            dfn = int(r["Défense"])
            gk = _clamp_gk_score(r["Gardien"])
            col = int(r["Collectif"])
            ph = str(r.get("Photo", "") or "")
        else:
            att, dfn, gk, col, ph = 5, 5, 0, 5, ""
        fallback.append({
            "Nom": nom,
            "Attaque": att,
            "Défense": dfn,
            "Gardien": gk,
            "Collectif": col,
            "Note": round((att + dfn + col) / 3),
            "Photo": ph,
            "IsJoker": nom.lower().startswith("joker"),
            "HasPhoto": bool(_locate_photo_path(ph, nom, photo_index)),
        })
    return fallback


# ==============================================================================
# RENDU PNG CALIBRÉ & POP-UPS (CONVOCATION / AJOUT JOUEUR / AJOUT JOKER)
# ==============================================================================
def _load_pil_font(font_filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        os.path.join(FONTS_DIR, font_filename) if font_filename else "",
        os.path.join(FONTS_DIR, DEFAULT_FONT_FILENAME),
    ]
    if os.path.isdir(FONTS_DIR):
        for f in sorted(os.listdir(FONTS_DIR)):
            if f.lower().endswith((".ttf", ".otf")):
                candidates.append(os.path.join(FONTS_DIR, f))
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=max(7, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()


def _create_fallback_card_pil(w: int, h: int, kind: str) -> Image.Image:
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card, "RGBA")

    if kind == "joker":
        top_c, bot_c, border_c = (250, 215, 55), (205, 145, 15), (255, 240, 145, 255)
    elif kind == "t2":
        top_c, bot_c, border_c = (245, 95, 20), (145, 18, 35), (255, 185, 70, 255)
    else:
        top_c, bot_c, border_c = (52, 36, 138), (22, 14, 72), (165, 140, 255, 255)

    shield = [
        (w * 0.50, h * 0.02),
        (w * 0.94, h * 0.11),
        (w * 0.94, h * 0.87),
        (w * 0.50, h * 0.98),
        (w * 0.06, h * 0.87),
        (w * 0.06, h * 0.11),
    ]
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad, "RGBA")
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top_c[0] + (bot_c[0] - top_c[0]) * t)
        g = int(top_c[1] + (bot_c[1] - top_c[1]) * t)
        b = int(top_c[2] + (bot_c[2] - top_c[2]) * t)
        gdraw.line([(0, y), (w, y)], fill=(r, g, b, 250))

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(shield, fill=255)
    card.paste(grad, (0, 0), mask)
    draw.polygon(shield, outline=border_c, width=max(2, w // 45))
    return card


def _load_field_pil_image(field_key: str, cat_map: dict, W: int, H: int) -> Image.Image | None:
    info = cat_map.get(field_key, {}) if cat_map else {}
    img_src = resolve_field_image_src(field_key, info.get("image_b64", ""), FIELDS_DIR) if field_key else ""
    try:
        if img_src and img_src.startswith("data:image"):
            _, b64_part = img_src.split(",", 1)
            raw_bytes = base64.b64decode(b64_part)
            return Image.open(BytesIO(raw_bytes)).convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
        if field_key and os.path.isfile(os.path.join(FIELDS_DIR, field_key)):
            return Image.open(os.path.join(FIELDS_DIR, field_key)).convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
        if field_key and os.path.isfile(field_key):
            return Image.open(field_key).convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
    except Exception:
        return None
    return None


def _generate_standard_pitch_match_png(
    team1: list[dict],
    team2: list[dict],
    photo_index: dict[str, str],
    photo_cfg: dict,
    selected_font_file: str,
    series_files_map: dict[str, list[str]],
    series_label: str = "card",
    roll_seed: int = 0,
    field_key: str = "",
    cat_map: dict | None = None,
    card_size_pct: float = DEFAULT_PITCH_CARD_SIZE_PCT,
    pos_dict: dict | None = None,
    card_title_px: int = 12,
) -> bytes:
    W, H = 1536, 1024
    bg_green = (36, 91, 56)
    line_white = (242, 246, 243)

    loaded_field = _load_field_pil_image(field_key, cat_map or {}, W, H)
    if loaded_field is not None:
        img = loaded_field
        draw = ImageDraw.Draw(img, "RGBA")
    else:
        img = Image.new("RGBA", (W, H), (*bg_green, 255))
        draw = ImageDraw.Draw(img, "RGBA")
        left, top, right, bottom = 96, 126, W - 96, H - 92
        mid_x = W // 2
        mid_y = (top + bottom) // 2
        lw = 5
        draw.rectangle([left, top, right, bottom], outline=line_white, width=lw)
        draw.line([(mid_x, top), (mid_x, bottom)], fill=line_white, width=lw)
        r_center = 122
        draw.ellipse([mid_x - r_center, mid_y - r_center, mid_x + r_center, mid_y + r_center], outline=line_white, width=lw)
        draw.ellipse([mid_x - 6, mid_y - 6, mid_x + 6, mid_y + 6], fill=line_white)
        box_w = 160
        box_top = mid_y - 202
        box_bot = mid_y + 202
        draw.rectangle([left, box_top, left + box_w, box_bot], outline=line_white, width=lw)
        draw.rectangle([right - box_w, box_top, right, box_bot], outline=line_white, width=lw)

    pos_map = pos_dict or {}
    base_size_pct = float(card_size_pct or DEFAULT_PITCH_CARD_SIZE_PCT)

    t1_slots = [s for s in DEFAULT_SLOTS if s[0].startswith("T1_")]
    t2_slots = [s for s in DEFAULT_SLOTS if s[0].startswith("T2_")]

    role_paths = _get_three_distinct_card_paths_for_series(
        series_label=series_label,
        series_files_map=series_files_map,
        roll_seed=roll_seed,
    )

    p_size_pct = float(photo_cfg.get("size_pct", DEFAULT_PHOTO_SIZE_PCT))
    p_x_pct = float(photo_cfg.get("x_pct", DEFAULT_PHOTO_X_PCT))
    p_y_pct = float(photo_cfg.get("y_pct", DEFAULT_PHOTO_Y_PCT))

    cfg_name_px = float(photo_cfg.get("name_size_px", DEFAULT_NAME_SIZE_PX))
    name_x_pct = float(photo_cfg.get("name_x_pct", DEFAULT_NAME_X_PCT))
    name_y_pct = float(photo_cfg.get("name_y_pct", DEFAULT_NAME_Y_PCT))
    ui_scale_factor = (float(card_title_px) / 12.0) * 0.85 if card_title_px else 0.85

    def _paste_player_card(player: dict, slot_cfg_tuple: tuple, team_kind: str):
        slot_id, _, def_x, def_y, def_scale = slot_cfg_tuple
        s_cfg = pos_map.get(slot_id, {})
        cx_norm = max(0.08, min(0.92, float(s_cfg.get("x", def_x)) / 100.0))
        cy_norm = max(0.10, min(0.90, float(s_cfg.get("y", def_y)) / 100.0))
        sc = max(0.5, min(1.6, float(s_cfg.get("scale", def_scale))))

        card_w = max(48, int(round(W * (base_size_pct / 100.0) * sc)))
        card_h = max(64, int(round(card_w * (4.0 / 3.0))))

        nom_raw = str(player.get("Nom", "")).strip()
        is_joker = bool(player.get("IsJoker", False)) or nom_raw.lower().startswith("joker")
        kind = "joker" if is_joker else team_kind

        tpl_path = role_paths.get(kind, "")
        if tpl_path and os.path.isfile(tpl_path):
            card_img = Image.open(tpl_path).convert("RGBA").resize((card_w, card_h), Image.Resampling.LANCZOS)
        else:
            card_img = _create_fallback_card_pil(card_w, card_h, kind)

        loc = _locate_photo_path(player.get("Photo", ""), nom_raw, photo_index)
        if loc and os.path.isfile(loc):
            try:
                p_img = Image.open(loc).convert("RGBA")
                target_pw = max(16, int(card_w * (p_size_pct / 100.0)))
                ratio = target_pw / max(1, p_img.width)
                target_ph = min(int(card_h * 0.62), max(16, int(p_img.height * ratio)))
                target_pw = max(16, int(p_img.width * (target_ph / max(1, p_img.height))))
                p_img = p_img.resize((target_pw, target_ph), Image.Resampling.LANCZOS)
                px = int(card_w * (p_x_pct / 100.0) - target_pw / 2)
                py = int(card_h * (p_y_pct / 100.0) - target_ph / 2)
                card_img.alpha_composite(p_img, (px, py))
            except Exception:
                pass

        cdraw = ImageDraw.Draw(card_img, "RGBA")
        display_name = nom_raw.upper()
        base_pil_sz = max(9, int(round(cfg_name_px * ui_scale_factor * (card_w / 118.0))))
        name_font = _load_pil_font(selected_font_file, size=base_pil_sz if len(display_name) <= 10 else max(8, base_pil_sz - 2))

        tx = card_w * (name_x_pct / 100.0)
        ty = card_h * (name_y_pct / 100.0)
        line_step = max(11, int(round(base_pil_sz * 1.15)))

        if is_joker and " " in display_name and len(display_name) > 10:
            parts = display_name.split(" ", 1)
            cdraw.text(
                (tx, ty - line_step / 2),
                parts[0],
                fill=(255, 255, 255, 255),
                font=name_font,
                anchor="mm",
                stroke_width=2,
                stroke_fill=(20, 20, 20, 255),
            )
            cdraw.text(
                (tx, ty + line_step / 2),
                parts[1],
                fill=(255, 255, 255, 255),
                font=name_font,
                anchor="mm",
                stroke_width=2,
                stroke_fill=(20, 20, 20, 255),
            )
        else:
            cdraw.text(
                (tx, ty),
                display_name,
                fill=(255, 255, 255, 255),
                font=name_font,
                anchor="mm",
                stroke_width=2,
                stroke_fill=(15, 15, 15, 235),
            )

        x0 = int(W * cx_norm - card_w / 2)
        y0 = int(H * cy_norm - card_h / 2)
        img.alpha_composite(card_img, (x0, y0))

    for idx, p in enumerate(team1[:len(t1_slots)]):
        _paste_player_card(p, t1_slots[idx], "t1")

    for idx, p in enumerate(team2[:len(t2_slots)]):
        _paste_player_card(p, t2_slots[idx], "t2")

    buf = BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@st.dialog("⚽ Convocation & Composition du Match", width="large")
def _show_convocation_popup(
    team1: list[dict],
    team2: list[dict],
    photo_index: dict[str, str],
    photo_cfg: dict,
    selected_font_file: str,
    series_files_map: dict[str, list[str]],
    series_label: str = "card",
    roll_seed: int = 0,
    field_key: str = "",
    cat_map: dict | None = None,
    card_size_pct: float = DEFAULT_PITCH_CARD_SIZE_PCT,
    pos_dict: dict | None = None,
    card_title_px: int = 12,
):
    safe_t1 = [p for p in (team1 or []) if isinstance(p, dict)]
    safe_t2 = [p for p in (team2 or []) if isinstance(p, dict)]
    safe_photo_index = photo_index if isinstance(photo_index, dict) else {}
    safe_photo_cfg = photo_cfg if isinstance(photo_cfg, dict) else {}
    safe_series_map = series_files_map if isinstance(series_files_map, dict) else {}
    safe_font = str(selected_font_file or "").strip()

    compo_sig = f"{[p.get('Nom', '') for p in safe_t1]}_{[p.get('Nom', '') for p in safe_t2]}_{series_label}_{roll_seed}"
    if st.session_state.get("convoc_video_sig") != compo_sig:
        st.session_state.pop("convoc_video_bytes", None)
        st.session_state["convoc_video_sig"] = compo_sig

    tab_img, tab_vid, tab_txt = st.tabs([
        "🖼️ Affiche PNG",
        "🎬 Vidéo MP4",
        "📋 Liste & WhatsApp",
    ])

    with tab_img:
        png_bytes = _generate_standard_pitch_match_png(
            team1=safe_t1,
            team2=safe_t2,
            photo_index=safe_photo_index,
            photo_cfg=safe_photo_cfg,
            selected_font_file=safe_font,
            series_files_map=safe_series_map,
            series_label=series_label,
            roll_seed=roll_seed,
            field_key=field_key,
            cat_map=cat_map,
            card_size_pct=card_size_pct,
            pos_dict=pos_dict,
            card_title_px=card_title_px,
        )
        st.image(png_bytes, use_container_width=True)
        st.download_button(
            label="📥 Télécharger l'affiche PNG",
            data=png_bytes,
            file_name=f"kompo_ffl_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.png",
            mime="image/png",
            type="primary",
            use_container_width=True,
            key="btn_dl_popup_png",
        )

    with tab_vid:
        st.caption(
            "La vidéo est générée dans un dossier temporaire puis immédiatement supprimée du serveur "
            "après chargement en mémoire pour ne pas encombrer le dépôt."
        )

        try:
            role_paths = _get_three_distinct_card_paths_for_series(
                series_label=series_label,
                series_files_map=safe_series_map,
                roll_seed=roll_seed,
            ) or {}
        except Exception:
            role_paths = {}

        def _build_video_team_payload(team_list: list[dict], default_role: str) -> list[dict]:
            payload = []
            for p in team_list:
                nom_p = str(p.get("Nom") or "").strip()
                is_jk = bool(p.get("IsJoker", False)) or nom_p.lower().startswith("joker")
                try:
                    loc_ph = _locate_photo_path(p.get("Photo", ""), nom_p, safe_photo_index)
                except Exception:
                    loc_ph = ""
                img_path = loc_ph if (loc_ph and os.path.isfile(loc_ph)) else ""
                bg_path = str(role_paths.get("joker" if is_jk else default_role) or "").strip()
                payload.append({
                    "nom": nom_p,
                    "image": img_path,
                    "card_bg_path": bg_path if (bg_path and os.path.isfile(bg_path)) else "",
                    "is_joker": is_jk,
                })
            return payload

        vc1, vc2 = st.columns([2, 1.3])
        with vc1:
            vid_dur = st.slider(
                "Durée de la vidéo (secondes) :",
                min_value=6,
                max_value=41,
                value=15,
                step=1,
                key="popup_vid_dur",
            )
        with vc2:
            st.write("")
            launch_vid = st.button(
                "🎬 Générer la vidéo",
                type="primary",
                use_container_width=True,
                key="btn_gen_convoc_video",
            )

        if launch_vid:
            with st.spinner("Génération de la vidéo en cours (rendu + audio)..."):
                v_team1 = _build_video_team_payload(safe_t1, "t1")
                v_team2 = _build_video_team_payload(safe_t2, "t2")
                font_p = os.path.join(FONTS_DIR, safe_font) if (safe_font and "FONTS_DIR" in globals()) else ""
                audio_p = "Signatune.mp3" if os.path.isfile("Signatune.mp3") else ""

                mp4_bytes, err_msg = generer_video_convocation_bytes(
                    team1_cards=v_team1,
                    team2_cards=v_team2,
                    photo_cfg=safe_photo_cfg,
                    audio_path=audio_p,
                    font_path=font_p,
                    duree_sec=float(vid_dur or 15),
                )

            if mp4_bytes:
                st.session_state["convoc_video_bytes"] = mp4_bytes
            else:
                st.error(err_msg or "Impossible de générer la vidéo.")

        if st.session_state.get("convoc_video_bytes"):
            st.video(st.session_state["convoc_video_bytes"])
            st.download_button(
                label="📥 Télécharger la vidéo MP4",
                data=st.session_state["convoc_video_bytes"],
                file_name=f"convocation_ffl_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.mp4",
                mime="video/mp4",
                type="primary",
                use_container_width=True,
                key="btn_dl_convoc_mp4",
            )

    with tab_txt:
        t1_list = [str(p.get("Nom") or "").strip() for p in safe_t1 if str(p.get("Nom") or "").strip()]
        t2_list = [str(p.get("Nom") or "").strip() for p in safe_t2 if str(p.get("Nom") or "").strip()]

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**🔵 ÉQUIPE 1**")
            st.markdown("\n".join([f"- {n}" for n in t1_list]) or "_Aucun joueur_")
        with c2:
            st.markdown("**🔴 ÉQUIPE 2**")
            st.markdown("\n".join([f"- {n}" for n in t2_list]) or "_Aucun joueur_")

        whatsapp_txt = (
            "⚽ *COMPO SOCCER FFL*\n\n"
            "🔵 *ÉQUIPE 1 :*\n"
            + "\n".join([f"- {n}" for n in t1_list])
            + "\n\n🔴 *ÉQUIPE 2 :*\n"
            + "\n".join([f"- {n}" for n in t2_list])
        )
        st.text_area(
            "Texte prêt à copier pour WhatsApp :",
            value=whatsapp_txt,
            height=185,
            key="popup_wa_copy_txt",
        )

@st.dialog("➕ Ajouter un nouveau joueur", width="medium")
def _show_add_player_popup():
    with st.form("form_add_new_player", clear_on_submit=True):
        p_nom = st.text_input("Nom du joueur *", placeholder="Ex: Kévin M")
        p_surnoms = st.text_input("Surnoms / alias WhatsApp", placeholder="Ex: Kev, Kévinou")

        c1, c2 = st.columns(2)
        with c1:
            p_att = st.slider("Attaque", 1, 10, 6)
            p_gk = st.radio("Gardien (0 = Non, 1 = Oui)", options=[0, 1], index=0, horizontal=True)
        with c2:
            p_def = st.slider("Défense", 1, 10, 6)
            p_col = st.slider("Collectif", 1, 10, 6)

        p_photo_file = st.file_uploader(
            "Photo détourée (optionnel, enregistrée dans photo_joueur/)",
            type=["png", "jpg", "jpeg", "webp"],
        )
        auto_check_match = st.checkbox("Cocher ce joueur pour le match en cours", value=True)

        submitted = st.form_submit_button("✅ Enregistrer le joueur", type="primary", use_container_width=True)
        if submitted:
            nom_clean = p_nom.strip()
            if not nom_clean:
                st.error("Le nom du joueur est obligatoire.")
                return

            cur_df = _cached_players_df().copy()
            if not cur_df.empty and nom_clean.lower() in cur_df["Nom du Joueur"].astype(str).str.strip().str.lower().tolist():
                st.error(f"Le joueur « {nom_clean} » existe déjà dans la base.")
                return

            photo_saved_name = ""
            if p_photo_file is not None:
                os.makedirs("photo_joueur", exist_ok=True)
                ext = os.path.splitext(p_photo_file.name)[1].lower() or ".png"
                photo_saved_name = f"{_slug_name(nom_clean)}{ext}"
                with open(os.path.join("photo_joueur", photo_saved_name), "wb") as f:
                    f.write(p_photo_file.getvalue())

            note_glob = int(round((p_att + p_def + p_col) / 3))
            new_row = pd.DataFrame([{
                "Nom du Joueur": nom_clean,
                "Surnoms": p_surnoms.strip(),
                "Note Globale": note_glob,
                "Attaque": int(p_att),
                "Défense": int(p_def),
                "Gardien": _clamp_gk_score(p_gk),
                "Collectif": int(p_col),
                "Photo": photo_saved_name,
            }])

            updated_df = pd.concat([cur_df, new_row], ignore_index=True)
            save_players_df(updated_df)
            _invalidate_data_caches()

            if auto_check_match:
                st.session_state[f"pchk_{nom_clean}"] = True

            st.rerun()


@st.dialog("🃏 Ajouter un nouveau joker", width="medium")
def _show_add_joker_popup(players_list: list[str]):
    with st.form("form_add_new_joker", clear_on_submit=True):
        j_nom_raw = st.text_input("Nom du joker *", placeholder="Ex: Joker Lucas (ou juste Lucas)")
        j_rattache = st.selectbox(
            "Joueur rattaché (optionnel)",
            options=["Aucun"] + players_list,
            index=0,
        )

        c1, c2 = st.columns(2)
        with c1:
            j_att = st.slider("Attaque", 1, 10, 6)
            j_gk = st.radio("Gardien (0 = Non, 1 = Oui)", options=[0, 1], index=0, horizontal=True)
        with c2:
            j_def = st.slider("Défense", 1, 10, 6)
            j_col = st.slider("Collectif", 1, 10, 6)

        j_photo_file = st.file_uploader(
            "Photo détourée (optionnel, enregistrée dans photo_joueur/)",
            type=["png", "jpg", "jpeg", "webp"],
        )
        auto_check_match = st.checkbox("Cocher ce joker pour le match en cours", value=True)

        submitted = st.form_submit_button("✅ Enregistrer le joker", type="primary", use_container_width=True)
        if submitted:
            nom_clean = j_nom_raw.strip()
            if not nom_clean:
                st.error("Le nom du joker est obligatoire.")
                return
            if not nom_clean.lower().startswith("joker"):
                nom_clean = f"Joker {nom_clean}"

            cur_df = _repair_and_load_jokers().copy()
            if not cur_df.empty and "Nom Joker" in cur_df.columns:
                if nom_clean.lower() in cur_df["Nom Joker"].astype(str).str.strip().str.lower().tolist():
                    st.error(f"Le joker « {nom_clean} » existe déjà.")
                    return

            photo_saved_name = ""
            if j_photo_file is not None:
                os.makedirs("photo_joueur", exist_ok=True)
                ext = os.path.splitext(j_photo_file.name)[1].lower() or ".png"
                photo_saved_name = f"{_slug_name(nom_clean)}{ext}"
                with open(os.path.join("photo_joueur", photo_saved_name), "wb") as f:
                    f.write(j_photo_file.getvalue())

            note_glob = int(round((j_att + j_def + j_col) / 3))
            new_row = pd.DataFrame([{
                "Nom Joker": nom_clean,
                "Joueur Rattaché": j_rattache,
                "Note Globale": note_glob,
                "Attaque": int(j_att),
                "Défense": int(j_def),
                "Gardien": _clamp_gk_score(j_gk),
                "Collectif": int(j_col),
                "Photo": photo_saved_name,
            }])

            updated_df = pd.concat([cur_df, new_row], ignore_index=True)
            _ensure_jokers_table_schema(_find_sqlite_db_path())
            save_jokers_df(updated_df)
            _invalidate_data_caches()

            if auto_check_match:
                st.session_state[f"jchk_{nom_clean}"] = True

            st.rerun()


top_bar_l, top_bar_r = st.columns([5, 1.2])
with top_bar_l:
    st.title("⚽ Soccer FFL Kompo")
with top_bar_r:
    if st.button("🏠 Accueil", key="btn_back_home"):
        st.session_state["home_entered"] = False
        st.rerun()

fonts_sig = _dir_signature([FONTS_DIR])
cards_sig = _dir_signature(CARD_DIRS)
photos_sig = _dir_signature(PHOTOS_DIRS)
fields_sig = _dir_signature([FIELDS_DIR])

fonts_catalog = _load_local_fonts_catalog(FONTS_DIR, fonts_sig)
font_file_keys = list(fonts_catalog.keys())
card_images_map = _scan_card_images(cards_sig)
series_files_map = _scan_card_files_by_series(cards_sig)
photos_file_index = _build_photos_file_index(photos_sig)

preferred_default_font = (
    DEFAULT_FONT_FILENAME
    if DEFAULT_FONT_FILENAME in fonts_catalog
    else (font_file_keys[0] if font_file_keys else "")
)

if "ui_font_file" not in st.session_state or (
    font_file_keys and st.session_state["ui_font_file"] not in fonts_catalog
):
    st.session_state["ui_font_file"] = preferred_default_font

if "ui_card_font_px" not in st.session_state:
    st.session_state["ui_card_font_px"] = 12

all_field_keys, catalog_map = _sync_local_fields_and_load_catalog(fields_sig)
default_basic_field = _find_default_basic_field(all_field_keys, catalog_map)

if default_basic_field and st.session_state.get("match_field_choice") not in all_field_keys:
    st.session_state["match_field_choice"] = default_basic_field
if default_basic_field and st.session_state.get("calib_selected_field_key") not in all_field_keys:
    st.session_state["calib_selected_field_key"] = default_basic_field
if default_basic_field and st.session_state.get("hist_regen_field") not in all_field_keys:
    st.session_state["hist_regen_field"] = default_basic_field

players_df = _cached_players_df()
jokers_df = _repair_and_load_jokers()
states_df = _cached_states_df()
fp_df = _cached_field_positions_df()
gen_cfg_df = _cached_generations_cfg_df()
cards_cfg_df = _cached_cards_cfg_df()

series_choices = list(DEFAULT_SERIES)
for s_detected in sorted(series_files_map.keys()):
    if s_detected and s_detected.lower() not in [s.lower() for s in series_choices]:
        series_choices.append(s_detected)
for df_src in (cards_cfg_df, gen_cfg_df):
    if df_src is not None and not df_src.empty:
        for col_name in ("Génération", "Carte"):
            if col_name in df_src.columns:
                for g_val in df_src[col_name].tolist():
                    gs = str(g_val).strip()
                    if gs and gs.lower() not in [s.lower() for s in series_choices]:
                        series_choices.append(gs)

_apply_local_font_theme(
    fonts_catalog=fonts_catalog,
    selected_font_file=st.session_state["ui_font_file"],
    card_title_px=int(st.session_state["ui_card_font_px"]),
)

tab_match, tab_players, tab_jokers, tab_states, tab_calib, tab_history = st.tabs([
    "🏟️ Composition & Match",
    "👥 Joueurs",
    "🃏 Jokers",
    "🩺 États & Blessures",
    "📐 Calibrage, Cartes & Police",
    "📜 Historique",
])

player_names = players_df["Nom du Joueur"].tolist() if not players_df.empty else []
joker_names = (
    [
        str(n).strip()
        for n in jokers_df["Nom Joker"].tolist()
        if str(n).strip() and str(n).strip().lower() not in ("nan", "none")
    ]
    if not jokers_df.empty and "Nom Joker" in jokers_df.columns
    else []
)

photo_lookup = {}
if not players_df.empty:
    for _, r in players_df.iterrows():
        pname_str = str(r["Nom du Joueur"])
        photo_lookup[pname_str] = bool(_locate_photo_path(r.get("Photo", ""), pname_str, photos_file_index))
if not jokers_df.empty and "Nom Joker" in jokers_df.columns:
    for _, r in jokers_df.iterrows():
        jname_str = str(r.get("Nom Joker", "")).strip()
        if jname_str:
            photo_lookup[jname_str] = bool(_locate_photo_path(r.get("Photo", ""), jname_str, photos_file_index))


def _render_local_font_selectbox(widget_key: str, label: str = "🔤 Police (/fonts) :"):
    if not font_file_keys:
        st.caption(f"Aucune police trouvée dans `{FONTS_DIR}/` (.ttf, .otf, .woff, .woff2).")
        return st.session_state["ui_font_file"]

    cur_f = st.session_state.get("ui_font_file", preferred_default_font)
    if cur_f not in font_file_keys:
        cur_f = preferred_default_font
        st.session_state["ui_font_file"] = cur_f

    cur_label = fonts_catalog[cur_f]["label"]
    with st.expander(f"{label} **{cur_label}** (`{cur_f}`) — Cliquer pour choisir visuellement", expanded=False):
        faces_css, _ = _get_font_face_css(fonts_catalog, cur_f)
        items_payload = [
            {
                "file_name": fk,
                "label": fonts_catalog[fk]["label"],
                "family": fonts_catalog[fk]["family"],
            }
            for fk in font_file_keys
        ]
        picked = _font_picker_widget(
            faces_css=faces_css,
            items=items_payload,
            selected=cur_f,
            key=f"{widget_key}_visual_picker",
            default=None,
        )
        if isinstance(picked, dict) and picked.get("file_name") in fonts_catalog:
            seq_key = f"{widget_key}_picker_seq"
            if st.session_state.get(seq_key) != picked.get("seq"):
                st.session_state[seq_key] = picked.get("seq")
                st.session_state["ui_font_file"] = picked["file_name"]
                st.rerun()

    return st.session_state["ui_font_file"]


def _build_pool_from_names(
    names_list: list[str],
    players_df: pd.DataFrame,
    jokers_df: pd.DataFrame,
    states_df: pd.DataFrame,
    photo_index: dict[str, str],
) -> list[dict]:
    state_map = {}
    if not states_df.empty:
        for _, r in states_df.iterrows():
            state_map[r["État / Blessure"]] = {
                "Attaque": int(r["Modif Attaque"]),
                "Défense": int(r["Modif Défense"]),
                "Gardien": int(r["Modif Gardien"]),
                "Collectif": int(r["Modif Collectif"]),
            }

    p_lookup = {str(r["Nom du Joueur"]).strip(): r for _, r in players_df.iterrows()} if not players_df.empty else {}
    j_lookup = (
        {str(r["Nom Joker"]).strip(): r for _, r in jokers_df.iterrows() if str(r.get("Nom Joker", "")).strip()}
        if not jokers_df.empty and "Nom Joker" in jokers_df.columns
        else {}
    )

    built_pool = []
    for pname in names_list:
        is_joker = False
        row = p_lookup.get(pname)
        if row is None:
            row = j_lookup.get(pname)
            is_joker = row is not None

        if row is None:
            if pname.lower().startswith("joker"):
                ph_data_url = _get_photo_data_url("", pname, photo_index)
                built_pool.append({
                    "Nom": pname,
                    "Attaque": 5,
                    "Défense": 5,
                    "Gardien": 0,
                    "Collectif": 5,
                    "Note": 5,
                    "Photo": "",
                    "IsJoker": True,
                    "HasPhoto": bool(ph_data_url),
                    "_PhotoDataUrl": ph_data_url,
                })
            continue

        st_choice = st.session_state.get(f"pstate_{pname}", "En forme (0)")
        mod = state_map.get(st_choice, {"Attaque": 0, "Défense": 0, "Gardien": 0, "Collectif": 0})
        att = max(1, min(10, int(row["Attaque"]) + mod["Attaque"]))
        dfn = max(1, min(10, int(row["Défense"]) + mod["Défense"]))
        gk = _clamp_gk_score(int(row["Gardien"]) + mod["Gardien"])
        col = max(1, min(10, int(row["Collectif"]) + mod["Collectif"]))
        note = round((att + dfn + col) / 3)
        ph = str(row.get("Photo", "") or "")
        ph_data_url = _get_photo_data_url(ph, pname, photo_index)
        built_pool.append({
            "Nom": pname,
            "Attaque": att,
            "Défense": dfn,
            "Gardien": gk,
            "Collectif": col,
            "Note": note,
            "Photo": ph,
            "IsJoker": is_joker or pname.lower().startswith("joker"),
            "HasPhoto": bool(ph_data_url),
            "_PhotoDataUrl": ph_data_url,
        })
    return built_pool


def _get_field_calib_data(field_key: str, fp_df: pd.DataFrame) -> tuple[float, dict]:
    if not field_key or fp_df is None or fp_df.empty:
        return DEFAULT_PITCH_CARD_SIZE_PCT, {}
    fp_sub = fp_df[fp_df["field_name"] == field_key]
    if fp_sub.empty:
        return DEFAULT_PITCH_CARD_SIZE_PCT, {}
    sz = float(fp_sub["card_size_pct"].iloc[0]) if "card_size_pct" in fp_sub.columns else DEFAULT_PITCH_CARD_SIZE_PCT
    pos_map = {}
    try:
        pos_map = json.loads(fp_sub["pos_json"].iloc[0] or "{}")
    except Exception:
        pos_map = {}
    return sz, pos_map


# ==============================================================================
# ONGLET 1 : COMPOSITION & MATCH
# ==============================================================================
with tab_match:
    with st.expander("💬 Analyse de convocation WhatsApp", expanded=False):
        wa_text = st.text_area(
            "Colle ici la convocation ou les réponses WhatsApp :",
            height=130,
            placeholder="Ex:\nPrésents:\n- Beny\n- Nico P\n- Saumon\n- Joker Léo",
            key="wa_convoc_input",
        )
        wa_c1, wa_c2, wa_c3 = st.columns([1, 1, 2])
        with wa_c1:
            if st.button("🔍 Analyser & Cocher", type="primary", key="btn_parse_wa"):
                det_p, det_j, unmatched = _parse_whatsapp_attendance(wa_text, players_df, jokers_df)
                st.session_state["wa_last_players"] = det_p
                st.session_state["wa_last_jokers"] = det_j
                st.session_state["wa_last_unmatched"] = unmatched
                for pname in player_names:
                    st.session_state[f"pchk_{pname}"] = pname in det_p
                for jname in joker_names:
                    st.session_state[f"jchk_{jname}"] = jname in det_j
                st.session_state["match_validated_pool"] = _build_pool_from_names(
                    det_p + det_j, players_df, jokers_df, states_df, photos_file_index
                )
                st.rerun()
        with wa_c2:
            if st.button("➕ Ajouter aux présents", key="btn_add_wa"):
                det_p, det_j, unmatched = _parse_whatsapp_attendance(wa_text, players_df, jokers_df)
                st.session_state["wa_last_players"] = det_p
                st.session_state["wa_last_jokers"] = det_j
                st.session_state["wa_last_unmatched"] = unmatched
                for pname in det_p:
                    if pname in player_names:
                        st.session_state[f"pchk_{pname}"] = True
                for jname in det_j:
                    if jname in joker_names:
                        st.session_state[f"jchk_{jname}"] = True
                cur_checked = (
                    [p for p in player_names if bool(st.session_state.get(f"pchk_{p}", False))]
                    + [j for j in joker_names if bool(st.session_state.get(f"jchk_{j}", False))]
                )
                st.session_state["match_validated_pool"] = _build_pool_from_names(
                    cur_checked, players_df, jokers_df, states_df, photos_file_index
                )
                st.rerun()
        with wa_c3:
            if "wa_last_players" in st.session_state:
                st.write(f"**Joueurs détectés ({len(st.session_state['wa_last_players'])}) :** {', '.join(st.session_state['wa_last_players']) or 'Aucun'}")
                if st.session_state.get("wa_last_jokers"):
                    st.write(f"**Jokers détectés :** {', '.join(st.session_state['wa_last_jokers'])}")
                if st.session_state.get("wa_last_unmatched"):
                    st.caption(f"Lignes non reconnues : {' | '.join(st.session_state['wa_last_unmatched'])}")

    with st.expander("📋 Liste des joueurs & jokers à cliquer (icône 📷 si photo présente)", expanded=True):
        add_btn_c1, add_btn_c2, _ = st.columns([1.3, 1.3, 2.4])
        with add_btn_c1:
            if st.button("➕ Nouveau joueur", use_container_width=True, key="btn_open_add_player_match"):
                _show_add_player_popup()
        with add_btn_c2:
            if st.button("🃏 Nouveau joker", use_container_width=True, key="btn_open_add_joker_match"):
                _show_add_joker_popup(player_names)

        search_q = st.text_input(
            "Filtrer un joueur / surnom / joker :",
            value="",
            placeholder="Tape un nom...",
            key="quick_player_filter",
        ).strip().lower()

        filtered_players = []
        if not players_df.empty:
            for _, r in players_df.iterrows():
                pname = str(r["Nom du Joueur"])
                surn = str(r.get("Surnoms", "") or "")
                if not search_q or search_q in pname.lower() or search_q in surn.lower():
                    filtered_players.append(pname)

        if not filtered_players:
            st.info("Aucun joueur trouvé.")
        else:
            grid_cols = st.columns(5)
            for idx, pname in enumerate(filtered_players):
                chk_key = f"pchk_{pname}"
                if chk_key not in st.session_state:
                    st.session_state[chk_key] = False
                has_ph = photo_lookup.get(pname, False)
                lbl = f"{pname} 📷" if has_ph else pname
                with grid_cols[idx % 5]:
                    st.checkbox(lbl, key=chk_key)

        if joker_names:
            filtered_jokers = [
                j for j in joker_names
                if not search_q or search_q in j.lower()
            ]
            if filtered_jokers:
                st.markdown("**🃏 Jokers disponibles :**")
                j_cols = st.columns(5)
                for idx, jname in enumerate(filtered_jokers):
                    jchk_key = f"jchk_{jname}"
                    if jchk_key not in st.session_state:
                        st.session_state[jchk_key] = False
                    has_ph = photo_lookup.get(jname, False)
                    lbl = f"🃏 {jname} 📷" if has_ph else f"🃏 {jname}"
                    with j_cols[idx % 5]:
                        st.checkbox(lbl, key=jchk_key)

        checked_now = (
            [pname for pname in player_names if bool(st.session_state.get(f"pchk_{pname}", False))]
            + [jname for jname in joker_names if bool(st.session_state.get(f"jchk_{jname}", False))]
        )

        state_options = ["En forme (0)"] + (states_df["État / Blessure"].tolist() if not states_df.empty else [])
        if checked_now:
            with st.expander("🩺 Ajuster l'état / forme des joueurs cochés", expanded=False):
                cols_st = st.columns(min(3, len(checked_now)))
                for idx, pname in enumerate(checked_now):
                    with cols_st[idx % len(cols_st)]:
                        st.selectbox(
                            pname,
                            options=state_options,
                            index=0,
                            key=f"pstate_{pname}",
                        )

        val_c1, val_c2 = st.columns([1.6, 2.4])
        with val_c1:
            if st.button(
                f"✅ Valider la sélection ({len(checked_now)})",
                type="primary",
                key="btn_validate_players_selection",
            ):
                st.session_state["match_validated_pool"] = _build_pool_from_names(
                    checked_now, players_df, jokers_df, states_df, photos_file_index
                )
        with val_c2:
            validated_pool = st.session_state.get("match_validated_pool", [])
            validated_names = [p["Nom"] for p in validated_pool]
            if set(checked_now) != set(validated_names):
                st.caption("⚠️ Sélection modifiée : clique sur **Valider la sélection**.")
            elif validated_names:
                st.caption(f"✔️ {len(validated_names)} convoqué(s) validé(s) : {', '.join(validated_names)}")

    pool = st.session_state.get("match_validated_pool", [])

    if len(pool) % 2 == 1:
        present_names = {p["Nom"] for p in pool}
        available_jokers = []
        if not jokers_df.empty and "Nom Joker" in jokers_df.columns:
            for _, jr in jokers_df.iterrows():
                jn = str(jr.get("Nom Joker", "")).strip()
                if not jn or jn.lower() in ("nan", "none") or jn in present_names:
                    continue
                linked = str(jr.get("Joueur Rattaché", "") or "").strip()
                priority = 0 if (linked and linked.lower() != "aucun" and linked not in present_names) else 1
                lbl = f"{jn} (rattaché à {linked})" if linked and linked.lower() != "aucun" else jn
                available_jokers.append((priority, jn, lbl))

        available_jokers.sort(key=lambda x: (x[0], x[2]))

        st.warning(f"⚠️ Effectif impair détecté (**{len(pool)} joueurs**) : il manque **1 joueur** pour faire {(len(pool) + 1) // 2} vs {(len(pool) + 1) // 2}.")
        jk_box1, jk_box2 = st.columns([2.2, 1.3])
        if available_jokers:
            with jk_box1:
                chosen_joker_to_add = st.selectbox(
                    "🃏 Proposer / Ajouter un Joker :",
                    options=[x[1] for x in available_jokers],
                    format_func=lambda jn: next(x[2] for x in available_jokers if x[1] == jn),
                    key="auto_suggest_joker_select",
                )
            with jk_box2:
                st.write("")
                if st.button("➕ Ajouter ce Joker", type="primary", use_container_width=True, key="btn_add_suggested_joker"):
                    st.session_state[f"jchk_{chosen_joker_to_add}"] = True
                    updated_names = [p["Nom"] for p in pool] + [chosen_joker_to_add]
                    st.session_state["match_validated_pool"] = _build_pool_from_names(
                        updated_names, players_df, jokers_df, states_df, photos_file_index
                    )
                    st.rerun()
        else:
            with jk_box1:
                custom_joker_name = st.text_input(
                    "🃏 Nom d'un Joker ponctuel (aucun joker en BDD) :",
                    value="Joker Invité",
                    key="custom_punctual_joker_name",
                )
            with jk_box2:
                st.write("")
                if st.button("➕ Ajouter ce Joker ponctuel", type="primary", use_container_width=True, key="btn_add_punctual_joker"):
                    jn_clean = custom_joker_name.strip() or "Joker Invité"
                    if not jn_clean.lower().startswith("joker"):
                        jn_clean = f"Joker {jn_clean}"
                    updated_names = [p["Nom"] for p in pool] + [jn_clean]
                    st.session_state["match_validated_pool"] = _build_pool_from_names(
                        updated_names, players_df, jokers_df, states_df, photos_file_index
                    )
                    st.rerun()

    st.divider()
    cur_series_match, cur_seed_match = _render_card_selector_after_selection(
        prefix="match",
        series_choices=series_choices,
    )
    match_photo_cfg = _get_card_photo_placement(cur_series_match, cards_cfg_df)

    st.markdown("#### 👀 Aperçu des 3 cartes retenues (Équipe 1, Équipe 2 & Joker)")
    _render_series_three_cards_preview(
        series_label=cur_series_match,
        card_images_map=card_images_map,
        series_files_map=series_files_map,
        photo_cfg=match_photo_cfg,
        font_px=int(st.session_state["ui_card_font_px"]),
        roll_seed=cur_seed_match,
    )

    opt_c1, opt_c2 = st.columns([1.8, 1.2])
    with opt_c1:
        _render_local_font_selectbox(widget_key="match_w_font", label="🔤 Police (/fonts) :")

    with opt_c2:
        chosen_match_field = st.selectbox(
            "🏟️ Terrain d'affichage :",
            options=all_field_keys if all_field_keys else [""],
            format_func=lambda k: catalog_map.get(k, {}).get("display_name") or os.path.splitext(k)[0] if k else "Aucun terrain",
            key="match_field_choice",
        )

    m_size, m_pos = _get_field_calib_data(chosen_match_field, fp_df)

    gen_c1, gen_c2 = st.columns([2, 1.3])
    with gen_c1:
        if st.button("⚖️ Générer / Équilibrer les équipes", type="primary", use_container_width=True, key="btn_balance_teams"):
            if not pool:
                st.warning("Valide d'abord la sélection des joueurs avant de générer le match.")
            else:
                t1, t2 = _balance_teams(pool)
                st.session_state["team1_comp"] = t1
                st.session_state["team2_comp"] = t2
                st.session_state["match_generated_ready"] = True
                st.session_state["open_convoc_popup"] = True
    with gen_c2:
        if st.session_state.get("team1_comp") or st.session_state.get("team2_comp"):
            if st.button("🖼️ Ouvrir la pop-up Kompo", use_container_width=True, key="btn_reopen_convoc_popup"):
                st.session_state["open_convoc_popup"] = True

    t1 = st.session_state.get("team1_comp", [])
    t2 = st.session_state.get("team2_comp", [])

    if st.session_state.pop("open_convoc_popup", False) and (t1 or t2):
        _show_convocation_popup(
            team1=t1,
            team2=t2,
            photo_index=photos_file_index,
            photo_cfg=match_photo_cfg,
            selected_font_file=st.session_state["ui_font_file"],
            series_files_map=series_files_map,
            series_label=cur_series_match,
            roll_seed=cur_seed_match,
            field_key=chosen_match_field,
            cat_map=catalog_map,
            card_size_pct=m_size,
            pos_dict=m_pos,
            card_title_px=int(st.session_state["ui_card_font_px"]),
        )

    s1 = _compute_team_stats(t1)
    s2 = _compute_team_stats(t2)

    m1, m2 = st.columns(2)
    with m1:
        st.markdown(f"### 🔵 Équipe 1 — ATT {s1[0]} | DEF {s1[1]} | GK {s1[2]} | COL {s1[3]}")
        st.write(", ".join([f"{p['Nom']}{' 📷' if p.get('HasPhoto') else ''}" for p in t1]) or "Aucun joueur")
    with m2:
        st.markdown(f"### 🔴 Équipe 2 — ATT {s2[0]} | DEF {s2[1]} | GK {s2[2]} | COL {s2[3]}")
        st.write(", ".join([f"{p['Nom']}{' 📷' if p.get('HasPhoto') else ''}" for p in t2]) or "Aucun joueur")

    if chosen_match_field:
        if t1 or t2:
            _render_field_composition(
                field_key=chosen_match_field,
                cat_map=catalog_map,
                team1=t1,
                team2=t2,
                card_size_pct=m_size,
                pos_dict=m_pos,
                fonts_catalog=fonts_catalog,
                selected_font_file=st.session_state["ui_font_file"],
                card_images_map=card_images_map,
                series_files_map=series_files_map,
                photo_cfg=match_photo_cfg,
                photo_index=photos_file_index,
                card_title_px=int(st.session_state["ui_card_font_px"]),
                height_px=640,
                series_label=cur_series_match,
                roll_seed=cur_seed_match,
            )
        else:
            _render_empty_field_preview(
                field_key=chosen_match_field,
                cat_map=catalog_map,
                height_px=560,
            )

    if (t1 or t2) and st.button("💾 Enregistrer ce match dans l'historique", key="btn_save_history"):
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        match_id = f"M_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
        t1_clean = [{k: v for k, v in p.items() if not k.startswith("_")} for p in t1]
        t2_clean = [{k: v for k, v in p.items() if not k.startswith("_")} for p in t2]
        insert_history_match(
            match_id=match_id,
            now_str=now_str,
            t1_names=", ".join([p["Nom"] for p in t1_clean]),
            t1_stats=s1,
            t2_names=", ".join([p["Nom"] for p in t2_clean]),
            t2_stats=s2,
            team1_json=json.dumps(t1_clean, ensure_ascii=False),
            team2_json=json.dumps(t2_clean, ensure_ascii=False),
        )
        _invalidate_data_caches()
        st.success(f"Match {match_id} enregistré dans l'historique.")

# ==============================================================================
# ONGLET 2 : JOUEURS
# ==============================================================================
gk_col_cfg = {
    "Gardien": st.column_config.NumberColumn(
        "Gardien",
        help="0 = Joueur de champ, 1 = Gardien",
        min_value=0,
        max_value=1,
        step=1,
    )
}

with tab_players:
    st.subheader("👥 Base des Joueurs")
    pl_c1, pl_c2, pl_c3 = st.columns([1.5, 1.8, 2.7])
    with pl_c1:
        if st.button("➕ Nouveau joueur", type="primary", use_container_width=True, key="btn_open_add_player_tab"):
            _show_add_player_popup()
    with pl_c2:
        if st.button("🔄 Réimporter depuis Excel", use_container_width=True, key="btn_reimport_players_xl"):
            ok, msg = _import_players_from_local_excel()
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.warning(msg)
    with pl_c3:
        with_photo_cnt = sum(1 for pname in player_names if photo_lookup.get(pname, False))
        st.caption(f"Total joueurs : {len(players_df)} — Avec photo trouvée (📷) : {with_photo_cnt}")

    edited_players = st.data_editor(
        players_df,
        num_rows="dynamic",
        column_config=gk_col_cfg,
        width="stretch",
        key="players_editor",
    )
    if st.button("💾 Sauvegarder les joueurs", key="btn_save_players"):
        if "Gardien" in edited_players.columns:
            edited_players["Gardien"] = edited_players["Gardien"].apply(_clamp_gk_score)
        save_players_df(edited_players)
        _invalidate_data_caches()
        st.success("Joueurs enregistrés dans la BDD.")
        st.rerun()

# ==============================================================================
# ONGLET 3 : JOKERS
# ==============================================================================
with tab_jokers:
    st.subheader("🃏 Base des Jokers")
    jk_c1, jk_c2, jk_c3 = st.columns([1.5, 1.8, 2.7])
    with jk_c1:
        if st.button("🃏 Nouveau joker", type="primary", use_container_width=True, key="btn_open_add_joker_tab"):
            _show_add_joker_popup(player_names)
    with jk_c2:
        if st.button("🔄 Réimporter depuis Excel", use_container_width=True, key="btn_reimport_jokers_xl"):
            ok, msg = _import_jokers_from_local_excel()
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.warning(msg)
    with jk_c3:
        st.caption(f"Total jokers enregistrés : {len(joker_names)}")

    edited_jokers = st.data_editor(
        jokers_df,
        num_rows="dynamic",
        column_config=gk_col_cfg,
        width="stretch",
        key="jokers_editor",
    )
    if st.button("💾 Sauvegarder les jokers", key="btn_save_jokers"):
        if "Gardien" in edited_jokers.columns:
            edited_jokers["Gardien"] = edited_jokers["Gardien"].apply(_clamp_gk_score)
        _ensure_jokers_table_schema(_find_sqlite_db_path())
        save_jokers_df(edited_jokers)
        _invalidate_data_caches()
        st.success("Jokers enregistrés dans la BDD.")
        st.rerun()

# ==============================================================================
# ONGLET 4 : ÉTATS & BLESSURES
# ==============================================================================
with tab_states:
    st.subheader("🩺 États, Forme & Blessures")
    edited_states = st.data_editor(
        states_df,
        num_rows="dynamic",
        width="stretch",
        key="states_editor",
    )
    if st.button("💾 Sauvegarder les états", key="btn_save_states"):
        save_injuries_states_df(edited_states)
        _invalidate_data_caches()
        st.success("États enregistrés dans la BDD.")
        st.rerun()

# ==============================================================================
# ONGLET 5 : CALIBRAGE, CARTES & POLICE (SOURIS + TACTILE MOBILE + RÉGLETTES)
# ==============================================================================
with tab_calib:
    st.subheader("📐 Calibrage Terrains, Cartes & Police")

    sub_t1, sub_t2, sub_t3 = st.tabs([
        "🏟️ Terrain & Positions 3D",
        "🃏 Config Cartes & Nom Joueur (Calibrage visuel)",
        "🔤 Police (/fonts) & Style Global",
    ])

    with sub_t1:
        st.caption(
            "👆 **Déplacement direct à la souris ou au doigt** sur les 10 cartes du terrain, "
            "synchronisé en temps réel avec les réglettes horizontales."
        )

        with st.expander("📤 Ajouter un terrain dans la BDD", expanded=False):
            up_c1, up_c2 = st.columns([2, 2])
            with up_c1:
                uploaded_field = st.file_uploader(
                    "Choisir un visuel de terrain (PNG / JPG / WEBP)",
                    type=["png", "jpg", "jpeg", "webp"],
                    key="up_field_file",
                )
            with up_c2:
                default_lbl = os.path.splitext(uploaded_field.name)[0] if uploaded_field else ""
                custom_lbl = st.text_input(
                    "Nom d'affichage en BDD (optionnel)",
                    value=default_lbl,
                    placeholder="Ex: Terrain Volcan 3D",
                    key="up_field_label",
                )
            if uploaded_field is not None and st.button("📥 Enregistrer dans la BDD", key="btn_add_field_db"):
                final_lbl = custom_lbl.strip() or os.path.splitext(uploaded_field.name)[0]
                upsert_field_catalog_item(
                    file_key=uploaded_field.name,
                    display_name=final_lbl,
                    image_bytes=uploaded_field.getvalue(),
                )
                _invalidate_data_caches()
                st.success(f"Terrain « {final_lbl} » ajouté en BDD.")
                st.rerun()

        if not all_field_keys:
            st.info("Aucun terrain disponible. Ajoute un visuel via l'upload ci-dessus ou dans `terrains/`.")
        else:
            sel_c, ren_c = st.columns([2, 2])
            with sel_c:
                selected_key = st.selectbox(
                    "Terrain à calibrer :",
                    options=all_field_keys,
                    format_func=lambda k: f"{catalog_map.get(k, {}).get('display_name') or os.path.splitext(k)[0]}  ({k})",
                    key="calib_selected_field_key",
                )

            cur_info = catalog_map.get(selected_key, {})
            cur_name = cur_info.get("display_name") or os.path.splitext(selected_key)[0]

            with ren_c:
                edited_field_name = st.text_input(
                    "Renommer ce terrain (BDD) :",
                    value=cur_name,
                    key=f"rename_input_{selected_key}",
                )
                act_c1, act_c2 = st.columns([1, 1])
                with act_c1:
                    if st.button("💾 Renommer", key=f"btn_rename_apply_{selected_key}"):
                        if edited_field_name.strip():
                            rename_field_display_name(selected_key, edited_field_name.strip())
                            _invalidate_data_caches()
                            st.success(f"Renommé en « {edited_field_name.strip()} ».")
                            st.rerun()
                with act_c2:
                    if st.button("🗑️ Supprimer BDD", key=f"btn_delete_field_db_{selected_key}"):
                        delete_field_catalog_item(selected_key)
                        _invalidate_data_caches()
                        st.warning(f"« {cur_name} » supprimé de la BDD.")
                        st.rerun()

            base_sz_def, saved_map = _get_field_calib_data(selected_key, fp_df)

            mem_slots_key = f"calib_mem_slots_{selected_key}"
            if mem_slots_key not in st.session_state:
                init_dict = {}
                for slot_id, _, dx, dy, ds in DEFAULT_SLOTS:
                    item = saved_map.get(slot_id, {})
                    init_dict[slot_id] = {
                        "x": float(item.get("x", dx)),
                        "y": float(item.get("y", dy)),
                        "scale": float(item.get("scale", ds)),
                    }
                st.session_state[mem_slots_key] = init_dict

            pos_dict = st.session_state[mem_slots_key]

            active_title = edited_field_name.strip() or cur_name
            st.markdown(f"### Aperçu interactif — **{active_title}**")

            card_size_pct = st.slider(
                "Taille de base des cartes (% largeur terrain) :",
                min_value=5.0,
                max_value=26.0,
                value=float(max(5.0, min(26.0, base_sz_def))),
                step=0.25,
                key=f"calib_base_size_{selected_key}",
            )

            with st.expander("✨ Assistant Effet 3D / Perspective rapide", expanded=False):
                persp_intensity = st.slider(
                    "Intensité perspective 3D :",
                    min_value=0.0,
                    max_value=0.6,
                    value=0.25,
                    step=0.02,
                    key=f"persp_intensity_{selected_key}",
                )
                if st.button("🎯 Appliquer l'échelle 3D selon la position Y", key=f"btn_apply_3d_{selected_key}"):
                    for slot_id in pos_dict:
                        y_norm = max(0.0, min(1.0, pos_dict[slot_id]["y"] / 100.0))
                        new_sc = round(0.85 + (y_norm - 0.5) * 2.0 * persp_intensity, 2)
                        pos_dict[slot_id]["scale"] = new_sc
                        st.session_state[f"calib_sc_{selected_key}_{slot_id}"] = new_sc
                    st.session_state[mem_slots_key] = pos_dict
                    save_field_position(selected_key, card_size_pct, pos_dict)
                    _invalidate_data_caches()
                    st.rerun()

            slot_label_map = {s[0]: s[1] for s in DEFAULT_SLOTS}
            slot_ids_list = [s[0] for s in DEFAULT_SLOTS]
            active_slot_key = f"calib_active_slot_{selected_key}"

            pending_slot_key = f"_pending_slot_{selected_key}"
            if pending_slot_key in st.session_state:
                p_slot = st.session_state.pop(pending_slot_key)
                if p_slot in slot_ids_list:
                    st.session_state[active_slot_key] = p_slot

            if active_slot_key not in st.session_state:
                st.session_state[active_slot_key] = slot_ids_list[0]

            for sid in slot_ids_list:
                px_k = f"_pending_x_{selected_key}_{sid}"
                py_k = f"_pending_y_{selected_key}_{sid}"
                wx_k = f"calib_x_{selected_key}_{sid}"
                wy_k = f"calib_y_{selected_key}_{sid}"
                if px_k in st.session_state:
                    st.session_state[wx_k] = float(st.session_state.pop(px_k))
                elif wx_k not in st.session_state:
                    st.session_state[wx_k] = float(pos_dict[sid]["x"])

                if py_k in st.session_state:
                    st.session_state[wy_k] = float(st.session_state.pop(py_k))
                elif wy_k not in st.session_state:
                    st.session_state[wy_k] = float(pos_dict[sid]["y"])

                wsc_k = f"calib_sc_{selected_key}_{sid}"
                if wsc_k not in st.session_state:
                    st.session_state[wsc_k] = float(pos_dict[sid]["scale"])

            current_selected_slot = st.session_state[active_slot_key]

            s_c1, s_c2, s_c3, s_c4 = st.columns([2, 1, 1, 1])
            with s_c1:
                active_slot = st.selectbox(
                    "Poste à ajuster :",
                    options=slot_ids_list,
                    format_func=lambda sid: slot_label_map[sid],
                    key=active_slot_key,
                )
            with s_c2:
                val_x = st.slider(
                    "Pos X (%)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    key=f"calib_x_{selected_key}_{active_slot}",
                )
            with s_c3:
                val_y = st.slider(
                    "Pos Y (%)",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    key=f"calib_y_{selected_key}_{active_slot}",
                )
            with s_c4:
                val_sc = st.slider(
                    "Échelle 3D",
                    min_value=0.5,
                    max_value=1.6,
                    step=0.02,
                    key=f"calib_sc_{selected_key}_{active_slot}",
                )

            pos_dict[active_slot]["x"] = float(val_x)
            pos_dict[active_slot]["y"] = float(val_y)
            pos_dict[active_slot]["scale"] = float(val_sc)
            st.session_state[mem_slots_key] = pos_dict

            calib_series = st.session_state.get("match_w_gen", "card")
            calib_seed = int(st.session_state.get("match_w_card_seed", 0))
            drag_field_res = _render_field_composition(
                field_key=selected_key,
                cat_map=catalog_map,
                team1=[],
                team2=[],
                card_size_pct=card_size_pct,
                pos_dict=pos_dict,
                fonts_catalog=fonts_catalog,
                selected_font_file=st.session_state["ui_font_file"],
                card_images_map=card_images_map,
                series_files_map=series_files_map,
                photo_cfg=_get_card_photo_placement(calib_series, cards_cfg_df),
                photo_index=photos_file_index,
                card_title_px=int(st.session_state["ui_card_font_px"]),
                active_slot=current_selected_slot,
                show_grid_for_slot=True,
                height_px=640,
                series_label=calib_series,
                roll_seed=calib_seed,
                interactive_drag=True,
                widget_key=f"drag_field_stage_{selected_key}",
            )

            if isinstance(drag_field_res, dict) and drag_field_res.get("id") in pos_dict:
                drag_seq_key = f"last_field_drag_seq_{selected_key}"
                new_seq = drag_field_res.get("seq")
                if st.session_state.get(drag_seq_key) != new_seq:
                    st.session_state[drag_seq_key] = new_seq
                    moved_slot = str(drag_field_res["id"])
                    new_x = max(8.0, min(92.0, float(drag_field_res["x"])))
                    new_y = max(10.0, min(90.0, float(drag_field_res["y"])))
                    pos_dict[moved_slot]["x"] = new_x
                    pos_dict[moved_slot]["y"] = new_y
                    st.session_state[mem_slots_key] = pos_dict
                    st.session_state[pending_slot_key] = moved_slot
                    st.session_state[f"_pending_x_{selected_key}_{moved_slot}"] = new_x
                    st.session_state[f"_pending_y_{selected_key}_{moved_slot}"] = new_y
                    st.rerun()

            save_c1, save_c2 = st.columns([1, 1])
            with save_c1:
                if st.button("💾 Enregistrer les positions", type="primary", key=f"btn_save_fpos_{selected_key}"):
                    save_field_position(selected_key, card_size_pct, pos_dict)
                    _invalidate_data_caches()
                    st.success(f"Positions enregistrées pour « {active_title} ».")
            with save_c2:
                if st.button("↩️ Réinitialiser ce terrain", key=f"btn_reset_fpos_{selected_key}"):
                    delete_field_position(selected_key)
                    st.session_state.pop(mem_slots_key, None)
                    for sid, _, _, _, _ in DEFAULT_SLOTS:
                        st.session_state.pop(f"calib_x_{selected_key}_{sid}", None)
                        st.session_state.pop(f"calib_y_{selected_key}_{sid}", None)
                        st.session_state.pop(f"calib_sc_{selected_key}_{sid}", None)
                    _invalidate_data_caches()
                    st.info("Positions réinitialisées.")
                    st.rerun()

    with sub_t2:
        st.caption(
            "👆 **Déplacement direct à la souris ou au doigt** sur la photo du joueur et sur son nom dans l'aperçu de carte, "
            "synchronisé avec les réglettes horizontales. Les boutons **Enregistrer** sauvegardent **Photo + Nom** ensemble."
        )

        all_registered_names = [n.strip() for n in (player_names + joker_names) if str(n).strip()]
        longest_name_detected = max(all_registered_names, key=len) if all_registered_names else "Joker Alexandre"

        top_cfg_c1, top_cfg_c2, top_cfg_c3 = st.columns([1.6, 1.8, 1.6])
        with top_cfg_c1:
            calib_target_gen = st.selectbox(
                "🃏 Carte / Génération à calibrer :",
                options=series_choices,
                key="calib_card_gen_select",
            )
        with top_cfg_c2:
            test_name_options = [longest_name_detected] + [
                n for n in sorted(all_registered_names, key=lambda x: (-len(x), x)) if n != longest_name_detected
            ]
            selected_sample_name = st.selectbox(
                f"📏 Nom témoin (plus long : {longest_name_detected} — {len(longest_name_detected)} car.) :",
                options=test_name_options,
                key="calib_sample_player_name",
            )
        with top_cfg_c3:
            custom_override_name = st.text_input(
                "Ou saisir un nom test personnalisé :",
                value="",
                placeholder=longest_name_detected,
                key="calib_custom_sample_name",
            )

        preview_display_name = custom_override_name.strip() or selected_sample_name
        cur_gen_cfg = _get_card_photo_placement(calib_target_gen, cards_cfg_df)

        k_ph_size = f"cfg_ph_size_{calib_target_gen}"
        k_ph_x = f"cfg_ph_x_{calib_target_gen}"
        k_ph_y = f"cfg_ph_y_{calib_target_gen}"
        k_nm_size = f"cfg_nm_size_{calib_target_gen}"
        k_nm_x = f"cfg_nm_x_{calib_target_gen}"
        k_nm_y = f"cfg_nm_y_{calib_target_gen}"

        pending_map = {
            f"_p_ph_x_{calib_target_gen}": k_ph_x,
            f"_p_ph_y_{calib_target_gen}": k_ph_y,
            f"_p_nm_x_{calib_target_gen}": k_nm_x,
            f"_p_nm_y_{calib_target_gen}": k_nm_y,
        }
        for p_key, target_w_key in pending_map.items():
            if p_key in st.session_state:
                st.session_state[target_w_key] = float(st.session_state.pop(p_key))

        if k_ph_size not in st.session_state:
            st.session_state[k_ph_size] = float(max(30.0, min(110.0, cur_gen_cfg["size_pct"])))
        if k_ph_x not in st.session_state:
            st.session_state[k_ph_x] = float(max(10.0, min(90.0, cur_gen_cfg["x_pct"])))
        if k_ph_y not in st.session_state:
            st.session_state[k_ph_y] = float(max(10.0, min(80.0, cur_gen_cfg["y_pct"])))
        if k_nm_size not in st.session_state:
            st.session_state[k_nm_size] = float(max(8.0, min(36.0, cur_gen_cfg["name_size_px"])))
        if k_nm_x not in st.session_state:
            st.session_state[k_nm_x] = float(max(10.0, min(90.0, cur_gen_cfg["name_x_pct"])))
        if k_nm_y not in st.session_state:
            st.session_state[k_nm_y] = float(max(50.0, min(98.0, cur_gen_cfg["name_y_pct"])))

        vis_col, ctrl_col = st.columns([1.2, 1.8])
        with ctrl_col:
            st.markdown("##### 🖼️ Réglage Photo joueur")
            ph_c1, ph_c2, ph_c3 = st.columns(3)
            with ph_c1:
                cfg_ph_size = st.slider(
                    "Taille photo (%)",
                    min_value=30.0,
                    max_value=110.0,
                    step=1.0,
                    key=k_ph_size,
                )
            with ph_c2:
                cfg_ph_x = st.slider(
                    "Photo Pos X (%)",
                    min_value=10.0,
                    max_value=90.0,
                    step=0.5,
                    key=k_ph_x,
                )
            with ph_c3:
                cfg_ph_y = st.slider(
                    "Photo Pos Y (%)",
                    min_value=10.0,
                    max_value=80.0,
                    step=0.5,
                    key=k_ph_y,
                )

            st.markdown("##### ✍️ Réglage Texte (Taille & Position du Nom)")
            nm_c1, nm_c2, nm_c3 = st.columns(3)
            with nm_c1:
                cfg_nm_size = st.slider(
                    "Taille nom (px)",
                    min_value=8.0,
                    max_value=36.0,
                    step=0.5,
                    key=k_nm_size,
                )
            with nm_c2:
                cfg_nm_x = st.slider(
                    "Nom Pos X (%)",
                    min_value=10.0,
                    max_value=90.0,
                    step=0.5,
                    key=k_nm_x,
                )
            with nm_c3:
                cfg_nm_y = st.slider(
                    "Nom Pos Y (%)",
                    min_value=50.0,
                    max_value=98.0,
                    step=0.5,
                    key=k_nm_y,
                )

            st.info(
                f"**Valeurs actives pour « {calib_target_gen} » :** "
                f"Photo `{cfg_ph_size:.0f}%` (X={cfg_ph_x:.1f}%, Y={cfg_ph_y:.1f}%) · "
                f"**Nom taille `{cfg_nm_size:.1f}px`** (X={cfg_nm_x:.1f}%, Y={cfg_nm_y:.1f}%)"
            )

            live_cfg = {
                "size_pct": cfg_ph_size,
                "x_pct": cfg_ph_x,
                "y_pct": cfg_ph_y,
                "name_size_px": cfg_nm_size,
                "name_x_pct": cfg_nm_x,
                "name_y_pct": cfg_nm_y,
            }

            act_g1, act_g2 = st.columns(2)
            with act_g1:
                if st.button(
                    f"💾 Enregistrer Photo & Nom (« {calib_target_gen} »)",
                    type="primary",
                    use_container_width=True,
                    key="btn_save_single_gen_cfg",
                ):
                    base_table = _cast_card_df_float(cards_cfg_df) if (cards_cfg_df is not None and not cards_cfg_df.empty) else pd.DataFrame()
                    if base_table.empty:
                        base_table = _cast_card_df_float(pd.DataFrame({"Génération": series_choices}))
                    gen_col_name = "Génération" if "Génération" in base_table.columns else ("Carte" if "Carte" in base_table.columns else "Génération")
                    if gen_col_name not in base_table.columns:
                        base_table[gen_col_name] = series_choices

                    base_table[gen_col_name] = base_table[gen_col_name].astype("object")
                    mask = base_table[gen_col_name].astype(str).str.strip().str.lower() == calib_target_gen.strip().lower()
                    if not mask.any():
                        new_line = _cast_card_df_float(pd.DataFrame([{
                            gen_col_name: calib_target_gen,
                            "Taille (%)": float(cfg_ph_size),
                            "Pos_X (%)": float(cfg_ph_x),
                            "Pos_Y (%)": float(cfg_ph_y),
                            "Nom_Taille (px)": float(cfg_nm_size),
                            "Nom_Pos_X (%)": float(cfg_nm_x),
                            "Nom_Pos_Y (%)": float(cfg_nm_y),
                        }]))
                        base_table = pd.concat([base_table, new_line], ignore_index=True)
                    else:
                        base_table.loc[mask, "Taille (%)"] = float(cfg_ph_size)
                        base_table.loc[mask, "Pos_X (%)"] = float(cfg_ph_x)
                        base_table.loc[mask, "Pos_Y (%)"] = float(cfg_ph_y)
                        base_table.loc[mask, "Nom_Taille (px)"] = float(cfg_nm_size)
                        base_table.loc[mask, "Nom_Pos_X (%)"] = float(cfg_nm_x)
                        base_table.loc[mask, "Nom_Pos_Y (%)"] = float(cfg_nm_y)

                    _persist_cards_config_full(base_table)
                    st.session_state["calib_status_msg"] = (
                        f"Enregistré pour « {calib_target_gen} » : Photo ({cfg_ph_x:.1f}%, {cfg_ph_y:.1f}%, {cfg_ph_size:.0f}%) "
                        f"& Nom ({cfg_nm_size:.1f}px, X={cfg_nm_x:.1f}%, Y={cfg_nm_y:.1f}%)."
                    )
                    st.rerun()

            with act_g2:
                if st.button(
                    "🌐 Appliquer Photo & Nom à TOUTES les cartes",
                    use_container_width=True,
                    key="btn_apply_name_all_gens",
                ):
                    base_table = cards_cfg_df.copy() if cards_cfg_df is not None else pd.DataFrame()
                    gen_col_name = "Génération" if "Génération" in base_table.columns else ("Carte" if "Carte" in base_table.columns else "Génération")
                    existing_gens = (
                        [str(x).strip() for x in base_table[gen_col_name].tolist() if str(x).strip()]
                        if not base_table.empty and gen_col_name in base_table.columns
                        else []
                    )
                    all_gens = list(dict.fromkeys(series_choices + existing_gens))
                    rows_all = []
                    for g_item in all_gens:
                        rows_all.append({
                            "Génération": g_item,
                            "Taille (%)": float(cfg_ph_size),
                            "Pos_X (%)": float(cfg_ph_x),
                            "Pos_Y (%)": float(cfg_ph_y),
                            "Nom_Taille (px)": float(cfg_nm_size),
                            "Nom_Pos_X (%)": float(cfg_nm_x),
                            "Nom_Pos_Y (%)": float(cfg_nm_y),
                        })
                        st.session_state[f"cfg_ph_size_{g_item}"] = float(cfg_ph_size)
                        st.session_state[f"cfg_ph_x_{g_item}"] = float(cfg_ph_x)
                        st.session_state[f"cfg_ph_y_{g_item}"] = float(cfg_ph_y)
                        st.session_state[f"cfg_nm_size_{g_item}"] = float(cfg_nm_size)
                        st.session_state[f"cfg_nm_x_{g_item}"] = float(cfg_nm_x)
                        st.session_state[f"cfg_nm_y_{g_item}"] = float(cfg_nm_y)
                    _persist_cards_config_full(_cast_card_df_float(pd.DataFrame(rows_all)))
                    st.session_state["calib_status_msg"] = (
                        f"Appliqué & sauvegardé sur TOUTES les cartes : Nom {cfg_nm_size:.1f}px (X={cfg_nm_x:.1f}%, Y={cfg_nm_y:.1f}%)."
                    )
                    st.rerun()

            if "calib_status_msg" in st.session_state:
                st.success(st.session_state.pop("calib_status_msg"))

        with vis_col:
            st.markdown(f"##### Aperçu interactif (`{calib_target_gen}`)")
            sample_photo_url = _get_photo_data_url("", preview_display_name, photos_file_index)
            if not sample_photo_url and photos_file_index:
                first_photo_path = next(iter(photos_file_index.values()))
                sample_photo_url = _get_photo_data_url(first_photo_path, "", photos_file_index)

            sample_player_obj = {
                "Nom": preview_display_name,
                "Photo": "",
                "_PhotoDataUrl": sample_photo_url,
            }
            faces_css, active_family = _get_font_face_css(fonts_catalog, st.session_state["ui_font_file"])
            preview_card_html = (
                f"<style>{faces_css} * {{ font-family:'{active_family}', sans-serif; }}</style>"
                + _build_raw_card_html(
                    player_data=sample_player_obj,
                    series_label=calib_target_gen,
                    card_images_map=card_images_map,
                    series_files_map=series_files_map,
                    photo_cfg=live_cfg,
                    photo_index=photos_file_index,
                    font_px=int(st.session_state["ui_card_font_px"]),
                    extra_style="width:100%;height:100%;",
                    interactive_drag=True,
                )
            )
            drag_card_res = _drag_stage_widget(
                html=preview_card_html,
                height=380,
                max_width="285px",
                aspect_ratio="3 / 4",
                badge_text="Glisse la photo ou le nom",
                key=f"drag_card_stage_{calib_target_gen}",
                default=None,
            )

            if isinstance(drag_card_res, dict) and drag_card_res.get("id") in ("photo", "name"):
                card_seq_key = f"last_card_drag_seq_{calib_target_gen}"
                new_seq = drag_card_res.get("seq")
                if st.session_state.get(card_seq_key) != new_seq:
                    st.session_state[card_seq_key] = new_seq
                    if drag_card_res["id"] == "photo":
                        st.session_state[f"_p_ph_x_{calib_target_gen}"] = float(drag_card_res["x"])
                        st.session_state[f"_p_ph_y_{calib_target_gen}"] = float(drag_card_res["y"])
                    elif drag_card_res["id"] == "name":
                        st.session_state[f"_p_nm_x_{calib_target_gen}"] = float(drag_card_res["x"])
                        st.session_state[f"_p_nm_y_{calib_target_gen}"] = float(drag_card_res["y"])
                    st.rerun()

        st.divider()
        if st.button("📥 Importer depuis database_cartes_config.xlsx", key="btn_imp_gen_excel"):
            ok, msg = _repair_and_import_cards_config()
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

        editor_nonce = int(st.session_state.get("cards_cfg_editor_nonce", 0))
        edited_cards_cfg = st.data_editor(
            _cast_card_df_float(cards_cfg_df) if (cards_cfg_df is not None and not cards_cfg_df.empty) else cards_cfg_df,
            num_rows="dynamic",
            width="stretch",
            key=f"cards_cfg_editor_{editor_nonce}",
        )
        if st.button("💾 Sauvegarder le tableau complet", key="btn_save_cards_cfg"):
            _persist_cards_config_full(edited_cards_cfg)
            st.success("Configuration des cartes (Photo + Nom) enregistrée.")
            st.rerun()

    with sub_t3:
        st.caption(f"Par défaut : `{DEFAULT_FONT_FILENAME}`. Sélectionne une police du dossier `{FONTS_DIR}/` (.ttf, .otf, .woff, .woff2).")
        f_cols = st.columns([2, 1.2])
        with f_cols[0]:
            _render_local_font_selectbox(widget_key="calib_w_font", label="Police du dossier /fonts :")
        with f_cols[1]:
            new_card_px = st.slider(
                "Multiplicateur global taille texte cartes (12 = 100%) :",
                min_value=8,
                max_value=22,
                value=int(st.session_state.get("ui_card_font_px", 12)),
                step=1,
                key="sld_card_font_px",
            )

        if st.button("✨ Appliquer le style global", type="primary", key="btn_apply_font_style"):
            st.session_state["ui_card_font_px"] = new_card_px
            st.success("Style global appliqué.")
            st.rerun()

# ==============================================================================
# ONGLET 6 : HISTORIQUE & RÉGÉNÉRATION
# ==============================================================================
with tab_history:
    st.subheader("📜 Historique des Matchs & Régénération")
    hist_df = _cached_history_df()
    if hist_df.empty:
        st.info("Aucun match enregistré pour le moment.")
    else:
        display_cols = [c for c in ["Match_ID", "Date", "T1_Joueurs", "T2_Joueurs", "T1_Att", "T1_Def", "T2_Att", "T2_Def"] if c in hist_df.columns]
        st.dataframe(hist_df[display_cols], width="stretch", hide_index=True)

        st.divider()
        st.markdown("### 🔄 Sélection d'un match à régénérer")

        match_labels = []
        for idx, r in hist_df.iterrows():
            mid = str(r.get("Match_ID") or f"Match_{idx}")
            dt_s = str(r.get("Date") or "")
            t1_s = str(r.get("T1_Joueurs") or "")
            t2_s = str(r.get("T2_Joueurs") or "")
            match_labels.append((idx, f"{mid} ({dt_s}) — {t1_s} vs {t2_s}"))

        sel_hist_idx = st.selectbox(
            "1. Choisir un match dans l'historique :",
            options=[item[0] for item in match_labels],
            format_func=lambda i: dict(match_labels)[i],
            key="hist_regen_select",
        )

        h_selected_row = hist_df.iloc[sel_hist_idx]
        cand_t1 = _normalize_history_team_list(
            h_selected_row.get("Team1_JSON", ""),
            h_selected_row.get("T1_Joueurs", ""),
            players_df,
            photo_index=photos_file_index,
        )
        cand_t2 = _normalize_history_team_list(
            h_selected_row.get("Team2_JSON", ""),
            h_selected_row.get("T2_Joueurs", ""),
            players_df,
            photo_index=photos_file_index,
        )
        cand_all_players = cand_t1 + cand_t2

        h_series, h_seed = _render_card_selector_after_selection(
            prefix="hist",
            series_choices=series_choices,
        )
        hist_photo_cfg = _get_card_photo_placement(h_series, cards_cfg_df)

        st.markdown("#### 👀 Aperçu des 3 cartes retenues (Équipe 1, Équipe 2 & Joker)")
        _render_series_three_cards_preview(
            series_label=h_series,
            card_images_map=card_images_map,
            series_files_map=series_files_map,
            photo_cfg=hist_photo_cfg,
            font_px=int(st.session_state["ui_card_font_px"]),
            roll_seed=h_seed,
        )

        hc_f, hc_p = st.columns([1.2, 1.8])
        with hc_f:
            regen_field = st.selectbox(
                "🏟️ Terrain :",
                options=all_field_keys if all_field_keys else [""],
                format_func=lambda k: catalog_map.get(k, {}).get("display_name") or os.path.splitext(k)[0] if k else "Aucun terrain",
                key="hist_regen_field",
            )
        with hc_p:
            _render_local_font_selectbox(widget_key="hist_w_font", label="🔤 Police (/fonts) :")

        def _cb_regen_history_here(m_idx: int, f_key: str, u_series: str, u_seed: int):
            st.session_state["hist_active_preview_idx"] = m_idx
            st.session_state["hist_active_field"] = f_key
            st.session_state["hist_rendered_series"] = u_series
            st.session_state["hist_rendered_seed"] = u_seed
            st.session_state["hist_show_rendered_field"] = True

        def _cb_send_history_to_match(t1_list: list[dict], t2_list: list[dict], all_p: list[dict], valid_names: list[str], valid_jokers: list[str], u_series: str, u_seed: int):
            merged_p = [p["Nom"] for p in all_p if p["Nom"] in valid_names]
            merged_j = [p["Nom"] for p in all_p if p["Nom"] in valid_jokers]
            for pname in valid_names:
                st.session_state[f"pchk_{pname}"] = pname in merged_p
            for jname in valid_jokers:
                st.session_state[f"jchk_{jname}"] = jname in merged_j
            st.session_state["match_validated_pool"] = _build_pool_from_names(
                merged_p + merged_j, players_df, jokers_df, states_df, photos_file_index
            )
            st.session_state["team1_comp"] = t1_list
            st.session_state["team2_comp"] = t2_list
            st.session_state["match_w_gen"] = u_series
            st.session_state["match_w_card_seed"] = u_seed
            st.session_state["hist_loaded_notice"] = True

        r_cols = st.columns([1.4, 1.5, 2.1])
        with r_cols[0]:
            st.button(
                "🔄 Régénérer ce match",
                type="primary",
                key="btn_hist_regen_apply",
                on_click=_cb_regen_history_here,
                args=(sel_hist_idx, regen_field, h_series, h_seed),
            )

        with r_cols[1]:
            st.button(
                "📤 Charger dans Composition & Match",
                key="btn_hist_to_match",
                on_click=_cb_send_history_to_match,
                args=(cand_t1, cand_t2, cand_all_players, player_names, joker_names, h_series, h_seed),
            )

        if st.session_state.pop("hist_loaded_notice", False):
            st.success("Match et série chargés dans Composition & Match.")

        if st.session_state.get("hist_show_rendered_field"):
            active_h_idx = st.session_state.get("hist_active_preview_idx", sel_hist_idx)
            active_h_field = st.session_state.get("hist_active_field", regen_field)
            h_row = hist_df.iloc[active_h_idx]
            ht1 = _normalize_history_team_list(
                h_row.get("Team1_JSON", ""),
                h_row.get("T1_Joueurs", ""),
                players_df,
                photo_index=photos_file_index,
            )
            ht2 = _normalize_history_team_list(
                h_row.get("Team2_JSON", ""),
                h_row.get("T2_Joueurs", ""),
                players_df,
                photo_index=photos_file_index,
            )

            if active_h_field:
                h_size, h_pos = _get_field_calib_data(active_h_field, fp_df)
                active_h_series = st.session_state.get("hist_rendered_series", h_series)
                active_h_seed = int(st.session_state.get("hist_rendered_seed", h_seed))
                _render_field_composition(
                    field_key=active_h_field,
                    cat_map=catalog_map,
                    team1=ht1,
                    team2=ht2,
                    card_size_pct=h_size,
                    pos_dict=h_pos,
                    fonts_catalog=fonts_catalog,
                    selected_font_file=st.session_state["ui_font_file"],
                    card_images_map=card_images_map,
                    series_files_map=series_files_map,
                    photo_cfg=_get_card_photo_placement(active_h_series, cards_cfg_df),
                    photo_index=photos_file_index,
                    card_title_px=int(st.session_state["ui_card_font_px"]),
                    height_px=640,
                    series_label=active_h_series,
                    roll_seed=active_h_seed,
                )
        elif regen_field:
            _render_empty_field_preview(
                field_key=regen_field,
                cat_map=catalog_map,
                height_px=560,
            )
