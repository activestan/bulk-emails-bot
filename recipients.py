"""Extract email addresses from pasted text or uploaded files (.txt / .csv / .xlsx)."""
from __future__ import annotations

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _dedupe(emails) -> list[str]:
    out, seen = [], set()
    for e in emails:
        e = e.strip().lower()
        if e and e not in seen:
            seen.add(e)
            out.append(e)
    return out


# ─────────────────── pasted text ───────────────────
def from_text(raw: str) -> list[str]:
    """Find every email in free-form text (commas, spaces, newlines, semicolons, junk all fine)."""
    return _dedupe(EMAIL_RE.findall(raw or ""))


# ─────────────────── .txt file ───────────────────
def from_txt_bytes(data: bytes) -> list[str]:
    return from_text(data.decode("utf-8", errors="ignore"))


# ─────────────────── .csv file ───────────────────
def from_csv_bytes(data: bytes) -> list[str]:
    """
    Smart-ish CSV parser:
      • if there's an 'email' (or 'e-mail'/'mail') column, use that
      • otherwise pull every email-looking token from every cell
    """
    text = data.decode("utf-8-sig", errors="ignore")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return []

    header = [c.strip().lower() for c in rows[0]]
    email_col = next(
        (i for i, h in enumerate(header) if h in ("email", "e-mail", "mail", "email address")),
        None,
    )

    collected: list[str] = []
    if email_col is not None:
        for r in rows[1:]:
            if email_col < len(r):
                collected.extend(EMAIL_RE.findall(r[email_col]))
        # also scan rest of file in case some rows are messy
        for r in rows[1:]:
            for cell in r:
                collected.extend(EMAIL_RE.findall(cell))
    else:
        for r in rows:
            for cell in r:
                collected.extend(EMAIL_RE.findall(cell))
    return _dedupe(collected)


# ─────────────────── .xlsx file (no extra deps) ───────────────────
def from_xlsx_bytes(data: bytes) -> list[str]:
    """
    Read an .xlsx without openpyxl: an xlsx is just a zip of XMLs.
    We pull every <t>…</t> shared-string and every inline <t> in sheets,
    then regex-scan for emails. Good enough for contact lists.
    """
    collected: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()

            # shared strings
            if "xl/sharedStrings.xml" in names:
                with z.open("xl/sharedStrings.xml") as f:
                    tree = ET.parse(f)
                    for t in tree.iter():
                        if t.tag.endswith("}t") and t.text:
                            collected.extend(EMAIL_RE.findall(t.text))

            # any inline text in sheets
            for n in names:
                if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"):
                    with z.open(n) as f:
                        tree = ET.parse(f)
                        for t in tree.iter():
                            if t.tag.endswith("}t") and t.text:
                                collected.extend(EMAIL_RE.findall(t.text))
    except Exception:
        return []
    return _dedupe(collected)


# ─────────────────── dispatcher ───────────────────
def from_file(filename: str, data: bytes) -> list[str]:
    name = (filename or "").lower()
    if name.endswith(".csv"):
        return from_csv_bytes(data)
    if name.endswith(".xlsx"):
        return from_xlsx_bytes(data)
    if name.endswith(".txt") or name.endswith(".tsv") or name.endswith(".list"):
        return from_txt_bytes(data)
    # fallback: try as plain text — handles random extensions
    return from_txt_bytes(data)
