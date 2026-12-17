from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path, PureWindowsPath
import re
from tempfile import NamedTemporaryFile
from traceback import format_exception
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from engine import encode_image


LOG_DIRECTORY = Path(__file__).resolve().parent / "运行记录"
_REPORTS_FOLDER = "错误报告"
_METADATA_FILE = "error.json"
_LOG_FILE = "运行日志.log"
_SCREENSHOT_FILE = "报错截图.png"
_LEGACY_LOG = re.compile(r"run-(\d{8}-\d{6}-\d{6})\.log")
_LEGACY_SCREENSHOT = re.compile(r"failure-\d{8}-\d{6}-\d{6}\.png")
_LEGACY_FAILURE = re.compile(r"^\d{2}:\d{2}:\d{2}  停止前截图：(.+)$", re.MULTILINE)
_LEGACY_START = re.compile(r"^\d{2}:\d{2}:\d{2}  开始 (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class ErrorReport:
    id: str
    created_at: str
    task: str
    step: str
    message: str
    log_path: Path
    screenshot_path: Path | None
    directory: Path


def _metadata(report: ErrorReport) -> str:
    return json.dumps({"id": report.id, "created_at": report.created_at, "task": report.task, "step": report.step,
                       "message": report.message, "has_screenshot": report.screenshot_path is not None},
                      ensure_ascii=True, indent=2) + "\n"


def log_line(message: str) -> str:
    return f"{datetime.now():%H:%M:%S}  {message}"


def save_run_log(lines, *, directory=LOG_DIRECTORY) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"run-{datetime.now():%Y%m%d-%H%M%S-%f}-{uuid4().hex[:8]}.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="backslashreplace")
    return path


def save_error_report(error: Exception, *, task: str = "", step: str = "", lines=(),
                      frame=None, directory=LOG_DIRECTORY) -> ErrorReport:
    now = datetime.now()
    report_id = f"{now:%Y%m%d-%H%M%S-%f}-{uuid4().hex}"
    folder = directory / _REPORTS_FOLDER / report_id
    folder.mkdir(parents=True)
    log_path = folder / _LOG_FILE
    screenshot_path = None
    message = str(error) or type(error).__name__
    created_at = f"{now:%Y-%m-%d %H:%M:%S}"
    log = [f"报错时间  {created_at}", f"任务  {task or '—'}", f"步骤  {step or '—'}", "", *lines,
           log_line(f"运行中断：{message}")]
    if frame is None:
        log.append(log_line("报错前没有可保存的游戏截图。"))
    else:
        try:
            encode_image(folder / _SCREENSHOT_FILE, frame)
            screenshot_path = folder / _SCREENSHOT_FILE
        except Exception as screenshot_error:
            log.append(log_line(f"无法保存报错截图：{screenshot_error}"))
    log.extend(("", "异常详情", "".join(format_exception(error)).rstrip()))
    log_path.write_text("\n".join(log) + "\n", encoding="utf-8", errors="backslashreplace")
    report = ErrorReport(report_id, created_at, task, step, message, log_path, screenshot_path, folder)
    pending = folder / "error.json.tmp"
    pending.write_text(_metadata(report), encoding="utf-8")
    pending.replace(folder / _METADATA_FILE)
    return report


def _legacy_reports(directory):
    for log_path in directory.glob("run-*.log"):
        name = _LEGACY_LOG.fullmatch(log_path.name)
        if name is None:
            continue
        stamp = name.group(1)
        try:
            created_at = f"{datetime.strptime(stamp, '%Y%m%d-%H%M%S-%f'):%Y-%m-%d %H:%M:%S}"
            log = log_path.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue
        failure = _LEGACY_FAILURE.search(log)
        if failure is None:
            continue
        filename = PureWindowsPath(failure.group(1)).name
        screenshot_path = directory / filename if _LEGACY_SCREENSHOT.fullmatch(filename) else None
        if screenshot_path is not None and not screenshot_path.is_file():
            screenshot_path = None
        tasks = _LEGACY_START.findall(log[:failure.start()])
        task = tasks[-1] if tasks else ""
        last_line = log[failure.end():].strip().split("\n", 1)[0]
        message = re.sub(r"^\d{2}:\d{2}:\d{2}  ", "", last_line) or "运行中断"
        match = re.search(r"步骤「([^」]+)」", message)
        step = match.group(1) if match else ""
        yield ErrorReport(f"{stamp}-legacy", created_at, task, step, message, log_path, screenshot_path, directory)


def list_reports(directory=LOG_DIRECTORY) -> tuple[ErrorReport, ...]:
    try:
        folders = list((directory / _REPORTS_FOLDER).iterdir())
    except FileNotFoundError:
        folders = ()
    reports = []
    for folder in folders:
        try:
            data = json.loads((folder / _METADATA_FILE).read_text(encoding="utf-8"))
            created_at, task, step, message = (data[name] for name in ("created_at", "task", "step", "message"))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not all(isinstance(value, str) for value in (created_at, task, step, message)):
            continue
        log_path = folder / _LOG_FILE
        if not log_path.is_file():
            continue
        screenshot_path = folder / _SCREENSHOT_FILE
        if not data.get("has_screenshot") or not screenshot_path.is_file():
            screenshot_path = None
        reports.append(ErrorReport(folder.name, created_at, task, step, message, log_path, screenshot_path, folder))
    reports.extend(_legacy_reports(directory))
    return tuple(sorted(reports, key=lambda report: report.id, reverse=True))


def export_report(report: ErrorReport, destination: Path, notes: str = "") -> Path:
    destination = Path(destination)
    files = [(report.log_path, _LOG_FILE)]
    if report.screenshot_path is not None:
        files.append((report.screenshot_path, _SCREENSHOT_FILE))
    source_paths = {path.resolve() for path, _ in files}
    source_paths.add((report.directory / _METADATA_FILE).resolve())
    if destination.resolve() in source_paths:
        raise ValueError("导出位置与报错记录文件重叠。")
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr(_METADATA_FILE, _metadata(report))
                for path, name in files:
                    archive.write(path, name)
                if notes.strip():
                    archive.writestr("反馈说明.txt", notes)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
