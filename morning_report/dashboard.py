from __future__ import annotations

import hashlib
import secrets
import webbrowser
from datetime import UTC, datetime
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from .storage import atomic_write_json, atomic_write_text, read_json


MAX_FORM_BYTES = 16_384


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _report_path(data_dir: Path, report_name: str) -> Path:
    reports_dir = (data_dir / "reports").resolve()
    if not report_name or Path(report_name).name != report_name or not report_name.lower().endswith(".md"):
        raise ValueError("Invalid report name")
    for listed_path in reports_dir.glob("*.md"):
        if listed_path.name != report_name:
            continue
        candidate = listed_path.resolve()
        if candidate.parent == reports_dir and candidate.is_file():
            return candidate
    raise ValueError("Report does not exist")


def _review_path(data_dir: Path) -> Path:
    return data_dir / "review_status.json"


def _review_records(data_dir: Path) -> dict[str, dict[str, Any]]:
    raw = read_json(_review_path(data_dir), {})
    if not isinstance(raw, dict):
        return {}
    reports = raw.get("reports", {})
    return reports if isinstance(reports, dict) else {}


def _save_review_records(data_dir: Path, records: dict[str, dict[str, Any]]) -> None:
    atomic_write_json(_review_path(data_dir), {"schema_version": 1, "reports": records})


def latest_report(data_dir: Path) -> Path | None:
    reports_dir = data_dir / "reports"
    if not reports_dir.exists():
        return None
    reports = [path for path in reports_dir.glob("*.md") if path.is_file()]
    return max(reports, key=lambda path: path.stat().st_mtime) if reports else None


def approve_report(data_dir: Path, report_name: str) -> dict[str, Any]:
    report_path = _report_path(data_dir, report_name)
    content = report_path.read_text(encoding="utf-8")
    records = _review_records(data_dir)
    records[report_name] = {
        "status": "approved",
        "approved_at": _now(),
        "sha256": _digest(content),
    }
    _save_review_records(data_dir, records)
    return records[report_name]


def export_report(data_dir: Path, report_name: str) -> Path:
    report_path = _report_path(data_dir, report_name)
    content = report_path.read_text(encoding="utf-8")
    records = _review_records(data_dir)
    record = records.get(report_name, {})
    if record.get("status") not in {"approved", "exported"}:
        raise ValueError("Approve the report before exporting it")
    if record.get("sha256") != _digest(content):
        raise ValueError("The report changed after approval; review and approve it again")

    export_path = data_dir / "exports" / f"{report_path.stem}_approved.md"
    atomic_write_text(export_path, content)
    record.update({
        "status": "exported",
        "exported_at": _now(),
        "export_name": export_path.name,
    })
    records[report_name] = record
    _save_review_records(data_dir, records)
    return export_path


def _latest_material_count(data_dir: Path) -> int:
    snapshots = sorted((data_dir / "snapshots").glob("materials_*.json"), reverse=True)
    if not snapshots:
        return 0
    raw = read_json(snapshots[0], [])
    return len(raw) if isinstance(raw, list) else 0


def dashboard_snapshot(data_dir: Path, profile: dict[str, Any]) -> dict[str, Any]:
    report_path = latest_report(data_dir)
    records = _review_records(data_dir)
    review = records.get(report_path.name, {}) if report_path else {}
    source_health = read_json(data_dir / "source_health.json", {})
    configured_sources = {
        str(source.get("name"))
        for source in profile.get("sources", [])
        if isinstance(source, dict) and source.get("name")
    }
    health_values = [
        source_health[name]
        for name in configured_sources
        if isinstance(source_health, dict) and name in source_health
    ]
    healthy_sources = sum(
        1 for item in health_values
        if isinstance(item, dict) and item.get("ok") and int(item.get("item_count", 0)) > 0
    )
    last_run = read_json(data_dir / "last_run_status.json", {})
    reports_dir = data_dir / "reports"
    report_count = len(list(reports_dir.glob("*.md"))) if reports_dir.exists() else 0

    return {
        "profile_name": str(profile.get("display_name", profile.get("id", "行业"))),
        "report_name": report_path.name if report_path else "",
        "report_content": report_path.read_text(encoding="utf-8") if report_path else "",
        "report_count": report_count,
        "material_count": _latest_material_count(data_dir),
        "healthy_sources": healthy_sources,
        "total_sources": len(configured_sources),
        "last_run_state": last_run.get("state", "unknown") if isinstance(last_run, dict) else "unknown",
        "review_status": review.get("status", "draft"),
        "export_name": review.get("export_name", ""),
    }


