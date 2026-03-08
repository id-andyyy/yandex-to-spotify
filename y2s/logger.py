import logging
import os
import threading
from datetime import datetime

from rich.console import Console

console = Console()

_error_counter = 0
_error_lock = threading.Lock()


def next_error_id() -> str:
    global _error_counter
    with _error_lock:
        _error_counter += 1
        return f"ERR-{_error_counter:03d}"


def setup_logging() -> str:
    """Configure file logging for this session. Returns path to log file."""
    logs_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
    os.makedirs(logs_dir, exist_ok=True)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_path = os.path.join(logs_dir, f"y2s_{timestamp}.log")

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)

    root = logging.getLogger("y2s")
    root.setLevel(logging.DEBUG)
    root.addHandler(file_handler)

    return log_path


def log_error_with_id(
    logger: logging.Logger,
    msg: str,
    exc: BaseException | None = None,
    context: dict | None = None,
) -> str:
    """Log error with traceback to file, print short message to console. Returns error ID."""
    error_id = next_error_id()
    details = f"[{error_id}] {msg}"
    if context:
        details += f" | context: {context}"
    logger.error(details, exc_info=exc)
    console.print(f"  [red]Error {error_id}:[/] {msg}")
    return error_id
