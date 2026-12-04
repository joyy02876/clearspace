import time


def human_size(n: float) -> str:
    """Binary units (1 KB = 1024 B), matching what Windows Explorer displays."""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{int(n)} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"


def relative_time(timestamp: float | None, now: float | None = None) -> str:
    if not timestamp:
        return "never"
    delta = max(0.0, (now if now is not None else time.time()) - timestamp)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    return f"{int(delta // 86400)} d ago"
