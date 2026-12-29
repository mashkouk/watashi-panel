# watashi v12.3.45b: ssl certificate overview for the telegram bot (Persian)
import subprocess

from watashipanel.models import Domain


def _fetch():
    try:
        res = subprocess.run(
            ['sudo', '-n', '/opt/watashi-manager/common/commander.py', 'ssl-status'],
            capture_output=True, text=True, timeout=60)
        return res.stdout or ''
    except Exception:
        return ''


def ws_cert_rows():
    info = {}
    for line in _fetch().splitlines():
        parts = line.split('\t')
        if len(parts) >= 3:
            try:
                info[parts[0]] = ('ok', parts[2], int(parts[1]))
            except Exception:
                info[parts[0]] = 'bad'
        elif len(parts) >= 2 and parts[1] == 'BAD':
            info[parts[0]] = 'bad'
    try:
        doms = Domain.query.filter(Domain.enable == True).all()
    except Exception:
        doms = []
    seen = set()
    rows = []
    for d in doms:
        name = str(d.domain or '').strip()
        if not name or '*' in name or name in seen:
            continue
        seen.add(name)
        rows.append((name, info.get(name, 'no_cert')))
    for name in info:
        if name not in seen:
            rows.append((name, info[name]))
            seen.add(name)
    return rows


def ws_ssl_text():
    import html as _html
    rows = ws_cert_rows()
    ok = sum(1 for _n, s in rows if isinstance(s, tuple))
    bad = sum(1 for _n, s in rows if s == 'bad')
    nocert = sum(1 for _n, s in rows if s == 'no_cert')
    lines = [
        "🔐 گواهی‌های SSL پنل",
        "➖" * 10,
        "📊 خلاصه:",
        f"✅ معتبر: <code>{ok}</code> عدد",
        f"⚪ بدون گواهی محلی: <code>{nocert}</code> عدد",
        f"❌ ناخوانا/خطا: <code>{bad}</code> عدد",
        "",
    ]
    if not rows:
        lines.append("❌ دامنه‌ای یافت نشد.")
    for name, state in rows:
        lines.append(f"🌐 <code>{_html.escape(str(name))}</code>")
        if state == 'no_cert':
            lines.append("   ⚪ وضعیت: بدون گواهی محلی")
        elif state == 'bad':
            lines.append("   ❌ وضعیت: گواهی ناخوانا یا خطا در خواندن")
        else:
            end, days = state[1], state[2]
            if days < 0:
                lines.append(f"   ❌ وضعیت: منقضی شده ({-days} روز پیش)")
                lines.append(f"   📅 تاریخ انقضا: <code>{_html.escape(str(end))}</code>")
            elif days <= 15:
                lines.append(f"   ⚠️ وضعیت: معتبر — نزدیک به انقضا")
                lines.append(f"   📅 تاریخ انقضا: <code>{_html.escape(str(end))}</code>")
                lines.append(f"   ⏳ روزهای باقی‌مانده: <code>{days}</code> روز")
            else:
                lines.append("   ✅ وضعیت: معتبر")
                lines.append(f"   📅 تاریخ انقضا: <code>{_html.escape(str(end))}</code>")
                lines.append(f"   ⏳ روزهای باقی‌مانده: <code>{days}</code> روز")
    lines.append("")
    lines.append("➖" * 10)
    lines.append("ℹ️ تمدید گواهی‌ها با دکمهٔ «🔄 تمدید SSL» انجام می‌شود.")
    return "\n".join(lines)
