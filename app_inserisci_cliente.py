
"""
FinancePlus - Inserimento Cliente da Visura/Report PDF
Avvio:
    pip install streamlit pypdf pandas
    streamlit run app_inserisci_cliente.py

OCR opzionale per PDF scansionati:
    pip install pdf2image pytesseract pillow
Richiede anche Tesseract OCR e Poppler installati nel sistema.
"""

from __future__ import annotations

import io
import json
import re
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import streamlit as st
from pypdf import PdfReader


APP_TITLE = "FinancePlus - Inserimento Cliente"
DB_PATH = Path("financeplus_clienti.db")


@dataclass
class Cliente:
    denominazione: str = ""
    partita_iva: str = ""
    sede: str = ""
    comune: str = ""
    provincia: str = ""
    cap: str = ""
    indirizzo: str = ""
    fonte_documento: str = ""
    data_inserimento: str = ""


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS clienti (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                denominazione TEXT NOT NULL,
                partita_iva TEXT,
                sede TEXT,
                comune TEXT,
                provincia TEXT,
                cap TEXT,
                indirizzo TEXT,
                fonte_documento TEXT,
                data_inserimento TEXT NOT NULL
            )
            """
        )
        conn.commit()


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" \n\t,;:-")


def clean_company_name(value: str) -> str:
    value = normalize_space(value)
    value = re.sub(
        r"\b(REPERTORIO|NUMERO REA|CODICE FISCALE|PARTITA IVA|SEDE LEGALE)\b.*$",
        "",
        value,
        flags=re.IGNORECASE,
    )
    return normalize_space(value)


def extract_pdf_text(file_bytes: bytes) -> str:
    """Estrae testo da PDF digitale. Se insufficiente prova OCR, se disponibile."""
    reader = PdfReader(io.BytesIO(file_bytes))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    text = "\n".join(pages).strip()

    if len(re.sub(r"\s+", "", text)) >= 80:
        return text

    # OCR opzionale
    try:
        from pdf2image import convert_from_bytes
        import pytesseract

        images = convert_from_bytes(file_bytes, dpi=250)
        ocr_pages = [pytesseract.image_to_string(img, lang="ita+eng") for img in images]
        ocr_text = "\n".join(ocr_pages).strip()
        return ocr_text or text
    except Exception:
        return text


def find_first(patterns: list[str], text: str, flags: int = re.IGNORECASE | re.MULTILINE) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match:
            return normalize_space(match.group(1))
    return ""


def extract_partita_iva(text: str) -> str:
    patterns = [
        r"(?:PARTITA\s+IVA|P\.?\s*IVA|VAT(?:\s+NUMBER)?)\s*[:\-]?\s*(?:IT\s*)?([0-9]{11})",
        r"(?:CODICE\s+FISCALE\s+E\s+PARTITA\s+IVA)\s*[:\-]?\s*([0-9]{11})",
    ]
    value = find_first(patterns, text)
    if value:
        return value

    # Fallback prudente: numeri di 11 cifre vicini alla parola IVA
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.search(r"\bIVA\b|PARTITA\s+IVA", line, re.IGNORECASE):
            context = " ".join(lines[max(0, i - 1): i + 2])
            match = re.search(r"\b([0-9]{11})\b", context)
            if match:
                return match.group(1)
    return ""


def extract_denominazione(text: str) -> str:
    patterns = [
        r"(?:DENOMINAZIONE|RAGIONE\s+SOCIALE|IMPRESA)\s*[:\-]?\s*([^\n\r]{3,120})",
        r"(?:DATI\s+ANAGRAFICI\s+DELL['’]IMPRESA).*?\n\s*([^\n\r]{3,120})",
        r"(?:VISURA\s+ORDINARIA|VISURA\s+CAMERALE).*?\n\s*([A-Z0-9&'’.\- ]{3,120}(?:S\.?\s*R\.?\s*L\.?|S\.?\s*P\.?\s*A\.?|S\.?\s*A\.?\s*S\.?|S\.?\s*N\.?\s*C\.?))",
    ]
    value = find_first(patterns, text, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
    if value:
        return clean_company_name(value)

    # Fallback: cerca una riga con forma giuridica
    legal_form = re.compile(
        r"\b(S\.?\s*R\.?\s*L\.?|SOCIETA['’]?\s+A\s+RESPONSABILITA['’]?\s+LIMITATA|"
        r"S\.?\s*P\.?\s*A\.?|SOCIETA['’]?\s+PER\s+AZIONI|"
        r"S\.?\s*A\.?\s*S\.?|S\.?\s*N\.?\s*C\.?)\b",
        re.IGNORECASE,
    )
    for line in text.splitlines()[:150]:
        candidate = normalize_space(line)
        if 3 <= len(candidate) <= 140 and legal_form.search(candidate):
            if not re.search(r"FORMA\s+GIURIDICA|TIPO\s+SOCIETA", candidate, re.IGNORECASE):
                return clean_company_name(candidate)
    return ""


def extract_address(text: str) -> dict[str, str]:
    # Cerca blocchi tipici di visure camerali e report aziendali.
    sede_line = find_first(
        [
            r"(?:SEDE\s+LEGALE|INDIRIZZO\s+SEDE|SEDE)\s*[:\-]?\s*([^\n\r]{5,180})",
            r"(?:INDIRIZZO)\s*[:\-]?\s*([^\n\r]{5,180})",
        ],
        text,
    )

    cap = find_first([r"\bCAP\s*[:\-]?\s*([0-9]{5})\b"], text)
    provincia = find_first(
        [
            r"(?:PROVINCIA|PROV\.)\s*[:\-]?\s*([A-Z]{2})\b",
            r"\(([A-Z]{2})\)",
        ],
        text,
    )
    comune = find_first(
        [
            r"(?:COMUNE|CITTA['’])\s*[:\-]?\s*([A-ZÀ-ÖØ-Ý'’ .\-]{2,80})",
            r"\b[0-9]{5}\s+([A-ZÀ-ÖØ-Ý'’ .\-]{2,80})\s+\(?[A-Z]{2}\)?",
        ],
        text,
    )

    indirizzo = sede_line
    if sede_line:
        cap_match = re.search(r"\b([0-9]{5})\b", sede_line)
        if cap_match and not cap:
            cap = cap_match.group(1)

        prov_match = re.search(r"\(([A-Z]{2})\)", sede_line)
        if prov_match and not provincia:
            provincia = prov_match.group(1)

        comune_match = re.search(
            r"\b[0-9]{5}\s+([A-ZÀ-ÖØ-Ý'’ .\-]{2,80}?)(?:\s+\([A-Z]{2}\)|$)",
            sede_line,
            re.IGNORECASE,
        )
        if comune_match and not comune:
            comune = normalize_space(comune_match.group(1))

    full_sede = normalize_space(
        " ".join(part for part in [indirizzo, cap, comune, f"({provincia})" if provincia else ""] if part)
    )

    return {
        "sede": full_sede or sede_line,
        "indirizzo": indirizzo,
        "cap": cap,
        "comune": comune.title() if comune else "",
        "provincia": provincia.upper() if provincia else "",
    }


def parse_document(text: str, filename: str) -> Cliente:
    address = extract_address(text)
    return Cliente(
        denominazione=extract_denominazione(text),
        partita_iva=extract_partita_iva(text),
        sede=address["sede"],
        comune=address["comune"],
        provincia=address["provincia"],
        cap=address["cap"],
        indirizzo=address["indirizzo"],
        fonte_documento=filename,
        data_inserimento=datetime.now().strftime("%d-%m-%Y %H:%M"),
    )


def cliente_exists(partita_iva: str, denominazione: str) -> Optional[tuple]:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        if partita_iva:
            cur.execute("SELECT id, denominazione FROM clienti WHERE partita_iva = ?", (partita_iva,))
            row = cur.fetchone()
            if row:
                return row

        if denominazione:
            cur.execute(
                "SELECT id, denominazione FROM clienti WHERE LOWER(denominazione) = LOWER(?)",
                (denominazione,),
            )
            return cur.fetchone()
    return None


def save_cliente(cliente: Cliente) -> int:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO clienti (
                denominazione, partita_iva, sede, comune, provincia,
                cap, indirizzo, fonte_documento, data_inserimento
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cliente.denominazione,
                cliente.partita_iva,
                cliente.sede,
                cliente.comune,
                cliente.provincia,
                cliente.cap,
                cliente.indirizzo,
                cliente.fonte_documento,
                cliente.data_inserimento,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def main() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🏢", layout="wide")
    init_db()

    st.title("🏢 Inserisci cliente")
    st.caption("Carica una visura camerale o un report PDF per compilare automaticamente PMI, Partita IVA e sede.")

    uploaded_file = st.file_uploader(
        "Visura camerale o report aziendale",
        type=["pdf"],
        accept_multiple_files=False,
    )

    if "cliente_estratto" not in st.session_state:
        st.session_state.cliente_estratto = Cliente()

    if uploaded_file is not None:
        current_key = f"{uploaded_file.name}-{uploaded_file.size}"
        if st.session_state.get("ultimo_file") != current_key:
            with st.spinner("Analisi del documento in corso..."):
                file_bytes = uploaded_file.getvalue()
                text = extract_pdf_text(file_bytes)

                if not text.strip():
                    st.error(
                        "Il PDF non contiene testo leggibile. Installa il supporto OCR "
                        "oppure carica una versione PDF testuale."
                    )
                else:
                    st.session_state.cliente_estratto = parse_document(text, uploaded_file.name)
                    st.session_state.testo_estratto = text
                    st.session_state.ultimo_file = current_key

    cliente = st.session_state.cliente_estratto

    with st.form("cliente_form"):
        col1, col2 = st.columns(2)

        with col1:
            denominazione = st.text_input(
                "PMI - Denominazione aziendale",
                value=cliente.denominazione,
                placeholder="Es. ALFA INDUSTRIA S.R.L.",
            )
            partita_iva = st.text_input(
                "Partita IVA",
                value=cliente.partita_iva,
                placeholder="11 cifre",
                max_chars=11,
            )
            sede = st.text_area(
                "Sede",
                value=cliente.sede,
                placeholder="Indirizzo completo della sede",
                height=100,
            )

        with col2:
            indirizzo = st.text_input("Indirizzo", value=cliente.indirizzo)
            cap = st.text_input("CAP", value=cliente.cap, max_chars=5)
            comune = st.text_input("Comune", value=cliente.comune)
            provincia = st.text_input("Provincia", value=cliente.provincia, max_chars=2)

        save = st.form_submit_button("💾 Salva cliente", use_container_width=True)

    if save:
        final_cliente = Cliente(
            denominazione=normalize_space(denominazione),
            partita_iva=re.sub(r"\D", "", partita_iva),
            sede=normalize_space(sede),
            comune=normalize_space(comune),
            provincia=normalize_space(provincia).upper(),
            cap=re.sub(r"\D", "", cap),
            indirizzo=normalize_space(indirizzo),
            fonte_documento=cliente.fonte_documento,
            data_inserimento=datetime.now().strftime("%d-%m-%Y %H:%M"),
        )

        if not final_cliente.denominazione:
            st.error("Inserire almeno la denominazione aziendale.")
        elif final_cliente.partita_iva and len(final_cliente.partita_iva) != 11:
            st.error("La Partita IVA, se presente, deve contenere 11 cifre.")
        else:
            duplicate = cliente_exists(final_cliente.partita_iva, final_cliente.denominazione)
            if duplicate:
                st.warning(f"Cliente già presente nell'archivio: ID {duplicate[0]} - {duplicate[1]}")
            else:
                record_id = save_cliente(final_cliente)
                st.success(f"Cliente salvato correttamente. ID archivio: {record_id}")

    with st.expander("Mostra testo estratto dal PDF"):
        text_preview = st.session_state.get("testo_estratto", "")
        st.text_area("Testo documento", value=text_preview, height=300, disabled=True)

    with st.expander("Esporta dati estratti in JSON"):
        st.download_button(
            "Scarica JSON cliente",
            data=json.dumps(asdict(cliente), ensure_ascii=False, indent=2),
            file_name="cliente_estratto.json",
            mime="application/json",
        )


if __name__ == "__main__":
    main()
