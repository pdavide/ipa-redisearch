"""Turning IndicePA rows into IPAIndex documents."""

from __future__ import annotations

from collections.abc import Iterable

RTD_OFFICE_CODE = "Ufficio_Transizione_Digitale"

# Placeholders IndicePA uses instead of empty values.
_MISSING = {"null", "da_indicare", "da_indicare@x.it"}


def clean(value: str | None) -> str | None:
    """Trims, collapses runs of whitespace to one space, and maps placeholders to None."""
    if value is None:
        return None
    value = " ".join(value.split())
    if not value or value.lower() in _MISSING:
        return None
    return value


def first_pec(row: dict[str, str]) -> str | None:
    """First address whose type is PEC (IndicePA writes it as `Pec`)."""
    index = 1
    while f"mail{index}" in row:
        kind = clean(row.get(f"tipo_mail{index}"))
        address = clean(row[f"mail{index}"])
        if address and kind and kind.lower() == "pec":
            return address
        index += 1
    return None


def _drop_empty(document: dict[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in document.items() if value}


def amm_document(row: dict[str, str]) -> dict[str, str]:
    return _drop_empty(
        {
            "ipa_code": clean(row["cod_amm"]),
            "name": clean(row["des_amm"]),
            "site": clean(row.get("sito_istituzionale")),
            "pec": first_pec(row),
            "city": clean(row.get("Comune")),
            "county": clean(row.get("Provincia")),
            "region": clean(row.get("Regione")),
            "type": clean(row.get("tipologia_istat")),
        }
    )


def rtd_fields(row: dict[str, str]) -> dict[str, str]:
    name = " ".join(
        part for part in (clean(row.get("nome_resp")), clean(row.get("cogn_resp"))) if part
    )
    return _drop_empty(
        {
            "rtd_name": name,
            "rtd_mail": clean(row.get("mail_resp")),
            "rtd_pec": first_pec(row),
        }
    )


def build_documents(
    amm_rows: Iterable[dict[str, str]], ou_rows: Iterable[dict[str, str]]
) -> dict[str, dict[str, str]]:
    """Returns {cod_amm: document}. RTD data is merged only into known administrations."""
    documents: dict[str, dict[str, str]] = {}
    for row in amm_rows:
        document = amm_document(row)
        if "ipa_code" in document:
            documents[document["ipa_code"]] = document

    for row in ou_rows:
        if row.get("cod_ou") != RTD_OFFICE_CODE:
            continue
        document = documents.get(clean(row.get("cod_amm")) or "")
        if document is not None:
            document.update(rtd_fields(row))

    return documents
