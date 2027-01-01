from datetime import datetime, timezone

def seconds_until(deadline_iso, now=None):
    """Seconds from now until an ISO deadline that carries a UTC offset."""
    deadline = datetime.fromisoformat(deadline_iso)
    now = now or datetime.now()
    return (deadline - now).total_seconds()
