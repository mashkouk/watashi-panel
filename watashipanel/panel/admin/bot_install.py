"""Install the Watashi/Mirza bot from GitHub on this server, an SSH server or
an FTP host, and wire the bot page to it.

Bot files are never shipped with the panel: the zip is downloaded from GitHub
at install time. The install record (address, token) is stored in ws_setting
through save_connection(); the database password is not kept.
"""
import hashlib
import io
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import ftplib
import logging

logger = logging.getLogger(__name__)

GITHUB_ZIP = 'https://github.com/mn-hacker/Watashi-bot/archive/refs/heads/main.zip'
DEFAULT_DIR = '/opt/watashi-manager/watashi-bot'
DEFAULT_PORT = 8089
URL_RE = re.compile(r'^https?://[^\s/]+(?:/[^\s]*)?$')
MANAGER_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bot_manage.php')


def _manager_php():
    with open(MANAGER_SRC, 'rb') as fh:
        return fh.read()


class InstallError(Exception):
    pass


def _val(data, key, default=''):
    v = data.get(key, default)
    if v is None:
        return default
    return str(v).strip()


def _download_zip():
    headers = {'User-Agent': 'watashi-panel-installer'}
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(GITHUB_ZIP, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except Exception as err:
        raise InstallError('Could not download the bot from GitHub: %s' % err)
    if len(raw) < 10000 or not zipfile.is_zipfile(io.BytesIO(raw)):
        raise InstallError('The GitHub download is not a valid zip file.')
    return raw


def _extract_zip(raw, dest):
    tmp = tempfile.mkdtemp(prefix='watashi-bot-zip-')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            zf.extractall(tmp)
        entries = [e for e in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, e))]
        root = os.path.join(tmp, entries[0]) if len(entries) == 1 else tmp
        if not os.path.isfile(os.path.join(root, 'table.php')):
            raise InstallError('The GitHub zip does not look like the Watashi bot.')
        if os.path.exists(dest):
            shutil.rmtree(dest)
        os.makedirs(os.path.dirname(os.path.abspath(dest)) or '/', exist_ok=True)
        shutil.copytree(root, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _php_quote(value):
    return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'") + "'"


def _panel_db_url():
    from flask import current_app
    from sqlalchemy.engine.url import make_url
    url = make_url(current_app.config.get('SQLALCHEMY_DATABASE_URI') or '')
    if not url.drivername.startswith('mysql'):
        return None
    return url


def panel_db_settings():
    """The panel's own database host and user for the form; the password stays on the server."""
    try:
        url = _panel_db_url()
        if url is None:
            return {}
        return {'host': url.host or 'localhost', 'user': url.username or '', 'has_pass': bool(url.password)}
    except Exception as err:
        logger.warning('watashi: cannot read the panel database settings: %s' % err)
        return {}


def panel_db_credentials():
    url = _panel_db_url()
    if url is None or not url.username or not url.password:
        raise InstallError('The panel database settings are not available; enter the MySQL admin user and password manually.')
    return url.host or 'localhost', url.username, url.password


def _config_php(db_host, db_name, db_user, db_pass, api_key, admin_id, domain, username):
    db_host = re.sub(r'[^A-Za-z0-9_.:\-]', '', str(db_host or 'localhost')) or 'localhost'
    return (
        "<?php\n"
        "$dbname = %s;\n$usernamedb = %s;\n$passworddb = %s;\n"
        "$connect = mysqli_connect(%s, $usernamedb, $passworddb, $dbname);\n"
        "if ($connect->connect_error) { die('The connection to the database failed: ' . $connect->connect_error); }\n"
        "mysqli_set_charset($connect, 'utf8mb4');\n"
        "$options = [ PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC, PDO::ATTR_EMULATE_PREPARES => false ];\n"
        "$dsn = 'mysql:host=%s;dbname=' . $dbname . ';charset=utf8mb4';\n"
        "try { $pdo = new PDO($dsn, $usernamedb, $passworddb, $options); } catch (PDOException $e) { throw new PDOException($e->getMessage(), (int)$e->getCode()); }\n"
        "$APIKEY = %s;\n$adminnumber = %s;\n$domainhosts = %s;\n$usernamebot = %s;\n"
        "$secrettoken = 'A6M3yCSN';\n$new_marzban = true;\n"
    ) % (
        _php_quote(db_name), _php_quote(db_user), _php_quote(db_pass),
        _php_quote(db_host), db_host,
        _php_quote(api_key), _php_quote(admin_id), _php_quote(domain), _php_quote(username),
    )


def _setup_database(db_host, db_name, db_user, db_pass):
    import MySQLdb
    if not db_name or not re.match(r'^[A-Za-z0-9_]+$', db_name):
        raise InstallError('The database name may only contain letters, digits and _.')
    try:
        conn = MySQLdb.connect(host=db_host or 'localhost', user=db_user, passwd=db_pass, connect_timeout=8)
    except Exception as err:
        raise InstallError('Could not connect to MySQL (%s): %s' % (db_host or 'localhost', err))
    try:
        cur = conn.cursor()
        try:
            cur.execute('CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci' % db_name)
        except Exception as err:
            code = err.args[0] if err.args else None
            if code in (1044, 1045):
                raise InstallError('The MySQL user "%s" cannot create the database. Untick the automatic database settings and enter a MySQL admin user (root) and its password.' % db_user)
            raise
        bot_user = db_user
        bot_pass = db_pass
        rnd = 'Wb' + secrets.token_urlsafe(14).replace('-', '').replace('_', '')[:20]
        try:
            cur.execute("CREATE USER IF NOT EXISTS %s@'localhost' IDENTIFIED BY %s", (db_name, rnd))
            cur.execute("ALTER USER %s@'localhost' IDENTIFIED BY %s", (db_name, rnd))
            cur.execute("GRANT ALL PRIVILEGES ON `%s`.* TO %s@'localhost'" % (db_name, db_name))
            cur.execute('FLUSH PRIVILEGES')
            bot_user = db_name
            bot_pass = rnd
        except Exception:
            pass
    finally:
        conn.close()
    return bot_user, bot_pass


def _telegram(token, method, params=None):
    url = 'https://api.telegram.org/bot%s/%s' % (token, method)
    data = urllib.parse.urlencode(params or {}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=15) as resp:
            return json.loads(resp.read().decode('utf-8', 'replace'))
    except Exception as err:
        return {'ok': False, 'description': str(err)}


def _run(cmd, cwd=None, timeout=180, env=None, stdin_data=None):
    proc = subprocess.run(cmd, cwd=cwd, timeout=timeout, env=env, input=stdin_data,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return proc.returncode, proc.stdout.decode('utf-8', 'replace')


def _port_open(port):
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=1):
            return True
    except Exception:
        return False


def _start_local_web(install_dir, port):
    has_systemd = os.path.isdir('/run/systemd/system') and os.geteuid() == 0
    if has_systemd:
        unit = (
            "[Unit]\nDescription=Watashi bot (PHP built-in server)\nAfter=network.target mysql.service\n\n"
            "[Service]\nType=simple\nWorkingDirectory=%s\nExecStart=/usr/bin/php -S 0.0.0.0:%s -t %s\n"
            "Restart=always\nRestartSec=3\n\n[Install]\nWantedBy=multi-user.target\n"
        ) % (install_dir, port, install_dir)
        with open('/etc/systemd/system/watashi-bot.service', 'w') as fh:
            fh.write(unit)
        _run(['systemctl', 'daemon-reload'])
        code, out = _run(['systemctl', 'enable', 'watashi-bot.service'])
        if code == 0:
            code, out = _run(['systemctl', 'restart', 'watashi-bot.service'])
        if code != 0:
            raise InstallError('Could not start the bot service: %s' % out.strip()[:300])
        return 'systemd'
    pid_file = '/tmp/watashi-bot-%d.pid' % port
    if os.path.isfile(pid_file):
        try:
            old = int(open(pid_file).read().strip())
            os.kill(old, 15)
            for _ in range(20):
                if not _port_open(port):
                    break
                time.sleep(0.15)
        except Exception:
            pass
    with open('/tmp/watashi-bot-%d.log' % port, 'ab') as log:
        proc = subprocess.Popen(
            ['php', '-S', '0.0.0.0:%d' % port, '-t', install_dir],
            cwd=install_dir, stdout=log, stderr=log,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
    with open(pid_file, 'w') as fh:
        fh.write(str(proc.pid))
    for _ in range(20):
        if proc.poll() is not None:
            raise InstallError('The PHP server stopped on port %s (is the port already in use?).' % port)
        if _port_open(port):
            return 'php-builtin'
        time.sleep(0.25)
    raise InstallError('The PHP server did not start on port %s.' % port)


def _check_inputs(data, need_db=True, need_public=True):
    token = _val(data, 'bot_token')
    admin_id = _val(data, 'admin_id')
    public_url = _val(data, 'public_url').rstrip('/')
    if not re.match(r'^\d{6,}:[A-Za-z0-9_-]{20,}$', token):
        raise InstallError('The Telegram bot token does not look right.')
    if not re.match(r'^\d{5,}$', admin_id):
        raise InstallError('Enter the numeric Telegram user id of the bot admin.')
    if need_public and not URL_RE.match(public_url):
        raise InstallError('Enter the public address of the bot starting with https://.')
    db = {}
    if need_db:
        db = {
            'host': _val(data, 'db_host', 'localhost') or 'localhost',
            'name': _val(data, 'db_name', 'watashibot') or 'watashibot',
            'user': _val(data, 'db_user', 'root') or 'root',
            'pass': str(data.get('db_pass', '')),
        }
        if not db['user']:
            raise InstallError('Enter the MySQL user.')
        if not re.match(r'^[A-Za-z0-9_]+$', db['name']):
            raise InstallError('The database name may only contain letters, digits and _.')
        if not re.match(r'^[A-Za-z0-9_.:-]+$', db['host']):
            raise InstallError('The database host has an unexpected character.')
        if not re.match(r'^[A-Za-z0-9_.-]+$', db['user']):
            raise InstallError('The database user has an unexpected character.')
    return token, admin_id, public_url, db


def _bot_username(token):
    me = _telegram(token, 'getMe')
    if isinstance(me, dict) and me.get('ok'):
        return str(me.get('result', {}).get('username') or '')
    return ''


def _finish_install(token, admin_id, public_url, db_user, db_name, hash_token):
    webhook = _telegram(token, 'setWebhook', {'url': public_url + '/index.php'})
    username = _bot_username(token)
    warnings = []
    if not (isinstance(webhook, dict) and webhook.get('ok')):
        warnings.append('setWebhook failed: %s' % (webhook.get('description') if isinstance(webhook, dict) else 'no answer'))
    return {
        'public_url': public_url,
        'username': username,
        'token': hash_token,
        'warnings': warnings,
        'db_name': db_name,
        'db_user': db_user,
    }


def local_install(data, save_connection):
    token, admin_id, public_url, db = _check_inputs(data)
    if _val(data, 'db_auto') == '1':
        db['host'], db['user'], db['pass'] = panel_db_credentials()
    install_dir = _val(data, 'install_dir', DEFAULT_DIR) or DEFAULT_DIR
    if not install_dir.startswith('/'):
        raise InstallError('The install path must be absolute.')
    try:
        port = int(_val(data, 'web_port', str(DEFAULT_PORT)) or DEFAULT_PORT)
    except ValueError:
        raise InstallError('Invalid web port.')
    raw = _download_zip()
    db_user, db_pass = _setup_database(db['host'], db['name'], db['user'], db['pass'])
    _extract_zip(raw, install_dir)
    username = _bot_username(token)
    cfg = _config_php(db['host'], db['name'], db_user, db_pass, token, admin_id, public_url.replace('https://', '').replace('http://', ''), username)
    with open(os.path.join(install_dir, 'config.php'), 'w') as fh:
        fh.write(cfg)
    hash_token = secrets.token_hex(24)
    with open(os.path.join(install_dir, 'api', 'hash.txt'), 'w') as fh:
        fh.write(hash_token)
    driver = os.path.join(install_dir, 'api', 'manage.php')
    current = b''
    if os.path.isfile(driver):
        with open(driver, 'rb') as fh:
            current = fh.read()
    if b"'server_update'" not in current:
        with open(driver, 'wb') as fh:
            fh.write(_manager_php())
    code, out = _run(['php', 'table.php'], cwd=install_dir, timeout=180)
    if code != 0:
        raise InstallError('The bot database tables could not be created: %s' % out.strip()[-300:])
    import MySQLdb
    conn = MySQLdb.connect(host=db['host'], user=db_user, passwd=db_pass, db=db['name'])
    try:
        cur = conn.cursor()
        cur.execute("INSERT IGNORE INTO `admin` (`id_admin`, `username`, `password`, `rule`) VALUES (%s,'admin','14e9eab674','administrator')", (admin_id,))
        conn.commit()
    finally:
        conn.close()
    _start_local_web(install_dir, port)
    from watashipanel.models.ws_setting import WsSetting
    from watashipanel import database as ws_db
    WsSetting.put('bot_install_dir', install_dir)
    WsSetting.put('bot_local_port', str(port))
    ws_db.db.session.commit()
    result = _finish_install(token, admin_id, public_url, db_user, db['name'], hash_token)
    result['install_dir'] = install_dir
    result['port'] = port
    result['mode'] = 'local'
    save_connection(public_url, hash_token)
    return result


def _ssh_env(data):
    env = os.environ.copy()
    password = str(data.get('ssh_pass', '') or '')
    askpass = None
    if password:
        import base64 as _b64
        enc = _b64.b64encode(password.encode()).decode()
        fd, askpass = tempfile.mkstemp(prefix='ws-askpass-', suffix='.sh')
        os.write(fd, ("#!/bin/sh\nprintf '%s' '" + enc + "' | base64 -d\n").encode())
        os.close(fd)
        os.chmod(askpass, 0o700)
        env['SSH_ASKPASS'] = askpass
        env['SSH_ASKPASS_REQUIRE'] = 'force'
        env['DISPLAY'] = ':0'
    return env, askpass


def _ssh_base(data, env):
    args = ['ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
            '-o', 'ConnectTimeout=10', '-o', 'NumberOfPasswordPrompts=1',
            '-p', _val(data, 'ssh_port', '22') or '22']
    key = _val(data, 'ssh_key')
    if key:
        fd, keypath = tempfile.mkstemp(prefix='ws-key-')
        os.write(fd, key.encode())
        os.close(fd)
        os.chmod(keypath, 0o600)
        args += ['-i', keypath, '-o', 'BatchMode=yes']
    else:
        args += ['-o', 'PreferredAuthentications=password,keyboard-interactive']
    args.append('%s@%s' % (_val(data, 'ssh_user', 'root') or 'root', _val(data, 'ssh_host')))
    return args


def _ssh_run(data, command, stdin_data=None, timeout=240):
    host = _val(data, 'ssh_host')
    if not host:
        raise InstallError('Enter the server address.')
    env, askpass = _ssh_env(data)
    try:
        args = _ssh_base(data, env)
        code, out = _run(args + [command], timeout=timeout, env=env, stdin_data=stdin_data)
        if code != 0:
            raise InstallError('SSH command failed: %s' % out.strip()[-400:])
        return out
    finally:
        if askpass:
            try:
                os.unlink(askpass)
            except Exception:
                pass


def ssh_install(data, save_connection):
    token, admin_id, public_url, db = _check_inputs(data)
    install_dir = _val(data, 'install_dir', '/var/www/watashi-bot') or '/var/www/watashi-bot'
    if not re.match(r'^/[A-Za-z0-9_./-]+$', install_dir) or '..' in install_dir.split('/'):
        raise InstallError('The install path must be an absolute path without spaces or special characters.')
    try:
        port = int(_val(data, 'web_port', str(DEFAULT_PORT)) or DEFAULT_PORT)
    except ValueError:
        raise InstallError('Invalid web port.')
    check = _ssh_run(data, 'command -v php && command -v tar && echo OK', timeout=30)
    if 'OK' not in check:
        raise InstallError('PHP or tar is not available on the remote server.')
    raw = _download_zip()
    tmp = tempfile.mkdtemp(prefix='ws-bot-pack-')
    try:
        root = os.path.join(tmp, 'bot')
        _extract_zip(raw, root)
        tar_path = os.path.join(tmp, 'bot.tgz')
        _run(['tar', 'czf', tar_path, '-C', root, '.'])
        with open(tar_path, 'rb') as fh:
            pack = fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _ssh_run(data, 'mkdir -p ' + shlex.quote(install_dir) + ' && rm -rf ' + shlex.quote(install_dir + '/.git'))
    _ssh_run(data, 'tar xzf - -C ' + shlex.quote(install_dir), stdin_data=pack)
    db_user, db_pass = db['user'], db['pass']
    hash_token = secrets.token_hex(24)
    username = _bot_username(token)
    cfg = _config_php(db['host'], db['name'], db_user, db_pass, token, admin_id,
                      public_url.replace('https://', '').replace('http://', ''), username)
    setup = (
        "<?php $p=new PDO('mysql:host=%s','%s','%s'); "
        "$p->exec('CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci');"
        "echo 'DBOK';\n"
    ) % (_php_quote(db['host']), _php_quote(db['user']), _php_quote(db['pass']), db['name'])
    # execute the database creation and table build on the remote host
    setup_b64 = __import__('base64').b64encode(setup.encode()).decode()
    _ssh_run(data, 'printf %%s ' + setup_b64 + ' | base64 -d > /tmp/ws_db.php && php /tmp/ws_db.php && rm -f /tmp/ws_db.php')
    import base64
    _ssh_run(data, 'cat > ' + shlex.quote(install_dir + '/config.php'), stdin_data=cfg.encode())
    _ssh_run(data, 'cat > ' + shlex.quote(install_dir + '/api/hash.txt'), stdin_data=hash_token.encode())
    _ssh_run(data, 'grep -q "server_update" ' + shlex.quote(install_dir + '/api/manage.php') + ' 2>/dev/null || cat > ' + shlex.quote(install_dir + '/api/manage.php'), stdin_data=_manager_php())
    out = _ssh_run(data, 'cd ' + shlex.quote(install_dir) + ' && php table.php')
    if len(out) > 100000:
        pass
    import MySQLdb  # noqa: F401  (panel env has it; remote insert runs over ssh)
    insert_php = (
        "<?php require %s; $s=$pdo->prepare(\"INSERT IGNORE INTO admin (id_admin,username,password,rule) VALUES (?,'admin','14e9eab674','administrator')\"); $s->execute([%s]); echo 'ADMIOK';\n"
    ) % (_php_quote(install_dir + '/config.php'), _php_quote(admin_id))
    b64 = base64.b64encode(insert_php.encode()).decode()
    _ssh_run(data, 'printf %%s ' + b64 + ' | base64 -d > /tmp/ws_admin.php && php /tmp/ws_admin.php && rm -f /tmp/ws_admin.php')
    start = (
        'if [ "${EUID:-$(id -u)}" = "0" ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then '
        'printf "[Unit]\\nDescription=Watashi bot\\nAfter=network.target mysql.service\\n[Service]\\nWorkingDirectory=%s\\nExecStart=/usr/bin/php -S 0.0.0.0:%s -t %s\\nRestart=always\\n[Install]\\nWantedBy=multi-user.target\\n" > /etc/systemd/system/watashi-bot.service && '
        'systemctl daemon-reload && systemctl enable watashi-bot.service && systemctl restart watashi-bot.service; '
        'else cd %s && (nohup php -S 0.0.0.0:%s -t %s >/tmp/watashi-bot.log 2>&1 &) ; fi; echo STARTED'
    ) % (install_dir, port, install_dir, shlex.quote(install_dir), port, install_dir)
    _ssh_run(data, start)
    result = _finish_install(token, admin_id, public_url, db_user, db['name'], hash_token)
    result['install_dir'] = install_dir
    result['port'] = port
    result['mode'] = 'ssh'
    save_connection(public_url, hash_token)
    return result


def _ftp_connect(data):
    host = _val(data, 'ftp_host')
    if not host:
        raise InstallError('Enter the FTP host.')
    port = int(_val(data, 'ftp_port', '21') or '21')
    user = _val(data, 'ftp_user')
    password = str(data.get('ftp_pass', '') or '')
    cls = ftplib.FTP_TLS if _val(data, 'ftp_tls') == '1' else ftplib.FTP
    try:
        ftp = cls()
        ftp.connect(host, port, timeout=20)
        ftp.login(user, password)
        if cls is ftplib.FTP_TLS:
            ftp.prot_p()
        ftp.set_pasv(True)
        return ftp
    except Exception as err:
        raise InstallError('Could not connect with FTP: %s' % err)


def _ftp_mkdirs(ftp, path):
    parts = [p for p in path.split('/') if p]
    cur = ''
    for part in parts:
        cur = cur + '/' + part
        try:
            ftp.mkd(cur)
        except Exception:
            pass


def _http_get(url, timeout=30):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.getcode(), resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode('utf-8', 'replace')
    except Exception as err:
        return 0, str(err)


def ftp_install(data, save_connection):
    token, admin_id, public_url, db = _check_inputs(data)
    remote_dir = _val(data, 'ftp_dir', '/public_html/bot') or '/public_html/bot'
    key = secrets.token_hex(8)
    unzip_php = (
        "<?php if (($_GET['k'] ?? '') !== '%s') { http_response_code(403); exit; } "
        "$z = new ZipArchive; if ($z->open(__DIR__ . '/_ws_bot.zip') !== true) { echo 'ZIPFAIL'; exit; } "
        "for ($i = 0; $i < $z->numFiles; $i++) { $n = $z->getNameIndex($i); $p = explode('/', $n, 2); "
        "if (count($p) < 2 || $p[1] === '') continue; $t = __DIR__ . '/' . $p[1]; "
        "if (substr($n, -1) === '/') { @mkdir($t, 0755, true); continue; } @mkdir(dirname($t), 0755, true); "
        "file_put_contents($t, $z->getFromIndex($i)); } echo 'UNZIPOK';" % key
    )
    setup_php = (
        "<?php header('Content-Type: text/plain'); require __DIR__ . '/config.php'; "
        "if (!$pdo) { exit('NODB'); } $t = $pdo->query('SHOW TABLES LIKE \"admin\"')->fetchAll(); "
        "if (!$t) { $pdo->exec(\"CREATE TABLE `admin` (`id_admin` varchar(500) NOT NULL, `username` varchar(1000) NOT NULL, `password` varchar(1000) NOT NULL, `rule` varchar(500) NOT NULL, PRIMARY KEY (`id_admin`))\"); } "
        "$s = $pdo->prepare(\"INSERT IGNORE INTO admin (id_admin,username,password,rule) VALUES (?,'admin','14e9eab674','administrator')\"); $s->execute([%s]); echo 'ADMIOK';" % _php_quote(admin_id)
    )
    raw = _download_zip()
    ftp = _ftp_connect(data)
    try:
        _ftp_mkdirs(ftp, remote_dir)
        _ftp_mkdirs(ftp, remote_dir + '/api')
        ftp.cwd(remote_dir)
        ftp.storbinary('STOR _ws_bot.zip', io.BytesIO(raw))
        ftp.storbinary('STOR _ws_unzip.php', io.BytesIO(unzip_php.encode()))
        ftp.storbinary('STOR _ws_setup.php', io.BytesIO(setup_php.encode()))
        username = _bot_username(token)
        hash_token = secrets.token_hex(24)
        cfg = _config_php(db['host'], db['name'], db['user'], db['pass'], token, admin_id,
                          public_url.replace('https://', '').replace('http://', ''), username)
        ftp.storbinary('STOR config.php', io.BytesIO(cfg.encode()))
        ftp.storbinary('STOR api/hash.txt', io.BytesIO(hash_token.encode()))
    finally:
        ftp.quit()
    _http_get(public_url + '/_ws_unzip.php?k=' + key)
    # the zip was extracted over config.php and hash.txt, upload them again
    ftp = _ftp_connect(data)
    try:
        ftp.cwd(remote_dir)
        ftp.storbinary('STOR config.php', io.BytesIO(cfg.encode()))
        ftp.storbinary('STOR api/hash.txt', io.BytesIO(hash_token.encode()))
    finally:
        ftp.quit()
    _http_get(public_url + '/table.php', timeout=120)
    code, out = _http_get(public_url + '/_ws_setup.php')
    if 'ADMIOK' not in out:
        raise InstallError('The remote bot setup did not finish: %s' % out[:200])
    ftp = _ftp_connect(data)
    try:
        ftp.cwd(remote_dir)
        for name in ('_ws_bot.zip', '_ws_unzip.php', '_ws_setup.php'):
            try:
                ftp.delete(name)
            except Exception:
                pass
    finally:
        ftp.quit()
    # the GitHub zip may not carry our management API yet; upload the driver
    ftp = _ftp_connect(data)
    try:
        ftp.cwd(remote_dir)
        current = io.BytesIO()
        try:
            ftp.retrbinary('RETR api/manage.php', current.write)
        except Exception:
            current = io.BytesIO(b'')
        if b"'server_update'" not in current.getvalue():
            ftp.storbinary('STOR api/manage.php', io.BytesIO(_manager_php()))
    finally:
        ftp.quit()
    result = _finish_install(token, admin_id, public_url, db['user'], db['name'], hash_token)
    result['install_dir'] = remote_dir
    result['mode'] = 'ftp'
    save_connection(public_url, hash_token)
    return result


def install(data, save_connection):
    mode = _val(data, 'mode', 'local')
    try:
        if mode == 'local':
            return local_install(data, save_connection)
        if mode == 'ssh':
            return ssh_install(data, save_connection)
        if mode == 'ftp':
            return ftp_install(data, save_connection)
        raise InstallError('Unknown install mode.')
    except InstallError as err:
        return {'ok': False, 'msg': str(err)}
    except Exception as err:
        logger.error('watashi: bot install failed: %s', err)
        return {'ok': False, 'msg': 'The install failed: %s' % err}


def _pid_alive(pid_file):
    try:
        pid = int(open(pid_file).read().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def local_status():
    from watashipanel.models.ws_setting import WsSetting
    install_dir = WsSetting.get('bot_install_dir', '') or DEFAULT_DIR
    running = False
    port = _installed_port(install_dir) or DEFAULT_PORT
    if os.path.isfile('/etc/systemd/system/watashi-bot.service'):
        try:
            txt = open('/etc/systemd/system/watashi-bot.service').read()
            m = re.search(r'-S 0\.0\.0\.0:(\d+)', txt)
            if m:
                port = int(m.group(1))
        except Exception:
            pass
    if _pid_alive('/tmp/watashi-bot-%d.pid' % port) or _pid_alive(os.path.join(install_dir, '.ws-bot.pid')):
        running = True
    elif _port_open(port):
        running = True
    if os.path.isdir('/run/systemd/system') and os.path.isfile('/etc/systemd/system/watashi-bot.service'):
        code, out = _run(['systemctl', 'is-active', 'watashi-bot.service'])
        if out.strip() == 'active':
            running = True
    return {
        'installed': os.path.isdir(install_dir) and os.path.isfile(os.path.join(install_dir, 'config.php')),
        'dir': install_dir,
        'running': running,
        'port': port,
    }


def _installed_port(install_dir):
    from watashipanel.models.ws_setting import WsSetting
    try:
        return int(WsSetting.get('bot_local_port', '') or 0)
    except Exception:
        return 0


def uninstall_local():
    from watashipanel.models.ws_setting import WsSetting
    install_dir = WsSetting.get('bot_install_dir', '') or DEFAULT_DIR
    if os.path.isdir('/run/systemd/system') and os.path.isfile('/etc/systemd/system/watashi-bot.service'):
        _run(['systemctl', 'stop', 'watashi-bot.service'])
        _run(['systemctl', 'disable', 'watashi-bot.service'])
        try:
            os.unlink('/etc/systemd/system/watashi-bot.service')
        except Exception:
            pass
        _run(['systemctl', 'daemon-reload'])
    port = _installed_port(install_dir) or DEFAULT_PORT
    for pid_file in ('/tmp/watashi-bot-%d.pid' % port, os.path.join(install_dir, '.ws-bot.pid')):
        if os.path.isfile(pid_file):
            try:
                os.kill(int(open(pid_file).read().strip()), 15)
            except Exception:
                pass
            try:
                os.unlink(pid_file)
            except Exception:
                pass
    if os.path.isdir(install_dir):
        shutil.rmtree(install_dir, ignore_errors=True)
    return {'ok': True, 'msg': 'Removed.'}
