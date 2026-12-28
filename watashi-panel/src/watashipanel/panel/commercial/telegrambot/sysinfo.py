# watashi v12.3.45b: admin system info for the telegram bot (Persian)
import time

import psutil

from watashipanel.models import User


def _human(nbytes, digits=2):
    n = float(nbytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB', 'PB'):
        if n < 1024.0 or unit == 'PB':
            break
        n /= 1024.0
    return f"{n:.{digits}f} {unit}"


def _cpu_count():
    return psutil.cpu_count(logical=True) or 1


def _cpu_percent():
    try:
        return psutil.cpu_percent(interval=1)
    except Exception:
        return 0.0


def _memory():
    mem = psutil.virtual_memory()
    return mem.total, mem.total - mem.available, mem.free


def _net():
    net = psutil.net_io_counters()
    return net.bytes_recv, net.bytes_sent


def _speeds():
    a = psutil.net_io_counters()
    time.sleep(1)
    b = psutil.net_io_counters()
    return (b.bytes_recv - a.bytes_recv) / 1024.0 / 1024.0, (b.bytes_sent - a.bytes_sent) / 1024.0 / 1024.0


def _user_counts():
    from datetime import datetime, timedelta
    now = datetime.now()
    rows = User.query.all()
    total = len(rows)
    disabled = 0
    expired = 0
    on_hold = 0
    active = 0
    online = 0
    for u in rows:
        is_disabled = getattr(u, 'enable', True) is False
        try:
            remaining = int(getattr(u, 'remaining_days', 0) or 0)
        except Exception:
            remaining = 0
        is_expired = remaining <= 0
        limit = getattr(u, 'usage_limit', 0) or 0
        usage = getattr(u, 'current_usage', 0) or 0
        is_hold = bool(limit and usage >= limit)
        if is_disabled:
            disabled += 1
            continue
        if is_expired:
            expired += 1
            continue
        if is_hold:
            on_hold += 1
            continue
        active += 1
        last = getattr(u, 'last_online', None)
        if last and last >= now - timedelta(minutes=15):
            online += 1
    return total, active, online, on_hold, disabled + expired


def ws_sysinfo_text():
    total, used, free = _memory()
    dl, ul = _net()
    dl_sp, ul_sp = _speeds()
    total_users, active_users, online_users, on_hold_users, dead_users = _user_counts()
    lines = [
        "🎛 CPU cores: {}".format(_cpu_count()),
        "🖥 CPU usage: {:.1f}%".format(_cpu_percent()),
        "➖➖➖➖➖➖➖",
        "📊 Total memory: {}".format(_human(total)),
        "📈 Used memory: {}".format(_human(used)),
        "📉 Free memory: {}".format(_human(free)),
        "➖➖➖➖➖➖➖",
        "⬇️ Download traffic: {}".format(_human(dl)),
        "⬆️ Upload traffic: {}".format(_human(ul)),
        "↕️ Total traffic: {}".format(_human(dl + ul)),
        "➖➖➖➖➖➖➖",
        "👥 Total users: {}".format(total_users),
        "🟢 Active users: {}".format(active_users),
        "🟡 Online users: {}".format(online_users),
        "🟣 On hold: {}".format(on_hold_users),
        "🔴 Disabled/expired: {}".format(dead_users),
        "➖➖➖➖➖➖➖",
        "⏫ Upload speed: {:.2f} MB/s".format(ul_sp),
        "⏬ Download speed: {:.2f} MB/s".format(dl_sp),
    ]
    return "\n".join(lines)
