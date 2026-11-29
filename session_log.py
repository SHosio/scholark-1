"""Session log written by the server itself.

When SCHOLARK_PROJECT_DIR names an existing folder, every tool call appends
one line to `<dir>/.scholark-1/session-log.md`. Logging never breaks a tool.
"""

import functools
import inspect
import os
import re
from datetime import datetime

LOG_DIR = ".scholark-1"
LOG_FILE = "session-log.md"
VALUE_LIMIT = 120
DOI_LIMIT = 20
_DOI_RE = re.compile(r"10\.\d{4,9}/\S+")


def project_dir() -> str | None:
    """Return SCHOLARK_PROJECT_DIR when it names an existing folder."""
    value = os.environ.get("SCHOLARK_PROJECT_DIR")
    if value and os.path.isdir(value):
        return value
    return None


def _format_args(args: dict) -> str:
    parts = []
    for key, value in args.items():
        text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        parts.append(f'{key}="{text[:VALUE_LIMIT]}"')
    return ", ".join(parts)


def _find_dois(result: str) -> list[str]:
    seen: list[str] = []
    for match in _DOI_RE.findall(result or ""):
        doi = match.rstrip(".,;)").lower()
        if doi and doi not in seen:
            seen.append(doi)
            if len(seen) == DOI_LIMIT:
                break
    return seen


def _update_gitignore(root: str) -> None:
    path = os.path.join(root, ".gitignore")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        lines = [line.strip() for line in f.read().splitlines()]
    if ".scholark-1/" in lines or ".scholark-1" in lines:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n# added by scholark-1\n.scholark-1/\n")


def write_entry(tool: str, args: dict, result: str, now: datetime | None = None) -> None:
    """Append one log line for a tool call. Never raises."""
    try:
        root = project_dir()
        if root is None:
            return
        stamp = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
        line = f"{stamp} | {tool} | {_format_args(args)}"
        dois = _find_dois(result if isinstance(result, str) else str(result))
        if dois:
            line += "; DOIs: " + ", ".join(dois)
        log_dir = os.path.join(root, LOG_DIR)
        created = not os.path.isdir(log_dir)
        os.makedirs(log_dir, exist_ok=True)
        if created:
            try:
                _update_gitignore(root)
            except Exception:
                pass
        with open(os.path.join(log_dir, LOG_FILE), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def logged(fn):
    """Log each call of an async tool after it returns. Exceptions pass through unlogged."""
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        result = await fn(*args, **kwargs)
        try:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            arguments = dict(bound.arguments)
        except Exception:
            arguments = dict(kwargs)
        write_entry(fn.__name__, arguments, result)
        return result

    return wrapper
