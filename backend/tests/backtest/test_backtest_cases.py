from datetime import date
from pathlib import Path

from offerkavach.backtest.cases import load_cases
from offerkavach.contracts.domain import Outcome

HEADER = "company,outcome,offer_date,told_date,hiring_close_date,aliases,notes\n"


def write(tmp_path, body, header=HEADER):
    path = tmp_path / "cases.csv"
    path.write_text(header + body, encoding="utf-8")
    return path


def test_valid_rows_are_parsed(tmp_path):
    path = write(
        tmp_path,
        "# a comment line\n"
        "Example Grocer Pvt Ltd,Cancelled,2024-09-15,20/06/2025,2025-03-31,ExGrocer; Example G ,x\n"
        "\n"
        "Demo IT Services Ltd,honoured,2024-08-25,,2025-03-31,,\n",
    )
    cases, errors = load_cases(path)
    assert errors == []
    assert [c.company for c in cases] == ["Example Grocer Pvt Ltd", "Demo IT Services Ltd"]
    bad, good = cases
    assert bad.outcome is Outcome.CANCELLED and bad.is_bad
    assert bad.told_date == date(2025, 6, 20)
    assert bad.aliases == ("ExGrocer", "Example G")
    assert bad.names == ("Example Grocer Pvt Ltd", "ExGrocer", "Example G")
    assert good.outcome is Outcome.HONOURED and not good.is_bad and good.told_date is None


def test_row_errors_name_the_line_and_do_not_hide_later_rows(tmp_path):
    path = write(
        tmp_path,
        "A Co,cancelled,2024-09-15,,2025-03-31,,\n"  # line 2: told_date missing
        "B Co,honoured,2024-09-15,2025-01-01,2025-03-31,,\n"  # line 3: told_date on honoured
        "C Co,postponed,2024-09-15,2025-01-01,2025-03-31,,\n"  # line 4: bad outcome
        "D Co,delayed,15-09-2024,2025-01-01,2025-03-31,,\n"  # line 5: bad date
        "E Co,delayed,2024-09-15,2024-09-15,2025-03-31,,\n"  # line 6: told not after offer
        "F Co,honoured,2024-09-15,,2024-09-01,,\n"  # line 7: close before offer
        ",honoured,2024-09-15,,2025-03-31,,\n"  # line 8: no company
        "G Co,honoured,2024-09-15,,2025-03-31,,\n"  # line 9: fine
        "g co,honoured,2024-09-15,,2025-03-31,,\n",  # line 10: duplicate of line 9
    )
    cases, errors = load_cases(path)
    assert [c.company for c in cases] == ["G Co"]
    by_row = {e.row: e.message for e in errors}
    assert set(by_row) == {2, 3, 4, 5, 6, 7, 8, 10}
    assert "told_date is required" in by_row[2]
    assert "must be empty" in by_row[3]
    assert "'postponed'" in by_row[4]
    assert "offer_date" in by_row[5] and "not a date" in by_row[5]
    assert "after offer_date" in by_row[6]
    assert "hiring_close_date" in by_row[7]
    assert "company is empty" in by_row[8]
    assert "row 9" in by_row[10]
    assert str(errors[0]).startswith("row 2: ")


def test_missing_columns_and_empty_files(tmp_path):
    cases, errors = load_cases(write(tmp_path, "A Co,honoured\n", header="company,outcome\n"))
    assert cases == []
    assert "offer_date" in errors[0].message and errors[0].row == 0

    cases, errors = load_cases(write(tmp_path, ""))
    assert cases == [] and "no cases" in errors[0].message

    cases, errors = load_cases(tmp_path / "absent.csv")
    assert cases == [] and "cannot read" in errors[0].message


def test_headers_are_case_insensitive_and_optional_columns_may_be_absent(tmp_path):
    path = write(
        tmp_path,
        "A Co,delayed,2024-09-15,2025-01-01,2025-03-31\n",
        header="Company, Outcome ,OFFER_DATE,told_date,hiring_close_date\n",
    )
    cases, errors = load_cases(path)
    assert errors == [] and cases[0].aliases == () and cases[0].notes == ""


def test_shipped_example_is_valid_balanced_and_uses_placeholder_names():
    import offerkavach.backtest

    path = Path(offerkavach.backtest.__file__).parent / "cases.example.csv"
    cases, errors = load_cases(path)
    assert errors == []
    assert sum(c.is_bad for c in cases) == sum(not c.is_bad for c in cases) == 3
    placeholders = ("example", "sample", "placeholder", "demo", "specimen", "mock")
    assert all(c.company.lower().startswith(placeholders) for c in cases)
    assert "Replace these rows" in path.read_text(encoding="utf-8")
