# watashi v12.3.45b: admin system info for the telegram bot (Persian)
# Marzban-style sampler cache: a background thread samples CPU/net speeds
# every 1s so opening the card never blocks on psutil sleeps; the user
# counts are cached for a few seconds as well.
import threading
import time

import psutil

from watashipanel.models import User

_CACHE = {'cpu': None, 'dl_sp': 0.0, 'ul_sp': 0.0, 'counts': None, 'counts_ts': 0.0}
_LOCK = threading.Lock()
_SAMPLER_STARTED = False
_COUNTS_TTL = 1.0


def _human(nbytes, digits=2):
    n = float(nbytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB', 'PB'):
        if n < 1024.0 or unit == 'PB':
            break
        n /= 1024.0
    return f"{n:.{digits}f} {unit}"


def _cpu_count():
    return psutil.cpu_count(logical=True) or 1


def _sampler_loop():
    prev = None
    prev_t = 0.0
    while True:
        try:
            io = psutil.net_io_counters()
            cpu = psutil.cpu_percent(interval=None)
            now = time.monotonic()
            with _LOCK:
                _CACHE['cpu'] = cpu
                if prev is not None and now > prev_t:
                    dt = now - prev_t
                    _CACHE['dl_sp'] = max(0.0, (io.bytes_recv - prev[0]) / dt / 1024.0 / 1024.0)
                    _CACHE['ul_sp'] = max(0.0, (io.bytes_sent - prev[1]) / dt / 1024.0 / 1024.0)
            prev = (io.bytes_recv, io.bytes_sent)
            prev_t = now
        except Exception:
            pass
        time.sleep(1)


def _ensure_sampler():
    global _SAMPLER_STARTED
    if _SAMPLER_STARTED:
        return
    with _LOCK:
        if _SAMPLER_STARTED:
            return
        _SAMPLER_STARTED = True
    threading.Thread(target=_sampler_loop, name='watashi-sysinfo-sampler', daemon=True).start()


def _seed_if_needed():
    with _LOCK:
        seeded = _CACHE['cpu'] is not None
    if seeded:
        return
    try:
        cpu = psutil.cpu_percent(interval=0.1)
    except Exception:
        cpu = 0.0
    try:
        a = psutil.net_io_counters()
        time.sleep(0.3)
        b = psutil.net_io_counters()
        dl_sp = max(0.0, (b.bytes_recv - a.bytes_recv) / 0.3 / 1024.0 / 1024.0)
        ul_sp = max(0.0, (b.bytes_sent - a.bytes_sent) / 0.3 / 1024.0 / 1024.0)
    except Exception:
        dl_sp, ul_sp = 0.0, 0.0
    with _LOCK:
        if _CACHE['cpu'] is None:
            _CACHE['cpu'] = cpu
            _CACHE['dl_sp'] = dl_sp
            _CACHE['ul_sp'] = ul_sp


def _cpu_percent():
    _ensure_sampler()
    _seed_if_needed()
    with _LOCK:
        return _CACHE['cpu'] or 0.0


def _memory():
    mem = psutil.virtual_memory()
    return mem.total, mem.total - mem.available, mem.free


def _net():
    net = psutil.net_io_counters()
    return net.bytes_recv, net.bytes_sent


def _speeds():
    _ensure_sampler()
    _seed_if_needed()
    with _LOCK:
        return _CACHE['dl_sp'], _CACHE['ul_sp']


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


def _user_counts_cached():
    with _LOCK:
        if _CACHE['counts'] is not None and time.monotonic() - _CACHE['counts_ts'] < _COUNTS_TTL:
            return _CACHE['counts']
    counts = _user_counts()
    with _LOCK:
        _CACHE['counts'] = counts
        _CACHE['counts_ts'] = time.monotonic()
    return counts


def ws_sysinfo_text():
    total, used, free = _memory()
    dl, ul = _net()
    dl_sp, ul_sp = _speeds()
    total_users, active_users, online_users, on_hold_users, dead_users = _user_counts_cached()
    lines = [
        "🎛 هسته‌های پردازنده (CPU): {}".format(_cpu_count()),
        "🖥 مصرف پردازنده: {:.1f}%".format(_cpu_percent()),
        "➖➖➖➖➖➖➖",
        "📊 حافظه کل: {}".format(_human(total)),
        "📈 حافظه مصرف‌شده: {}".format(_human(used)),
        "📉 حافظه آزاد: {}".format(_human(free)),
        "➖➖➖➖➖➖➖",
        "⬇️ ترافیک دانلود: {}".format(_human(dl)),
        "⬆️ ترافیک آپلود: {}".format(_human(ul)),
        "↕️ مجموع ترافیک: {}".format(_human(dl + ul)),
        "➖➖➖➖➖➖➖",
        "👥 مجموع کاربران: {}".format(total_users),
        "🟢 کاربران فعال: {}".format(active_users),
        "🟡 کاربران آنلاین: {}".format(online_users),
        "🪫 کاربران محدودشده: {}".format(on_hold_users),
        "🔴 غیرفعال/منقضی: {}".format(dead_users),
        "➖➖➖➖➖➖➖",
        "⏫ سرعت آپلود: {:.2f} مگابایت بر ثانیه".format(ul_sp),
        "⏬ سرعت دانلود: {:.2f} مگابایت بر ثانیه".format(dl_sp),
    ]
    return "\n".join(lines)


# Warm the cache from startup so the first tap is instant too.
_ensure_sampler()
