"""測試主執行入口 scripts/run_daily_signals.py。"""

import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest
import requests

import scripts.run_daily_signals as runner
import src.alphatrend.notifier as notifier

ROOT = Path(__file__).resolve().parents[1]
CFG = str(ROOT / "config" / "portfolio.json")


def _synthetic_ohlcv(base: float = 100.0, n: int = 80) -> pd.DataFrame:
    idx = pd.bdate_range("2025-10-01", periods=n)
    closes = pd.Series([base + i * 0.4 for i in range(n)], index=idx, dtype=float)
    opens = closes.shift(1).fillna(closes.iloc[0])
    return pd.DataFrame(
        {
            "Open": opens,
            "High": closes + 1.0,
            "Low": closes - 1.0,
            "Close": closes,
            "Volume": 1_000_000.0,
        },
        index=idx,
    )


def _mock_fetcher(fail_symbol=None):
    def _fetch(symbol: str, lookback_days: int = 1825, end_date=None, cache_dir=None, force_refresh=False) -> pd.DataFrame:
        if fail_symbol and symbol == fail_symbol:
            raise ValueError(f"模擬抓取失敗: {symbol}")
        bases = {"QLD": 90.0, "QQQ": 480.0, "GLD": 260.0, "DIVB": 55.0, "IEF": 94.0, "BOXX": 110.0}
        return _synthetic_ohlcv(bases.get(symbol, 100.0))

    return _fetch


def test_dry_run_writes_site_prints_preview_and_never_posts(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "fetch_adjusted_ohlcv", _mock_fetcher())
    monkeypatch.setattr(notifier.requests, "post", lambda *a, **k: pytest.fail("dry-run 不應呼叫 HTTP"))

    code = runner.main(["--config", CFG, "--output-dir", str(tmp_path), "--dry-run"])
    assert code == 0
    assert (tmp_path / "index.html").exists()
    assert (tmp_path / "latest_signals.json").exists()
    assert "AlphaTrend" in capsys.readouterr().out


def test_telegram_failure_still_writes_site_and_returns_2(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(runner, "fetch_adjusted_ohlcv", _mock_fetcher())
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake_token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123456")

    def fake_timeout(*args, **kwargs):
        raise requests.Timeout("timeout")

    monkeypatch.setattr(notifier.requests, "post", fake_timeout)

    code = runner.main(["--config", CFG, "--output-dir", str(tmp_path)])
    assert code == 2
    assert (tmp_path / "index.html").exists()


def test_fetch_failure_of_signal_symbol_returns_1_without_site(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(runner, "fetch_adjusted_ohlcv", _mock_fetcher(fail_symbol="QQQ"))

    code = runner.main(["--config", CFG, "--output-dir", str(tmp_path)])
    assert code == 1
    assert not (tmp_path / "index.html").exists()


def test_cash_symbol_fetch_failure_degrades_to_na(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "fetch_adjusted_ohlcv", _mock_fetcher(fail_symbol="BOXX"))

    code = runner.main(["--config", CFG, "--output-dir", str(tmp_path), "--dry-run"])
    assert code == 0
    assert (tmp_path / "index.html").exists()
    assert "BOXX N/A" in capsys.readouterr().out


def test_dry_run_handles_cp950_stdout_without_unicode_error(tmp_path: Path, monkeypatch):
    import io

    monkeypatch.setattr(runner, "fetch_adjusted_ohlcv", _mock_fetcher())
    buf = io.BytesIO()
    cp950_out = io.TextIOWrapper(buf, encoding="cp950", errors="strict")
    monkeypatch.setattr(sys, "stdout", cp950_out)

    code = runner.main(["--config", CFG, "--output-dir", str(tmp_path), "--dry-run"])
    cp950_out.flush()
    assert code == 0


def test_script_runs_as_subprocess_with_pythonpath():
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_daily_signals.py"), "--help"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
