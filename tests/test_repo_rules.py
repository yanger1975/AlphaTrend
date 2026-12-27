"""驗證專案工作流與檔案格式規範（CRLF、UTF-8 無 BOM、無行尾空白）。"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_workflow_is_dispatch_only_with_pages_deploy_job():
    wf_path = ROOT / ".github" / "workflows" / "daily_alphatrend_signals.yml"
    assert wf_path.exists(), f"找不到工作流檔案: {wf_path}"

    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    triggers = wf.get("on") or wf.get(True)
    assert "workflow_dispatch" in triggers
    assert "schedule" not in triggers
    assert "dry_run" in triggers["workflow_dispatch"]["inputs"]

    deploy = wf["jobs"]["deploy"]
    needs = [deploy["needs"]] if isinstance(deploy["needs"], str) else deploy["needs"]
    assert deploy["environment"]["name"] == "github-pages"
    assert "scan" in needs
    assert "dry_run" in deploy["if"]
    assert "needs.scan.outputs.has_site" in deploy["if"]
    assert "hashFiles" not in deploy["if"]

    for job_name, job in wf["jobs"].items():
        steps = job.get("steps", [])
        uses_configure = any("actions/configure-pages" in str(s.get("uses", "")) for s in steps)
        if uses_configure:
            perms = job.get("permissions") or wf.get("permissions") or {}
            assert perms.get("pages") == "write", f"job {job_name} 呼叫 configure-pages 但缺少 pages: write"


def test_text_files_are_crlf_utf8_no_bom_no_trailing_whitespace():
    exts = {".py", ".md", ".html", ".yml", ".json", ".ini", ".txt", ".pine"}
    names = {".gitignore", ".gitattributes"}
    excluded = {".git", "site", "data", "__pycache__", ".pytest_cache", ".superpowers"}

    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        if set(p.parts) & excluded:
            continue
        if p.suffix not in exts and p.name not in names:
            continue

        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"含 UTF-8 BOM: {p}"
        raw.decode("utf-8")
        assert b"\n" not in raw.replace(b"\r\n", b""), f"非 Windows CRLF: {p}"
        for idx, line in enumerate(raw.split(b"\n"), start=1):
            stripped_cr = line.rstrip(b"\r")
            assert not stripped_cr.endswith((b" ", b"\t")), f"行尾空白: {p}:{idx}"