def render_dashboard(data_dir: Path, profile: dict[str, Any], token: str, notice: str = "") -> str:
    state = dashboard_snapshot(data_dir, profile)
    status_labels = {"draft": "待审核", "approved": "已批准", "exported": "已导出"}
    status = status_labels.get(state["review_status"], "待审核")
    report_name = escape(state["report_name"])
    hidden = f'<input type="hidden" name="token" value="{escape(token, quote=True)}">'
    report_input = f'<input type="hidden" name="report" value="{escape(state["report_name"], quote=True)}">'

    if not state["report_name"]:
        actions = '<p class="empty">还没有晨报草稿。先运行 <code>python -m morning_report run</code>。</p>'
        preview = ""
    elif state["review_status"] == "draft":
        actions = (
            '<form method="post" action="/approve">'
            f"{hidden}{report_input}"
            '<button class="primary" type="submit">我已审核，批准此草稿</button>'
            "</form>"
        )
        preview = f'<pre class="report">{escape(state["report_content"])}</pre>'
    else:
        actions = (
            '<form method="post" action="/export">'
            f"{hidden}{report_input}"
            '<button class="primary" type="submit">导出已批准版本</button>'
            "</form>"
        )
        preview = f'<pre class="report">{escape(state["report_content"])}</pre>'

    exported = ""
    if state["export_name"]:
        exported = f'<p class="exported">已保存到本机：<code>data/exports/{escape(state["export_name"])}</code></p>'

    notice_html = f'<div class="notice">{escape(notice)}</div>' if notice else ""
    healthy = f'{state["healthy_sources"]}/{state["total_sources"]}'
    title = escape(state["profile_name"])
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{title}晨报工作台</title>
  <style>
    :root {{ color-scheme: light; --ink:#17211d; --muted:#69736e; --paper:#f6f4ed;
      --card:#fffdf8; --line:#dedbd1; --green:#0f6b4f; --soft:#e6f0eb; --amber:#a86816; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; color:var(--ink); background:var(--paper);
      font-family:Inter,"Segoe UI","Microsoft YaHei",sans-serif; }}
    main {{ width:min(1120px,calc(100% - 32px)); margin:36px auto 80px; }}
    header {{ display:flex; justify-content:space-between; gap:24px; align-items:flex-end; margin-bottom:24px; }}
    h1 {{ margin:0; font-family:Georgia,"Noto Serif SC",serif; font-size:clamp(30px,5vw,54px); }}
    .kicker {{ color:var(--green); font-size:13px; font-weight:700; letter-spacing:.16em; text-transform:uppercase; }}
    .privacy {{ padding:10px 14px; border:1px solid #b9d3c7; border-radius:999px; background:var(--soft); color:var(--green); }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:20px; }}
    .metric,.panel {{ border:1px solid var(--line); background:var(--card); border-radius:16px; box-shadow:0 8px 26px rgba(25,38,32,.05); }}
    .metric {{ padding:18px; }}
    .metric strong {{ display:block; font-size:28px; margin-top:8px; }}
    .metric span {{ color:var(--muted); font-size:13px; }}
    .panel {{ padding:24px; }}
    .toolbar {{ display:flex; justify-content:space-between; gap:20px; align-items:center; margin-bottom:18px; }}
    .status {{ color:var(--amber); background:#fff3dc; border-radius:999px; padding:7px 11px; font-weight:700; }}
    button {{ border:0; border-radius:10px; padding:12px 18px; font:inherit; font-weight:700; cursor:pointer; }}
    button.primary {{ color:white; background:var(--green); }}
    .report {{ overflow:auto; max-height:68vh; margin:0; padding:22px; border-radius:12px; background:#f1efe8;
      border:1px solid var(--line); white-space:pre-wrap; line-height:1.72; font-family:"Microsoft YaHei",sans-serif; }}
    .notice,.exported {{ padding:12px 15px; border-radius:10px; background:var(--soft); color:var(--green); }}
    .notice {{ margin-bottom:16px; }}
    .empty {{ color:var(--muted); }}
    footer {{ color:var(--muted); margin-top:18px; font-size:13px; }}
    @media (max-width:760px) {{
      header,.toolbar {{ align-items:flex-start; flex-direction:column; }}
      .metrics {{ grid-template-columns:repeat(2,1fr); }}
    }}
  </style>
</head>
<body>
<main>
  <header>
    <div><div class="kicker">Local-first intelligence</div><h1>{title}晨报工作台</h1></div>
    <div class="privacy">仅保存在这台电脑</div>
  </header>
  <section class="metrics">
    <div class="metric"><span>候选素材</span><strong>{state["material_count"]}</strong></div>
    <div class="metric"><span>健康信源</span><strong>{healthy}</strong></div>
    <div class="metric"><span>本地晨报</span><strong>{state["report_count"]}</strong></div>
    <div class="metric"><span>当前状态</span><strong>{status}</strong></div>
  </section>
  {notice_html}
  <section class="panel">
    <div class="toolbar">
      <div><div class="kicker">Latest draft</div><h2>{report_name or "等待生成"}</h2></div>
      {actions}
    </div>
    {exported}
    {preview}
  </section>
  <footer>批准只是本地审核记录；导出只是复制到本机文件夹。系统不会自动发送或发布内容。</footer>
</main>
</body>
</html>"""


class _DashboardServer(ThreadingHTTPServer):
    data_dir: Path
    profile: dict[str, Any]
    token: str


class _DashboardHandler(BaseHTTPRequestHandler):
    server: _DashboardServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_html(self, content: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        payload = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _authorized(self, values: dict[str, list[str]]) -> bool:
        supplied = values.get("token", [""])[0]
        return bool(supplied) and secrets.compare_digest(supplied, self.server.token)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        values = parse_qs(parsed.query)
        if parsed.path != "/" or not self._authorized(values):
            self._send_html("<h1>Forbidden</h1>", HTTPStatus.FORBIDDEN)
            return
        notice_codes = {
            "approved": "草稿已在本机标记为批准。",
            "exported": "已导出批准版本；没有发送到外部平台。",
        }
        notice = notice_codes.get(values.get("notice", [""])[0], "")
        self._send_html(render_dashboard(
            self.server.data_dir,
            self.server.profile,
            self.server.token,
            notice,
        ))

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_FORM_BYTES:
            self._send_html("<h1>Bad request</h1>", HTTPStatus.BAD_REQUEST)
            return
        values = parse_qs(self.rfile.read(length).decode("utf-8", errors="strict"))
        if not self._authorized(values):
            self._send_html("<h1>Forbidden</h1>", HTTPStatus.FORBIDDEN)
            return
        report_name = values.get("report", [""])[0]
        try:
            if parsed.path == "/approve":
                approve_report(self.server.data_dir, report_name)
                notice = "approved"
            elif parsed.path == "/export":
                export_report(self.server.data_dir, report_name)
                notice = "exported"
            else:
                self._send_html("<h1>Not found</h1>", HTTPStatus.NOT_FOUND)
                return
        except (OSError, UnicodeError, ValueError):
            self._send_html("<h1>Action rejected</h1>", HTTPStatus.BAD_REQUEST)
            return
        query = urlencode({"token": self.server.token, "notice": notice})
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", f"/?{query}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()


def create_dashboard_server(
    data_dir: Path,
    profile: dict[str, Any],
    port: int = 0,
) -> tuple[_DashboardServer, str]:
    if port < 0 or port > 65_535:
        raise ValueError("Port must be between 0 and 65535")
    server = _DashboardServer(("127.0.0.1", port), _DashboardHandler)
    server.data_dir = data_dir
    server.profile = profile
    server.token = secrets.token_urlsafe(24)
    host, selected_port = server.server_address
    url = f"http://{host}:{selected_port}/?{urlencode({'token': server.token})}"
    return server, url


def serve_dashboard(
    data_dir: Path,
    profile: dict[str, Any],
    port: int = 0,
    open_browser: bool = True,
) -> None:
    server, private_url = create_dashboard_server(data_dir, profile, port)
    host, selected_port = server.server_address
    print(f"Local dashboard: http://{host}:{selected_port}")
    print("All report and review data remains on this computer. Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(private_url)
    else:
        print(f"Private session URL: {private_url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
