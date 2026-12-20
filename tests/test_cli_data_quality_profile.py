import json

import pandas as pd

from spa.cli import main


def test_quality_profile_cli_reports_bounds_and_findings(tmp_path, capsys):
    path = tmp_path / "metrics.csv"
    pd.DataFrame({"amount": [10, 12, 14, 16, 1000]}).to_csv(path, index=False)

    status = main(
        [
            "quality",
            "profile",
            "--csv",
            str(path),
            "--column",
            "amount",
            "--minimum",
            "0",
            "--maximum",
            "100",
            "--json",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert status == 1
    assert report["status"] == "fail"
    assert report["value"]["above_maximum"] == 1
    assert any(row["reason"] == "outside bounds" for row in report["findings"])


def test_quality_profile_cli_warns_on_outlier_but_returns_success(tmp_path, capsys):
    path = tmp_path / "metrics.csv"
    pd.DataFrame({"amount": [10, 11, 12, 13, 14, 100]}).to_csv(path, index=False)

    status = main(["quality", "profile", "--csv", str(path), "--column", "amount", "--json"])

    report = json.loads(capsys.readouterr().out)
    assert status == 0
    assert report["status"] == "warn"
    assert report["value"]["outliers"] == 1


def test_quality_profile_cli_rejects_duplicate_csv_headers(tmp_path):
    path = tmp_path / "duplicate.csv"
    path.write_text("amount,amount\n1,2\n", encoding="utf-8")

    assert main(["quality", "profile", "--csv", str(path), "--column", "amount"]) == 1

