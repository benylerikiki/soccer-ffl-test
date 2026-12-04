import base64
import datetime
import json
import os
import sqlite3
import pandas as pd

try:
    import streamlit as st
except Exception:
    st = None

DB_PATH = "soccer_ffl.db"

PLAYERS_EXCEL_CANDIDATES = [
    "database_joueurs_v2.a.xlsx",
    "database_joueurs_v2.xlsx",
    "database_joueurs.xlsx",
]
JOKERS_EXCEL_CANDIDATES = [
    "database_jokers.xlsx",
]
CARDS_CONFIG_EXCEL_CANDIDATES = [
    "database_cartes_config.xlsx",
]
HISTORY_EXCEL_CANDIDATES = [
    "database_historique.xlsx",
    "historique_matchs.xlsx",
]

DEFAULT_PHOTO_SIZE_PCT = 82.0
DEFAULT_PHOTO_X_PCT = 50.0
DEFAULT_PHOTO_Y_PCT = 35.0

JOKERS_REQUIRED_COLS = [
    ("Nom Joker", "TEXT", "''"),
    ("Joueur Rattaché", "TEXT", "'Aucun'"),
    ("Note Globale", "INTEGER", "5"),
    ("Attaque", "INTEGER", "5"),
    ("Défense", "INTEGER", "5"),
    ("Gardien", "INTEGER", "1"),
    ("Collectif", "INTEGER", "5"),
    ("Photo", "TEXT", "''"),
]


def _first_existing_path(candidates: list[str]) -> str | None:
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def text_to_score(val) -> int:
    """Convertit une note (int, float ou chaîne) en entier borné entre 1 et 10."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 5
    if isinstance(val, (int, float)):
        return max(1, min(10, int(round(val))))
    s = str(val).strip().replace(",", ".")
    try:
        return max(1, min(10, int(round(float(s)))))
    except Exception:
        return 5


def _ensure_fields_catalog_table(conn: sqlite3.Connection):
    """Garantit que la table `fields_catalog` existe avant toute requête."""
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fields_catalog (
                file_key TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                image_b64 TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
            """
        )
        conn.commit()
    except sqlite3.OperationalError:
        pass


