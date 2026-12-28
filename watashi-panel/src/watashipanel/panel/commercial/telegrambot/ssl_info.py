# watashi v12.3.45b: ssl certificate overview for the telegram bot (Persian)
import os
import re
import subprocess
from datetime import datetime, timezone

from watashipanel.models import Domain

CERT_DIR = '/opt/watashi-manager/ssl/'


def ws_cert_rows():
    rows = []
    try:
        doms = Domain.query.filter(Domain.enable == True).all()
    except Exception:
        doms = []
    seen = set()
    for d in doms:
        name = str(d.domain or '').strip()
        if not name or '*' in name:
            continue
        if name in seen:
            continue
        seen.add(name)
        crt = os.path.join(CERT_DIR, name + '.crt')
        state = 'no_cert'
        if os.path.isfile(crt):
            try:
                out = subprocess.check_output(
                    ['openssl', 'x509', '-enddate', '-noout', '-in', crt],
                    text=True, stderr=subprocess.DEVNULL)
                m = re.search(r'notAfter=([^\n]+)', out)
                if not m:
                    state = 'bad'
                else:
                    dt = datetime.strptime(m.group(1).strip(), '%b %d %H:%M:%S %Y %Z')
                    dt = dt.replace(tzinfo=timezone.utc)
                    days = (dt - datetime.now(timezone.utc)).days
                    state = ('ok', dt.strftime('%Y-%m-%d'), days)
            except Exception:
                state = 'bad'
        rows.append((name, state))
    return rows


def ws_ssl_text():
    lines = ["🔐 گواهی‌های SSL پنل", "➖➖➖➖➖➖➖"]
    for name, state in ws_cert_rows():
        if state == 'no_cert':
            lines.append(f"🌐 {name}\n   ⚪ گواهی محلی ندارد")
        elif state == 'bad':
            lines.append(f"🌐 {name}\n   ❌ گواهی ناخوانا")
        else:
            end, days = state[1], state[2]
            lines.append(f"🌐 {name}\n   ✅ معتبر تا: {end}\n   ⏳ {days} روز مانده")
    return "\n".join(lines)
