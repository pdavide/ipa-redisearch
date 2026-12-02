from datetime import datetime, time
from zoneinfo import ZoneInfo

from ipa_indexer import records, sources
from ipa_indexer.__main__ import next_run


def build(fixture_text):
    amm = sources.parse_tsv(fixture_text("amministrazioni.txt"), "amm")
    ou = sources.parse_tsv(fixture_text("ou.txt"), "ou")
    return records.build_documents(amm, ou)


def test_clean_drops_placeholders():
    assert records.clean(" null ") is None
    assert records.clean("da_indicare") is None
    assert records.clean("da_indicare@x.it") is None
    assert records.clean("") is None
    assert records.clean(" Roma ") == "Roma"


def test_clean_collapses_inner_whitespace():
    assert records.clean("AUSINO S.P.A.  SERVIZI   IDRICI") == "AUSINO S.P.A. SERVIZI IDRICI"
    assert records.clean(" Comune\tdi  Roma ") == "Comune di Roma"


def test_pec_type_is_case_insensitive_and_any_slot():
    assert records.first_pec({"mail1": "a@pec.it", "tipo_mail1": "Pec"}) == "a@pec.it"
    row = {
        "mail1": "x@y.it",
        "tipo_mail1": "Altro",
        "mail2": "null",
        "tipo_mail2": "null",
        "mail3": "z@pec.it",
        "tipo_mail3": "PEC",
    }
    assert records.first_pec(row) == "z@pec.it"
    assert records.first_pec({"mail1": "null", "tipo_mail1": "Pec"}) is None


def test_parse_skips_malformed_lines_and_keeps_literal_quotes(fixture_text):
    rows = list(sources.parse_tsv(fixture_text("amministrazioni.txt"), "amm"))
    assert [r["cod_amm"] for r in rows] == ["c_x001", "c_x002", "x_scuola"]
    assert rows[0]["des_amm"] == 'Comune di Prova "Alta"'


def test_documents(fixture_text):
    docs = build(fixture_text)
    assert set(docs) == {"c_x001", "c_x002", "x_scuola"}  # c_ghost has no administration

    assert docs["c_x001"] == {
        "ipa_code": "c_x001",
        "name": 'Comune di Prova "Alta"',
        "site": "www.comune.prova.it",
        "pec": "protocollo@pec.comune.prova.it",
        "city": "Prova",
        "county": "RM",
        "region": "Lazio",
        "type": "Comuni e loro Consorzi e Associazioni",
        "rtd_name": "Mario Rossi",
        "rtd_mail": "rtd@comune.prova.it",
        "rtd_pec": "rtd@pec.comune.prova.it",
    }
    # placeholder RTD and "null" site are not indexed; PEC found in mail3
    assert docs["c_x002"]["pec"] == "esempio@legalmail.it"
    assert not {"site", "rtd_name", "rtd_mail", "rtd_pec"} & docs["c_x002"].keys()
    # only the digital transition office feeds the rtd_* fields
    assert "rtd_name" not in docs["x_scuola"]


def test_next_run_is_daily_in_local_time():
    rome = ZoneInfo("Europe/Rome")
    at = time(6, 0)
    assert next_run(datetime(2026, 3, 1, 5, 0, tzinfo=rome), at, rome) == datetime(
        2026, 3, 1, 6, 0, tzinfo=rome
    )
    assert next_run(datetime(2026, 3, 1, 6, 0, tzinfo=rome), at, rome) == datetime(
        2026, 3, 2, 6, 0, tzinfo=rome
    )
    # across the DST switch (29 March 2026) it is still 06:00 local time
    nxt = next_run(datetime(2026, 3, 28, 7, 0, tzinfo=rome), at, rome)
    assert (nxt.hour, nxt.utcoffset().total_seconds()) == (6, 7200)