def _ensure_jokers_schema(conn: sqlite3.Connection):
    """Crée ou migre la table `jokers` en toute sécurité (insensible à la casse)."""
    c = conn.cursor()
    try:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS jokers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                "Nom Joker" TEXT,
                "Joueur Rattaché" TEXT DEFAULT 'Aucun',
                "Note Globale" INTEGER DEFAULT 5,
                "Attaque" INTEGER DEFAULT 5,
                "Défense" INTEGER DEFAULT 5,
                "Gardien" INTEGER DEFAULT 1,
                "Collectif" INTEGER DEFAULT 5,
                "Photo" TEXT DEFAULT ''
            )
            """
        )
        conn.commit()
    except sqlite3.OperationalError:
        pass

    try:
        c.execute('PRAGMA table_info("jokers")')
        existing_cols_lower = {str(row[1]).strip().lower() for row in c.fetchall()}
        for col_name, col_type, default_sql in JOKERS_REQUIRED_COLS:
            if col_name.strip().lower() not in existing_cols_lower:
                try:
                    c.execute(f'ALTER TABLE jokers ADD COLUMN "{col_name}" {col_type} DEFAULT {default_sql}')
                    conn.commit()
                except sqlite3.OperationalError:
                    pass
    except sqlite3.OperationalError:
        pass


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    _ensure_fields_catalog_table(conn)
    _ensure_jokers_schema(conn)
    return conn


def push_db_to_github():
    """Pousse `soccer_ffl.db` vers GitHub uniquement si `[github]` est configuré dans `st.secrets`."""
    if st is None:
        return
    try:
        if "github" not in st.secrets or not os.path.exists(DB_PATH):
            return
        import requests

        gh = st.secrets["github"]
        token = gh.get("token")
        repo = gh.get("repo")
        branch = gh.get("branch", "main")
        path = gh.get("db_path", DB_PATH)
        if not token or not repo:
            return

        url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        }

        sha = None
        resp_get = requests.get(url, headers=headers, params={"ref": branch}, timeout=10)
        if resp_get.status_code == 200:
            sha = resp_get.json().get("sha")

        with open(DB_PATH, "rb") as f:
            content_b64 = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "message": "Sync soccer_ffl.db",
            "content": content_b64,
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha

        requests.put(url, headers=headers, json=payload, timeout=15)
    except Exception:
        pass


def resolve_field_image_src(file_key: str, image_b64: str = "", fields_dir: str = "terrains") -> str:
    """Retourne un data URI base64 exploitable dans une balise <img src="...">."""
    if image_b64:
        b64_clean = image_b64.strip()
        if b64_clean.startswith("data:image"):
            return b64_clean
        ext = os.path.splitext(str(file_key))[1].lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        return f"data:{mime};base64,{b64_clean}"

    local_path = os.path.join(fields_dir, str(file_key))
    if os.path.exists(local_path):
        ext = os.path.splitext(local_path)[1].lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        with open(local_path, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("utf-8")
        return f"data:{mime};base64,{encoded}"

    return ""


def _seed_default_injuries_states(conn: sqlite3.Connection):
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM injuries_states")
    count = c.fetchone()[0]
    if count == 0:
        defaults = [
            ("Fatigué", -1, -1, 0, -1),
            ("Très fatigué / Gueule de bois", -2, -2, -1, -2),
            ("Gêne musculaire / Douleur", -1, -2, 0, -1),
            ("Reprise de blessure", -1, -1, 0, -1),
            ("En feu / Grande forme", 1, 1, 1, 1),
        ]
        c.executemany(
            """
            INSERT INTO injuries_states
            ("État / Blessure", "Modif Attaque", "Modif Défense", "Modif Gardien", "Modif Collectif")
            VALUES (?, ?, ?, ?, ?)
            """,
            defaults,
        )
        conn.commit()


def _import_players_excel_if_empty(conn: sqlite3.Connection):
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM players")
    if c.fetchone()[0] > 0:
        return
    excel_path = _first_existing_path(PLAYERS_EXCEL_CANDIDATES)
    if not excel_path:
        return

    # Récupère les photos éventuelles depuis database_joueurs_v2.xlsx si le fichier choisi n'a pas de colonne Photo
    photo_by_name = {}
    if os.path.exists("database_joueurs_v2.xlsx"):
        try:
            df_p2 = pd.read_excel("database_joueurs_v2.xlsx")
            for _, r2 in df_p2.iterrows():
                n2 = str(r2.get("Nom du Joueur", "")).strip()
                ph2 = str(r2.get("Photo", "") if pd.notna(r2.get("Photo", "")) else "").strip()
                if n2 and ph2:
                    photo_by_name[n2] = ph2
        except Exception:
            pass

    try:
        df = pd.read_excel(excel_path)
        if df.empty:
            return
        rows = []
        for _, r in df.iterrows():
            nom = str(r.get("Nom du Joueur", "")).strip()
            if not nom:
                continue
            raw_photo = str(r.get("Photo", "") if pd.notna(r.get("Photo", "")) else "").strip()
            photo_val = raw_photo or photo_by_name.get(nom, "")
            rows.append((
                nom,
                text_to_score(r.get("Attaque", 5)),
                text_to_score(r.get("Défense", 5)),
                text_to_score(r.get("Gardien", 1)),
                text_to_score(r.get("Collectif", 5)),
                str(r.get("Surnoms", "") if pd.notna(r.get("Surnoms", "")) else ""),
                photo_val,
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO players
                ("Nom du Joueur", "Attaque", "Défense", "Gardien", "Collectif", "Surnoms", "Photo")
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
    except Exception:
        pass


def _import_jokers_excel_if_empty(conn: sqlite3.Connection):
    _ensure_jokers_schema(conn)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM jokers")
    if c.fetchone()[0] > 0:
        return
    excel_path = _first_existing_path(JOKERS_EXCEL_CANDIDATES)
    if not excel_path:
        return
    try:
        df = pd.read_excel(excel_path)
        if df.empty:
            return
        rows = []
        for _, r in df.iterrows():
            nom = str(r.get("Nom Joker", "")).strip()
            if not nom:
                continue
            att = text_to_score(r.get("Attaque", r.get("Note Globale", 5)))
            dfn = text_to_score(r.get("Défense", r.get("Note Globale", 5)))
            gk = text_to_score(r.get("Gardien", 1))
            col = text_to_score(r.get("Collectif", r.get("Note Globale", 5)))
            glob = text_to_score(r.get("Note Globale", round((att + dfn + col) / 3)))
            rows.append((
                nom,
                str(r.get("Joueur Rattaché", "Aucun") if pd.notna(r.get("Joueur Rattaché", "Aucun")) else "Aucun"),
                glob,
                att,
                dfn,
                gk,
                col,
                str(r.get("Photo", "") if pd.notna(r.get("Photo", "")) else ""),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO jokers
                ("Nom Joker", "Joueur Rattaché", "Note Globale", "Attaque", "Défense", "Gardien", "Collectif", "Photo")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
    except Exception:
        pass


def _import_history_excel_if_empty(conn: sqlite3.Connection):
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM history")
    if c.fetchone()[0] > 0:
        return
    excel_path = _first_existing_path(HISTORY_EXCEL_CANDIDATES)
    if not excel_path:
        return
    try:
        df = pd.read_excel(excel_path)
        if df.empty:
            return
        for idx, r in df.iterrows():
            mid = r.get("ID Match", r.get("Match_ID", f"Hist_{idx}"))
            c.execute(
                """
                INSERT INTO history
                (Match_ID, Date, T1_Joueurs, T1_Att, T1_Def, T1_Gk, T1_Col,
                 T2_Joueurs, T2_Att, T2_Def, T2_Gk, T2_Col, Team1_JSON, Team2_JSON)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(mid if pd.notna(mid) else f"Hist_{idx}"),
                    str(r.get("Date", "") if pd.notna(r.get("Date", "")) else ""),
                    str(r.get("T1_Joueurs", "") if pd.notna(r.get("T1_Joueurs", "")) else ""),
                    int(pd.to_numeric(r.get("T1_Att", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T1_Def", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T1_Gk", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T1_Col", 0), errors="coerce") or 0),
                    str(r.get("T2_Joueurs", "") if pd.notna(r.get("T2_Joueurs", "")) else ""),
                    int(pd.to_numeric(r.get("T2_Att", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T2_Def", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T2_Gk", 0), errors="coerce") or 0),
                    int(pd.to_numeric(r.get("T2_Col", 0), errors="coerce") or 0),
                    str(r.get("Team1_JSON", "[]") if pd.notna(r.get("Team1_JSON", "[]")) else "[]"),
                    str(r.get("Team2_JSON", "[]") if pd.notna(r.get("Team2_JSON", "[]")) else "[]"),
                ),
            )
        conn.commit()
    except Exception:
        pass


def import_generations_config_excel(force_overwrite: bool = False) -> dict:
    """Importe les réglages par génération depuis `database_cartes_config.xlsx`."""
    excel_path = _first_existing_path(CARDS_CONFIG_EXCEL_CANDIDATES)
    result = {
        "exists": excel_path is not None,
        "columns": [],
        "imported": 0,
        "error": None,
    }
    if not result["exists"]:
        return result

    try:
        df = pd.read_excel(excel_path)
        result["columns"] = list(df.columns)
        if df.empty:
            return result

        col_gen = next((c for c in df.columns if str(c).strip().lower() in ("génération", "generation", "serie", "série")), None)
        col_sz = next((c for c in df.columns if "taille" in str(c).strip().lower() or "size" in str(c).strip().lower()), None)
        col_x = next((c for c in df.columns if "pos_x" in str(c).strip().lower() or str(c).strip().lower() == "x"), None)
        col_y = next((c for c in df.columns if "pos_y" in str(c).strip().lower() or str(c).strip().lower() == "y"), None)

        if not col_gen:
            result["error"] = "Colonne 'Génération' introuvable"
            return result

        conn = _get_conn()
        c = conn.cursor()
        if force_overwrite:
            c.execute("DELETE FROM generation_config")

        imported_count = 0
        for _, r in df.iterrows():
            gen_val = str(r.get(col_gen, "")).strip()
            if not gen_val or gen_val.lower() == "nan":
                continue
            sz_val = float(r.get(col_sz, DEFAULT_PHOTO_SIZE_PCT) if col_sz and pd.notna(r.get(col_sz)) else DEFAULT_PHOTO_SIZE_PCT)
            x_val = float(r.get(col_x, DEFAULT_PHOTO_X_PCT) if col_x and pd.notna(r.get(col_x)) else DEFAULT_PHOTO_X_PCT)
            y_val = float(r.get(col_y, DEFAULT_PHOTO_Y_PCT) if col_y and pd.notna(r.get(col_y)) else DEFAULT_PHOTO_Y_PCT)

            c.execute(
                """
                INSERT INTO generation_config ("Génération", "Taille (%)", "Pos_X (%)", "Pos_Y (%)")
                VALUES (?, ?, ?, ?)
                ON CONFLICT("Génération") DO UPDATE SET
                    "Taille (%)" = excluded."Taille (%)",
                    "Pos_X (%)" = excluded."Pos_X (%)",
                    "Pos_Y (%)" = excluded."Pos_Y (%)"
                """,
                (gen_val, sz_val, x_val, y_val),
            )
            imported_count += 1

        conn.commit()
        conn.close()
        result["imported"] = imported_count
        if imported_count > 0:
            push_db_to_github()
    except Exception as e:
        result["error"] = str(e)

    return result


def init_database():
    """Initialise toutes les tables SQLite et charge les données initiales si nécessaire."""
    conn = _get_conn()
    c = conn.cursor()

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS players (
            "Nom du Joueur" TEXT PRIMARY KEY,
            "Attaque" INTEGER DEFAULT 5,
            "Défense" INTEGER DEFAULT 5,
            "Gardien" INTEGER DEFAULT 1,
            "Collectif" INTEGER DEFAULT 5,
            "Surnoms" TEXT DEFAULT '',
            "Photo" TEXT DEFAULT ''
        )
        """
    )

    _ensure_jokers_schema(conn)

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS injuries_states (
            "État / Blessure" TEXT PRIMARY KEY,
            "Modif Attaque" INTEGER DEFAULT 0,
            "Modif Défense" INTEGER DEFAULT 0,
            "Modif Gardien" INTEGER DEFAULT 0,
            "Modif Collectif" INTEGER DEFAULT 0
        )
        """
    )

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS generation_config (
            "Génération" TEXT PRIMARY KEY,
            "Taille (%)" REAL DEFAULT 82.0,
            "Pos_X (%)" REAL DEFAULT 50.0,
            "Pos_Y (%)" REAL DEFAULT 35.0
        )
        """
    )

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS cartes_config (
            "Carte" TEXT PRIMARY KEY,
            "Taille (%)" REAL DEFAULT 82.0,
            "Pos_X (%)" REAL DEFAULT 50.0,
            "Pos_Y (%)" REAL DEFAULT 35.0
        )
        """
    )

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS field_positions (
            field_name TEXT PRIMARY KEY,
            card_size_pct REAL DEFAULT 13.5,
            pos_json TEXT DEFAULT '{}'
        )
        """
    )

    _ensure_fields_catalog_table(conn)

    c.execute(
        """
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            Match_ID TEXT,
            Date TEXT,
            T1_Joueurs TEXT,
            T1_Att INTEGER,
            T1_Def INTEGER,
            T1_Gk INTEGER,
            T1_Col INTEGER,
            T2_Joueurs TEXT,
            T2_Att INTEGER,
            T2_Def INTEGER,
            T2_Gk INTEGER,
            T2_Col INTEGER,
            Team1_JSON TEXT,
            Team2_JSON TEXT
        )
        """
    )

    conn.commit()

    _seed_default_injuries_states(conn)
    _import_players_excel_if_empty(conn)
    _import_jokers_excel_if_empty(conn)
    _import_history_excel_if_empty(conn)

    c.execute("SELECT COUNT(*) FROM generation_config")
    if c.fetchone()[0] == 0 and _first_existing_path(CARDS_CONFIG_EXCEL_CANDIDATES):
        conn.close()
        import_generations_config_excel(force_overwrite=False)
        return

    conn.close()


# --- CATALOGUE & RENOMMAGE DES TERRAINS ---
def load_fields_catalog_df() -> pd.DataFrame:
    empty_df = pd.DataFrame(columns=["file_key", "display_name", "image_b64", "updated_at"])
    try:
        conn = _get_conn()
        df = pd.read_sql_query(
            "SELECT file_key, display_name, image_b64, updated_at FROM fields_catalog ORDER BY display_name ASC",
            conn,
        )
        conn.close()
    except Exception:
        return empty_df

    if df.empty:
        return empty_df
    for col in ["file_key", "display_name", "image_b64", "updated_at"]:
        df[col] = df[col].fillna("").astype(str)
    return df


def upsert_field_catalog_item(file_key: str, display_name: str = None, image_bytes: bytes = None):
    """Ajoute ou met à jour un terrain en BDD (nom d'affichage et/ou image encodée)."""
    key = str(file_key).strip()
    if not key:
        return
    clean_name = (str(display_name).strip() if display_name and str(display_name).strip() else os.path.splitext(key)[0])
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    b64_str = base64.b64encode(image_bytes).decode("utf-8") if image_bytes else None

    conn = _get_conn()
    c = conn.cursor()
    c.execute("SELECT image_b64 FROM fields_catalog WHERE file_key = ?", (key,))
    existing = c.fetchone()

    if existing is None:
        c.execute(
            """
            INSERT INTO fields_catalog (file_key, display_name, image_b64, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (key, clean_name, b64_str or "", now_str),
        )
    else:
        final_b64 = b64_str if b64_str is not None else (existing[0] or "")
        c.execute(
            """
            UPDATE fields_catalog
            SET display_name = ?, image_b64 = ?, updated_at = ?
            WHERE file_key = ?
            """,
            (clean_name, final_b64, now_str, key),
        )
    conn.commit()
    conn.close()
    push_db_to_github()


def rename_field_display_name(file_key: str, new_display_name: str):
    """Renomme uniquement le libellé affiché d'un terrain sans casser ses positions enregistrées."""
    key = str(file_key).strip()
    name = str(new_display_name).strip()
    if not key or not name:
        return
    upsert_field_catalog_item(file_key=key, display_name=name, image_bytes=None)


def delete_field_catalog_item(file_key: str):
    key = str(file_key).strip()
    if not key:
        return
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM fields_catalog WHERE file_key = ?", (key,))
    c.execute("DELETE FROM field_positions WHERE field_name = ?", (key,))
    conn.commit()
    conn.close()
    push_db_to_github()


# --- JOUEURS ---
def load_players_df() -> pd.DataFrame:
    cols = ["Nom du Joueur", "Attaque", "Défense", "Gardien", "Collectif", "Surnoms", "Photo"]
    empty_df = pd.DataFrame(columns=cols)
    try:
        conn = _get_conn()
        df = pd.read_sql_query("SELECT * FROM players", conn)
        conn.close()
    except Exception:
        return empty_df

    if df.empty:
        return empty_df

    for c_name in cols:
        if c_name not in df.columns:
            df[c_name] = 1 if c_name == "Gardien" else (5 if c_name in ("Attaque", "Défense", "Collectif") else "")

    for col in ["Attaque", "Défense", "Gardien", "Collectif"]:
        df[col] = df[col].apply(text_to_score)
    for col in ["Nom du Joueur", "Surnoms", "Photo"]:
        df[col] = df[col].fillna("").astype(str)
    return df[cols]


def save_players_df(df: pd.DataFrame):
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM players")
    if df is not None and not df.empty:
        rows = []
        for _, r in df.iterrows():
            nom = str(r.get("Nom du Joueur", "")).strip()
            if not nom:
                continue
            rows.append((
                nom,
                text_to_score(r.get("Attaque", 5)),
                text_to_score(r.get("Défense", 5)),
                text_to_score(r.get("Gardien", 1)),
                text_to_score(r.get("Collectif", 5)),
                str(r.get("Surnoms", "") if pd.notna(r.get("Surnoms", "")) else ""),
                str(r.get("Photo", "") if pd.notna(r.get("Photo", "")) else ""),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO players
                ("Nom du Joueur", "Attaque", "Défense", "Gardien", "Collectif", "Surnoms", "Photo")
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
    conn.commit()
    conn.close()
    push_db_to_github()


# --- JOKERS ---
def load_jokers_df() -> pd.DataFrame:
    cols = ["Nom Joker", "Joueur Rattaché", "Note Globale", "Attaque", "Défense", "Gardien", "Collectif", "Photo"]
    empty_df = pd.DataFrame(columns=cols)
    try:
        conn = _get_conn()
        _ensure_jokers_schema(conn)
        df = pd.read_sql_query("SELECT * FROM jokers ORDER BY id ASC", conn)
        conn.close()
    except Exception:
        try:
            conn = _get_conn()
            df = pd.read_sql_query("SELECT * FROM jokers", conn)
            conn.close()
        except Exception:
            return empty_df

    if df.empty:
        return empty_df

    for c_name in cols:
        if c_name not in df.columns:
            df[c_name] = (
                "Aucun"
                if c_name == "Joueur Rattaché"
                else (1 if c_name == "Gardien" else (5 if c_name in ("Note Globale", "Attaque", "Défense", "Collectif") else ""))
            )

    for col in ["Note Globale", "Attaque", "Défense", "Gardien", "Collectif"]:
        df[col] = df[col].apply(text_to_score)
    for col in ["Nom Joker", "Joueur Rattaché", "Photo"]:
        df[col] = df[col].fillna("").astype(str)
    return df[cols]


def save_jokers_df(df: pd.DataFrame):
    conn = _get_conn()
    _ensure_jokers_schema(conn)
    c = conn.cursor()
    c.execute("DELETE FROM jokers")
    if df is not None and not df.empty:
        rows = []
        for _, r in df.iterrows():
            nom = str(r.get("Nom Joker", "")).strip()
            if not nom:
                continue
            att = text_to_score(r.get("Attaque", 5))
            dfn = text_to_score(r.get("Défense", 5))
            gk = text_to_score(r.get("Gardien", 1))
            col = text_to_score(r.get("Collectif", 5))
            glob = text_to_score(r.get("Note Globale", round((att + dfn + col) / 3)))
            rows.append((
                nom,
                str(r.get("Joueur Rattaché", "Aucun") if pd.notna(r.get("Joueur Rattaché", "Aucun")) else "Aucun"),
                glob,
                att,
                dfn,
                gk,
                col,
                str(r.get("Photo", "") if pd.notna(r.get("Photo", "")) else ""),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO jokers
                ("Nom Joker", "Joueur Rattaché", "Note Globale", "Attaque", "Défense", "Gardien", "Collectif", "Photo")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
    conn.commit()
    conn.close()
    push_db_to_github()


# --- ÉTATS & BLESSURES ---
def load_injuries_states_df() -> pd.DataFrame:
    cols = ["État / Blessure", "Modif Attaque", "Modif Défense", "Modif Gardien", "Modif Collectif"]
    empty_df = pd.DataFrame(columns=cols)
    try:
        conn = _get_conn()
        df = pd.read_sql_query("SELECT * FROM injuries_states", conn)
        conn.close()
    except Exception:
        return empty_df

    if df.empty:
        return empty_df

    for c_name in cols:
        if c_name not in df.columns:
            df[c_name] = "" if c_name == "État / Blessure" else 0

    df["État / Blessure"] = df["État / Blessure"].fillna("").astype(str)
    for col in ["Modif Attaque", "Modif Défense", "Modif Gardien", "Modif Collectif"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)
    return df[cols]


def save_injuries_states_df(df: pd.DataFrame):
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM injuries_states")
    if df is not None and not df.empty:
        rows = []
        for _, r in df.iterrows():
            lbl = str(r.get("État / Blessure", "")).strip()
            if not lbl:
                continue
            rows.append((
                lbl,
                int(pd.to_numeric(r.get("Modif Attaque", 0), errors="coerce") or 0),
                int(pd.to_numeric(r.get("Modif Défense", 0), errors="coerce") or 0),
                int(pd.to_numeric(r.get("Modif Gardien", 0), errors="coerce") or 0),
                int(pd.to_numeric(r.get("Modif Collectif", 0), errors="coerce") or 0),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO injuries_states
                ("État / Blessure", "Modif Attaque", "Modif Défense", "Modif Gardien", "Modif Collectif")
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )
    conn.commit()
    conn.close()
    push_db_to_github()


# --- CALIBRAGE GÉNÉRATIONS & CARTES ---
def load_generations_config_df() -> pd.DataFrame:
    cols = ["Génération", "Taille (%)", "Pos_X (%)", "Pos_Y (%)"]
    empty_df = pd.DataFrame(columns=cols)
    try:
        conn = _get_conn()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS generation_config (
                "Génération" TEXT PRIMARY KEY,
                "Taille (%)" REAL DEFAULT 82.0,
                "Pos_X (%)" REAL DEFAULT 50.0,
                "Pos_Y (%)" REAL DEFAULT 35.0
            )
            """
        )
        conn.commit()
        df = pd.read_sql_query("SELECT * FROM generation_config", conn)
        conn.close()
    except Exception:
        return empty_df

    if df.empty:
        return empty_df

    rename_map = {}
    for c_name in df.columns:
        low = str(c_name).strip().lower()
        if low in ("generation", "génération", "serie", "série") and "Génération" not in df.columns:
            rename_map[c_name] = "Génération"
        elif low in ("taille", "taille (%)", "size") and "Taille (%)" not in df.columns:
            rename_map[c_name] = "Taille (%)"
        elif low in ("pos_x", "pos_x (%)", "x") and "Pos_X (%)" not in df.columns:
            rename_map[c_name] = "Pos_X (%)"
        elif low in ("pos_y", "pos_y (%)", "y") and "Pos_Y (%)" not in df.columns:
            rename_map[c_name] = "Pos_Y (%)"
    if rename_map:
        df = df.rename(columns=rename_map)

    if "Génération" not in df.columns:
        df["Génération"] = ""
    df["Génération"] = df["Génération"].fillna("").astype(str)

    for col, default_val in [
        ("Taille (%)", DEFAULT_PHOTO_SIZE_PCT),
        ("Pos_X (%)", DEFAULT_PHOTO_X_PCT),
        ("Pos_Y (%)", DEFAULT_PHOTO_Y_PCT),
    ]:
        if col not in df.columns:
            df[col] = default_val
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(default_val)

    return df[cols]


def save_generations_config_df(df: pd.DataFrame):
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM generation_config")
    if df is not None and not df.empty:
        rows = []
        for _, r in df.iterrows():
            gen = str(r.get("Génération", "")).strip()
            if not gen:
                continue
            rows.append((
                gen,
                float(pd.to_numeric(r.get("Taille (%)", DEFAULT_PHOTO_SIZE_PCT), errors="coerce") or DEFAULT_PHOTO_SIZE_PCT),
                float(pd.to_numeric(r.get("Pos_X (%)", DEFAULT_PHOTO_X_PCT), errors="coerce") or DEFAULT_PHOTO_X_PCT),
                float(pd.to_numeric(r.get("Pos_Y (%)", DEFAULT_PHOTO_Y_PCT), errors="coerce") or DEFAULT_PHOTO_Y_PCT),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO generation_config ("Génération", "Taille (%)", "Pos_X (%)", "Pos_Y (%)")
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )
    conn.commit()
    conn.close()
    push_db_to_github()


def load_cards_config_df() -> pd.DataFrame:
    cols = ["Carte", "Taille (%)", "Pos_X (%)", "Pos_Y (%)"]
    empty_df = pd.DataFrame(columns=cols)
    try:
        conn = _get_conn()
        df = pd.read_sql_query("SELECT * FROM cartes_config", conn)
        conn.close()
    except Exception:
        return empty_df

    if df.empty:
        return empty_df

    if "Carte" not in df.columns:
        df["Carte"] = ""
    df["Carte"] = df["Carte"].fillna("").astype(str)

    for col, default_val in [
        ("Taille (%)", DEFAULT_PHOTO_SIZE_PCT),
        ("Pos_X (%)", DEFAULT_PHOTO_X_PCT),
        ("Pos_Y (%)", DEFAULT_PHOTO_Y_PCT),
    ]:
        if col not in df.columns:
            df[col] = default_val
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(default_val)

    return df[cols]


def save_cards_config_df(df: pd.DataFrame):
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM cartes_config")
    if df is not None and not df.empty:
        rows = []
        for _, r in df.iterrows():
            carte = str(r.get("Carte", "")).strip()
            if not carte:
                continue
            rows.append((
                carte,
                float(pd.to_numeric(r.get("Taille (%)", DEFAULT_PHOTO_SIZE_PCT), errors="coerce") or DEFAULT_PHOTO_SIZE_PCT),
                float(pd.to_numeric(r.get("Pos_X (%)", DEFAULT_PHOTO_X_PCT), errors="coerce") or DEFAULT_PHOTO_X_PCT),
                float(pd.to_numeric(r.get("Pos_Y (%)", DEFAULT_PHOTO_Y_PCT), errors="coerce") or DEFAULT_PHOTO_Y_PCT),
            ))
        if rows:
            c.executemany(
                """
                INSERT INTO cartes_config ("Carte", "Taille (%)", "Pos_X (%)", "Pos_Y (%)")
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )
    conn.commit()
    conn.close()
    push_db_to_github()


# --- POSITIONS & ÉCHELLES PAR TERRAIN ---
def load_field_positions_df() -> pd.DataFrame:
    empty_df = pd.DataFrame(columns=["field_name", "card_size_pct", "pos_json"])
    try:
        conn = _get_conn()
        df = pd.read_sql_query("SELECT field_name, card_size_pct, pos_json FROM field_positions", conn)
        conn.close()
    except Exception:
        return empty_df
    if df.empty:
        return empty_df
    df["field_name"] = df["field_name"].fillna("").astype(str)
    df["card_size_pct"] = pd.to_numeric(df["card_size_pct"], errors="coerce").fillna(13.5)
    df["pos_json"] = df["pos_json"].fillna("{}").astype(str)
    return df


def save_field_position(field_name: str, card_size_pct: float, pos_dict: dict):
    conn = _get_conn()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO field_positions (field_name, card_size_pct, pos_json)
        VALUES (?, ?, ?)
        ON CONFLICT(field_name) DO UPDATE SET
            card_size_pct = excluded.card_size_pct,
            pos_json = excluded.pos_json
        """,
        (str(field_name).strip(), float(card_size_pct), json.dumps(pos_dict)),
    )
    conn.commit()
    conn.close()
    push_db_to_github()


def delete_field_position(field_name: str):
    conn = _get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM field_positions WHERE field_name = ?", (str(field_name).strip(),))
    conn.commit()
    conn.close()
    push_db_to_github()


# --- HISTORIQUE ---
def load_history_df() -> pd.DataFrame:
    try:
        conn = _get_conn()
        df = pd.read_sql_query("SELECT * FROM history ORDER BY id DESC", conn)
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


def insert_history_match(
    match_id: str,
    now_str: str,
    t1_names: str,
    t1_stats: tuple,
    t2_names: str,
    t2_stats: tuple,
    team1_json: str,
    team2_json: str,
):
    conn = _get_conn()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO history
        (Match_ID, Date, T1_Joueurs, T1_Att, T1_Def, T1_Gk, T1_Col,
         T2_Joueurs, T2_Att, T2_Def, T2_Gk, T2_Col, Team1_JSON, Team2_JSON)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            match_id,
            now_str,
            t1_names,
            int(t1_stats[0]),
            int(t1_stats[1]),
            int(t1_stats[2]),
            int(t1_stats[3]),
            t2_names,
            int(t2_stats[0]),
            int(t2_stats[1]),
            int(t2_stats[2]),
            int(t2_stats[3]),
            team1_json,
            team2_json,
        ),
    )
    conn.commit()
    conn.close()
    push_db_to_github()
