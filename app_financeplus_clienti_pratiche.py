
from __future__ import annotations

import io
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import streamlit as st
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
)

APP_TITLE = "FinancePlus - Clienti e Pratiche"
DB_PATH = Path("financeplus_clienti_pratiche.db")

PRODOTTI = ["Chiro", "Factoring", "Leasing", "Invoice Trading", "Mutuo"]
GESTORI = ["Paolo", "Sergio", "Zeno", "Nick"]
STATI = ["🟢 Verde", "🟡 Giallo"]


# -----------------------------
# DATABASE
# -----------------------------
def db_connect():
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    with db_connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clienti (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                denominazione TEXT NOT NULL,
                partita_iva TEXT,
                sede TEXT,
                indirizzo TEXT,
                cap TEXT,
                provincia TEXT,
                documento TEXT,
                creato_il TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS collaboratori (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                cognome TEXT NOT NULL,
                creato_il TEXT NOT NULL,
                UNIQUE(nome, cognome)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pratiche (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL,
                prodotto TEXT NOT NULL,
                importo REAL NOT NULL DEFAULT 0,
                istituto TEXT,
                gestore TEXT,
                note TEXT,
                integrazioni TEXT,
                data_integrazione TEXT,
                stato TEXT,
                creato_il TEXT NOT NULL,
                FOREIGN KEY(cliente_id) REFERENCES clienti(id)
            )
        """)
        # Migrazione database: aggiunge collaboratore_id ai database già esistenti.
        columns = [row[1] for row in conn.execute("PRAGMA table_info(clienti)").fetchall()]
        if "collaboratore_id" not in columns:
            conn.execute("ALTER TABLE clienti ADD COLUMN collaboratore_id INTEGER")
        conn.commit()


def list_collaboratori() -> List[Tuple]:
    with db_connect() as conn:
        return conn.execute("""
            SELECT id, nome, cognome
            FROM collaboratori
            ORDER BY cognome, nome
        """).fetchall()


def save_collaboratore(nome: str, cognome: str) -> int:
    nome = clean(nome).title()
    cognome = clean(cognome).title()
    with db_connect() as conn:
        existing = conn.execute("""
            SELECT id FROM collaboratori
            WHERE LOWER(nome)=LOWER(?) AND LOWER(cognome)=LOWER(?)
        """, (nome, cognome)).fetchone()
        if existing:
            return int(existing[0])
        cur = conn.execute("""
            INSERT INTO collaboratori (nome, cognome, creato_il)
            VALUES (?, ?, ?)
        """, (nome, cognome, datetime.now().strftime("%d-%m-%Y %H:%M")))
        conn.commit()
        return int(cur.lastrowid)


def list_clienti() -> List[Tuple]:
    with db_connect() as conn:
        return conn.execute("""
            SELECT c.id, c.denominazione, c.partita_iva, c.sede, c.indirizzo,
                   c.cap, c.provincia, c.collaboratore_id,
                   COALESCE(col.nome || ' ' || col.cognome, '') AS collaboratore
            FROM clienti c
            LEFT JOIN collaboratori col ON col.id = c.collaboratore_id
            ORDER BY c.denominazione
        """).fetchall()


def get_cliente(cliente_id: int) -> Optional[Tuple]:
    with db_connect() as conn:
        return conn.execute("""
            SELECT c.id, c.denominazione, c.partita_iva, c.sede, c.indirizzo,
                   c.cap, c.provincia, c.documento, c.creato_il,
                   c.collaboratore_id,
                   COALESCE(col.nome || ' ' || col.cognome, '') AS collaboratore
            FROM clienti c
            LEFT JOIN collaboratori col ON col.id = c.collaboratore_id
            WHERE c.id = ?
        """, (cliente_id,)).fetchone()


def save_cliente(data: Dict[str, str]) -> int:
    with db_connect() as conn:
        existing = None
        if data["partita_iva"]:
            existing = conn.execute(
                "SELECT id FROM clienti WHERE partita_iva = ?",
                (data["partita_iva"],)
            ).fetchone()
        if not existing:
            existing = conn.execute(
                "SELECT id FROM clienti WHERE LOWER(denominazione) = LOWER(?)",
                (data["denominazione"],)
            ).fetchone()

        if existing:
            conn.execute("""
                UPDATE clienti
                SET denominazione=?, partita_iva=?, sede=?, indirizzo=?, cap=?,
                    provincia=?, documento=?, collaboratore_id=?
                WHERE id=?
            """, (
                data["denominazione"], data["partita_iva"], data["sede"],
                data["indirizzo"], data["cap"], data["provincia"],
                data["documento"], data.get("collaboratore_id"), existing[0]
            ))
            conn.commit()
            return int(existing[0])

        cur = conn.execute("""
            INSERT INTO clienti (
                denominazione, partita_iva, sede, indirizzo,
                cap, provincia, documento, creato_il, collaboratore_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["denominazione"], data["partita_iva"], data["sede"],
            data["indirizzo"], data["cap"], data["provincia"],
            data["documento"], datetime.now().strftime("%d-%m-%Y %H:%M"),
            data.get("collaboratore_id")
        ))
        conn.commit()
        return int(cur.lastrowid)


def save_pratica(
    cliente_id: int, prodotto: str, importo: float, istituto: str,
    gestore: str, note: str, integrazioni: str,
    data_integrazione: date, stato: str
) -> int:
    with db_connect() as conn:
        cur = conn.execute("""
            INSERT INTO pratiche (
                cliente_id, prodotto, importo, istituto, gestore,
                note, integrazioni, data_integrazione, stato, creato_il
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            cliente_id, prodotto, importo, istituto.strip(), gestore,
            note.strip(), integrazioni.strip(),
            data_integrazione.strftime("%d-%m-%Y"),
            stato, datetime.now().strftime("%d-%m-%Y %H:%M")
        ))
        conn.commit()
        return int(cur.lastrowid)


def list_pratiche(cliente_id: Optional[int] = None) -> List[Tuple]:
    query = """
        SELECT
            p.id, c.denominazione, c.partita_iva, c.sede, c.indirizzo,
            p.prodotto, p.importo, p.istituto, p.gestore,
            p.note, p.integrazioni, p.data_integrazione,
            p.stato, p.creato_il, c.id
        FROM pratiche p
        JOIN clienti c ON c.id = p.cliente_id
    """
    params = ()
    if cliente_id is not None:
        query += " WHERE c.id = ?"
        params = (cliente_id,)
    query += " ORDER BY c.denominazione, p.id DESC"

    with db_connect() as conn:
        return conn.execute(query, params).fetchall()


# -----------------------------
# ESTRAZIONE PDF
# -----------------------------
def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" \t\r\n:;,-")


def extract_pdf_text(file_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(file_bytes))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return "\n".join(pages)


def first_match(patterns: List[str], text: str, flags=re.I | re.M) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match:
            return clean(match.group(1))
    return ""


def extract_denominazione(text: str) -> str:
    """
    Priorità:
    1. Campo 'Denominazione:' presente nella sezione costitutiva.
    2. Riga iniziale successiva a 'VISURA ...'.
    3. Intestazioni ripetute con forma giuridica.
    Evita volutamente sezioni come ATTIVITA'.
    """
    value = first_match([
        r"\bDenominazione\s*:\s*([^\n\r]{3,120})",
        r"VISURA\s+(?:ORDINARIA|STORICA)[^\n\r]*\n\s*([^\n\r]{3,120})",
    ], text)
    if value:
        value = re.split(
            r"\b(?:Codice Fiscale|Partita IVA|Dati anagrafici|Data atto)\b",
            value, flags=re.I
        )[0]
        if not re.fullmatch(r"ATTIVIT[AÀ]'?", value, re.I):
            return clean(value)

    legal = re.compile(
        r"\b(?:S\.?\s*R\.?\s*L\.?|S\.?\s*P\.?\s*A\.?|S\.?\s*A\.?\s*S\.?|S\.?\s*N\.?\s*C\.?)\b",
        re.I
    )
    excluded = re.compile(
        r"ATTIVIT[AÀ]|FORMA GIURIDICA|RESPONSABILITA|VISURA|SOCIETA'? DI CAPITALE",
        re.I
    )
    candidates = []
    for line in text.splitlines()[:250]:
        line = clean(line)
        if 4 <= len(line) <= 100 and legal.search(line) and not excluded.search(line):
            score = 0
            if line.upper() == line:
                score += 3
            if len(line.split()) <= 8:
                score += 2
            if re.search(r"S\.?\s*R\.?\s*L\.?\s*$", line, re.I):
                score += 3
            candidates.append((score, line))
    if candidates:
        return sorted(candidates, reverse=True)[0][1]
    return ""


def extract_piva(text: str) -> str:
    return first_match([
        r"\bPartita\s+IVA\s*[:\-]?\s*(?:IT\s*)?([0-9]{11})\b",
        r"\bCodice\s+fiscale\s+e\s+n\.?\s*iscr\.[^\n\r]*\n?\s*([0-9]{11})\b",
    ], text)


def extract_sede_indirizzo(text: str) -> Dict[str, str]:
    """
    Dalla riga:
    Indirizzo Sede legale MILANO (MI) VIA ANDREA COSTA 4 CAP 20131
    produce:
    sede = MILANO
    provincia = MI
    indirizzo = VIA ANDREA COSTA 4
    cap = 20131
    """
    normalized = re.sub(r"\s+", " ", text)

    patterns = [
        r"Indirizzo\s+Sede\s+legale\s+([A-ZÀ-ÖØ-Ý' .-]+?)\s*\(([A-Z]{2})\)\s+(.+?)\s+CAP\s+([0-9]{5})",
        r"\bSede\s+legale\s+([A-ZÀ-ÖØ-Ý' .-]+?)\s*\(([A-Z]{2})\)\s+(.+?)\s+CAP\s+([0-9]{5})",
    ]
    for pattern in patterns:
        m = re.search(pattern, normalized, re.I)
        if m:
            comune = clean(m.group(1)).upper()
            provincia = clean(m.group(2)).upper()
            indirizzo = clean(m.group(3)).upper()
            cap = clean(m.group(4))
            indirizzo = re.sub(r"^(?:LEGALE|SEDE LEGALE)\s+", "", indirizzo, flags=re.I)
            return {
                "sede": comune,
                "provincia": provincia,
                "indirizzo": indirizzo,
                "cap": cap,
            }

    # Struttura su più righe delle visure InfoCamere
    m = re.search(
        r"Indirizzo\s+Sede\s+legale\s+([A-ZÀ-ÖØ-Ý' .-]+?)\s*\(([A-Z]{2})\)\s*"
        r"(?:\n|\s)+([A-Z0-9À-ÖØ-Ý' ./-]+?)\s+CAP\s+([0-9]{5})",
        text, re.I
    )
    if m:
        return {
            "sede": clean(m.group(1)).upper(),
            "provincia": clean(m.group(2)).upper(),
            "indirizzo": clean(m.group(3)).upper(),
            "cap": clean(m.group(4)),
        }

    return {"sede": "", "provincia": "", "indirizzo": "", "cap": ""}


def parse_cliente(text: str, filename: str) -> Dict[str, str]:
    address = extract_sede_indirizzo(text)
    return {
        "denominazione": extract_denominazione(text),
        "partita_iva": extract_piva(text),
        "sede": address["sede"],
        "indirizzo": address["indirizzo"],
        "cap": address["cap"],
        "provincia": address["provincia"],
        "documento": filename,
    }


# -----------------------------
# REPORT PDF
# -----------------------------
def money(value: float) -> str:
    return f"€ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def report_header(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 9)
    canvas.setFillColor(colors.HexColor("#153B5B"))
    canvas.drawString(1.4 * cm, A4[1] - 1.1 * cm, "FinancePlus.tech")
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(A4[0] - 1.4 * cm, 0.8 * cm, f"Pagina {doc.page}")
    canvas.restoreState()


def build_client_report(cliente: Tuple, pratiche: List[Tuple]) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=1.3 * cm, leftMargin=1.3 * cm,
        topMargin=1.6 * cm, bottomMargin=1.4 * cm
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "FPTitle", parent=styles["Title"], alignment=TA_CENTER,
        textColor=colors.HexColor("#153B5B"), fontSize=18, leading=22
    )
    h2 = ParagraphStyle(
        "FPH2", parent=styles["Heading2"],
        textColor=colors.HexColor("#A9693B"), fontSize=12
    )

    story = [
        Paragraph("REPORT PRATICHE CLIENTE", title),
        Spacer(1, 10),
        Paragraph(cliente[1], h2),
    ]

    anag = [
        ["P.IVA", cliente[2] or "-"],
        ["Sede", cliente[3] or "-"],
        ["Indirizzo", " ".join(x for x in [cliente[4], cliente[5], f"({cliente[6]})" if cliente[6] else ""] if x) or "-"],
        ["Collaboratore", cliente[10] or "-"],
    ]
    t = Table(anag, colWidths=[4 * cm, 12 * cm])
    t.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.4, colors.grey),
        ("BACKGROUND", (0,0), (0,-1), colors.HexColor("#DCE8F1")),
        ("FONTNAME", (0,0), (0,-1), "Helvetica-Bold"),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
    ]))
    story += [t, Spacer(1, 14), Paragraph("Pratiche registrate", h2)]

    rows = [["Prodotto", "Importo", "Istituto", "Gestore", "Stato", "Data integrazione"]]
    for p in pratiche:
        rows.append([
            p[5], money(p[6]), p[7] or "-", p[8] or "-",
            p[12] or "-", p[11] or "-"
        ])
    if len(rows) == 1:
        rows.append(["Nessuna pratica", "-", "-", "-", "-", "-"])

    pt = Table(rows, repeatRows=1, colWidths=[3.1*cm, 2.8*cm, 3.5*cm, 2.3*cm, 2.3*cm, 3.2*cm])
    pt.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#153B5B")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 8),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
    ]))
    story.append(pt)

    for p in pratiche:
        story += [
            Spacer(1, 12),
            Paragraph(f"Dettaglio pratica n. {p[0]} – {p[5]}", h2),
            Table([
                ["Importo", money(p[6])],
                ["Istituto", p[7] or "-"],
                ["Gestore", p[8] or "-"],
                ["Note", Paragraph(p[9] or "-", styles["BodyText"])],
                ["Integrazioni", Paragraph(p[10] or "-", styles["BodyText"])],
                ["Data integrazione", p[11] or "-"],
                ["Stato", p[12] or "-"],
            ], colWidths=[4*cm, 12*cm], style=TableStyle([
                ("GRID", (0,0), (-1,-1), 0.3, colors.grey),
                ("BACKGROUND", (0,0), (0,-1), colors.HexColor("#F0F4F7")),
                ("FONTNAME", (0,0), (0,-1), "Helvetica-Bold"),
                ("VALIGN", (0,0), (-1,-1), "TOP"),
            ]))
        ]

    doc.build(story, onFirstPage=report_header, onLaterPages=report_header)
    return buffer.getvalue()


def build_general_report(clienti: List[Tuple], pratiche: List[Tuple]) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        rightMargin=1.1*cm, leftMargin=1.1*cm,
        topMargin=1.4*cm, bottomMargin=1.2*cm
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("REPORT GENERALE CLIENTI E PRATICHE", styles["Title"]),
        Spacer(1, 12),
    ]

    rows = [[
        "Cliente", "P.IVA", "Sede", "Prodotto", "Importo",
        "Istituto", "Gestore", "Stato", "Integrazione"
    ]]
    for p in pratiche:
        rows.append([
            p[1], p[2] or "-", p[3] or "-", p[5],
            money(p[6]), p[7] or "-", p[8] or "-",
            p[12] or "-", p[11] or "-"
        ])

    clienti_con_pratiche = {p[14] for p in pratiche}
    for c in clienti:
        if c[0] not in clienti_con_pratiche:
            rows.append([c[1], c[2] or "-", c[3] or "-", "-", "-", "-", "-", "-", "-"])

    table = Table(
        rows, repeatRows=1,
        colWidths=[4.7*cm, 2.8*cm, 2.8*cm, 2.8*cm, 2.8*cm, 3.5*cm, 2.4*cm, 2.4*cm, 3.0*cm]
    )
    table.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.3, colors.grey),
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#153B5B")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 7.2),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F3F6F8")]),
    ]))
    story.append(table)
    doc.build(story)
    return buffer.getvalue()


# -----------------------------
# INTERFACCIA
# -----------------------------
def require_access_password() -> bool:
    try:
        expected = st.secrets.get("ACCESS_PASSWORD", "")
    except Exception:
        expected = ""
    if not expected:
        return True
    if st.session_state.get("_access_ok"):
        return True
    st.title("Accesso protetto")
    pwd = st.text_input("Password di accesso", type="password")
    if st.button("Entra"):
        if pwd == expected:
            st.session_state["_access_ok"] = True
            st.rerun()
        else:
            st.error("Password errata.")
    return False


def main() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🏢", layout="wide")
    if not require_access_password():
        return
    init_db()

    st.markdown("""
    <style>
    .stApp {background: #F6F8FA;}
    h1, h2, h3 {color:#153B5B;}
    div[data-testid="stMetric"] {background:white; border:1px solid #D9E1E8; padding:12px; border-radius:10px;}
    </style>
    """, unsafe_allow_html=True)

    st.title("🏢 FinancePlus – Clienti e Pratiche")

    page = st.sidebar.radio(
        "Menu",
        ["Inserisci cliente", "Inserisci collaboratore", "Inserisci informazioni", "Anteprima report", "Archivio"]
    )

    if page == "Inserisci cliente":
        st.subheader("Inserisci cliente da visura camerale o report PDF")
        uploaded = st.file_uploader("Carica PDF", type=["pdf"])

        defaults = {
            "denominazione": "", "partita_iva": "", "sede": "",
            "indirizzo": "", "cap": "", "provincia": "", "documento": "", "collaboratore_id": None
        }

        if uploaded:
            key = f"{uploaded.name}-{uploaded.size}"
            if st.session_state.get("doc_key") != key:
                text = extract_pdf_text(uploaded.getvalue())
                parsed = parse_cliente(text, uploaded.name)
                st.session_state["parsed_cliente"] = parsed
                st.session_state["doc_text"] = text
                st.session_state["doc_key"] = key

        data = st.session_state.get("parsed_cliente", defaults)

        with st.form("cliente_form"):
            c1, c2 = st.columns(2)
            with c1:
                denominazione = st.text_input("PMI – Denominazione aziendale", value=data["denominazione"])
                partita_iva = st.text_input("P.IVA", value=data["partita_iva"], max_chars=11)
                sede = st.text_input("SEDE – Solo Comune", value=data["sede"])
            with c2:
                indirizzo = st.text_input("Indirizzo – Strada e civico", value=data["indirizzo"])
                cap = st.text_input("CAP", value=data["cap"], max_chars=5)
                provincia = st.text_input("Provincia", value=data["provincia"], max_chars=2)

            collaboratori = list_collaboratori()
            collab_options = [None] + [c[0] for c in collaboratori]
            collab_labels = {None: "Nessun collaboratore"}
            collab_labels.update({c[0]: f"{c[1]} {c[2]}" for c in collaboratori})
            current_collab = data.get("collaboratore_id")
            default_index = collab_options.index(current_collab) if current_collab in collab_options else 0
            collaboratore_id = st.selectbox(
                "Collaboratore",
                options=collab_options,
                index=default_index,
                format_func=lambda x: collab_labels[x]
            )

            salva = st.form_submit_button("💾 Salva cliente", use_container_width=True)

        if salva:
            if not denominazione.strip():
                st.error("La denominazione aziendale è necessaria.")
            else:
                cid = save_cliente({
                    "denominazione": clean(denominazione).upper(),
                    "partita_iva": re.sub(r"\D", "", partita_iva),
                    "sede": clean(sede).upper(),
                    "indirizzo": clean(indirizzo).upper(),
                    "cap": re.sub(r"\D", "", cap),
                    "provincia": clean(provincia).upper(),
                    "documento": data.get("documento", ""),
                    "collaboratore_id": collaboratore_id,
                })
                st.success(f"Cliente salvato correttamente. ID: {cid}")

        with st.expander("Verifica testo estratto"):
            st.text_area("Testo PDF", st.session_state.get("doc_text", ""), height=260, disabled=True)

    elif page == "Inserisci collaboratore":
        st.subheader("Inserisci collaboratore")
        st.caption("Crea l'anagrafica del collaboratore da associare ai clienti.")

        with st.form("collaboratore_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                nome = st.text_input("Nome")
            with c2:
                cognome = st.text_input("Cognome")
            salva_collab = st.form_submit_button(
                "💾 Salva collaboratore",
                use_container_width=True
            )

        if salva_collab:
            if not nome.strip() or not cognome.strip():
                st.error("Inserire nome e cognome.")
            else:
                cid = save_collaboratore(nome, cognome)
                st.success(f"Collaboratore salvato correttamente. ID: {cid}")

        collaboratori = list_collaboratori()
        if collaboratori:
            st.write("### Collaboratori salvati")
            st.dataframe(
                [{"ID": c[0], "Nome": c[1], "Cognome": c[2]} for c in collaboratori],
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info("Nessun collaboratore salvato.")

    elif page == "Inserisci informazioni":
        st.subheader("Inserisci informazioni pratica")
        clienti = list_clienti()
        if not clienti:
            st.warning("Inserire prima almeno un cliente.")
            return

        labels = {c[0]: f"{c[1]} – P.IVA {c[2] or 'non indicata'}" for c in clienti}
        selected_id = st.selectbox("Seleziona cliente", options=list(labels), format_func=lambda x: labels[x])
        cliente = get_cliente(selected_id)

        st.info(
            f"**PMI:** {cliente[1]}  \n"
            f"**P.IVA:** {cliente[2] or '-'}  \n"
            f"**SEDE:** {cliente[3] or '-'}  \n"
            f"**INDIRIZZO:** {cliente[4] or '-'}  \n"
            f"**COLLABORATORE:** {cliente[10] or '-'}"
        )

        with st.form("pratica_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                prodotto = st.selectbox("PRODOTTO", PRODOTTI)
                importo = st.number_input("IMPORTO (€)", min_value=0.0, step=1000.0, format="%.2f")
                istituto = st.text_input("ISTITUTO – Banca / Fintech / SGR")
                gestore = st.selectbox("GESTORE", GESTORI)
            with c2:
                stato = st.selectbox("STATO", STATI)
                data_integrazione = st.date_input("Data integrazione", value=date.today())
                note = st.text_area("NOTE", height=110)
                integrazioni = st.text_area("INTEGRAZIONI", height=110)

            submit = st.form_submit_button("💾 Salva modulo pratica", use_container_width=True)

        if submit:
            pid = save_pratica(
                selected_id, prodotto, importo, istituto, gestore,
                note, integrazioni, data_integrazione, stato
            )
            st.success(f"Modulo pratica salvato. Numero pratica: {pid}")

        pratiche_cliente = list_pratiche(selected_id)
        st.caption(f"Moduli già presenti per il cliente: {len(pratiche_cliente)}")

    elif page == "Anteprima report":
        st.subheader("Anteprima e download report")
        clienti = list_clienti()
        if not clienti:
            st.warning("Nessun cliente presente.")
            return

        tab1, tab2 = st.tabs(["Report cliente", "Report generale"])

        with tab1:
            labels = {c[0]: f"{c[1]} – {c[2] or 'P.IVA non indicata'}" for c in clienti}
            selected_id = st.selectbox(
                "Seleziona cliente per il report",
                options=list(labels),
                format_func=lambda x: labels[x],
                key="report_cliente"
            )
            cliente = get_cliente(selected_id)
            pratiche = list_pratiche(selected_id)

            st.markdown(f"### {cliente[1]}")
            st.write(f"**P.IVA:** {cliente[2] or '-'}")
            st.write(f"**Sede:** {cliente[3] or '-'}")
            st.write(f"**Indirizzo:** {cliente[4] or '-'}")
            st.write(f"**Collaboratore:** {cliente[10] or '-'}")
            st.write(f"**Pratiche:** {len(pratiche)}")

            for p in pratiche:
                with st.expander(f"Pratica {p[0]} – {p[5]} – {money(p[6])} – {p[12]}"):
                    st.write(f"**Istituto:** {p[7] or '-'}")
                    st.write(f"**Gestore:** {p[8] or '-'}")
                    st.write(f"**Note:** {p[9] or '-'}")
                    st.write(f"**Integrazioni:** {p[10] or '-'}")
                    st.write(f"**Data integrazione:** {p[11] or '-'}")

            pdf = build_client_report(cliente, pratiche)
            safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", cliente[1])
            st.download_button(
                "📄 Scarica report PDF cliente",
                data=pdf,
                file_name=f"Report_{safe_name}.pdf",
                mime="application/pdf",
                use_container_width=True
            )

        with tab2:
            tutte_pratiche = list_pratiche()
            st.metric("Clienti", len(clienti))
            st.metric("Pratiche", len(tutte_pratiche))
            general_pdf = build_general_report(clienti, tutte_pratiche)
            st.download_button(
                "📚 Scarica report generale PDF",
                data=general_pdf,
                file_name="Report_Generale_Clienti_Pratiche.pdf",
                mime="application/pdf",
                use_container_width=True
            )

    elif page == "Archivio":
        st.subheader("Archivio clienti e pratiche")
        clienti = list_clienti()
        pratiche = list_pratiche()

        st.write("### Clienti")
        if clienti:
            st.dataframe(
                [{
                    "ID": c[0], "PMI": c[1], "P.IVA": c[2],
                    "Sede": c[3], "Indirizzo": c[4], "CAP": c[5],
                    "Provincia": c[6], "Collaboratore": c[8]
                } for c in clienti],
                use_container_width=True, hide_index=True
            )
        else:
            st.info("Nessun cliente.")

        st.write("### Pratiche")
        if pratiche:
            st.dataframe(
                [{
                    "ID": p[0], "Cliente": p[1], "Prodotto": p[5],
                    "Importo": p[6], "Istituto": p[7], "Gestore": p[8],
                    "Stato": p[12], "Data integrazione": p[11]
                } for p in pratiche],
                use_container_width=True, hide_index=True
            )
        else:
            st.info("Nessuna pratica.")


if __name__ == "__main__":
    main()
