# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
import user_agents
import datetime
import random
import re

from flask import render_template, request, Response, g, make_response
from apiflask import abort
from flask_classful import FlaskView, route
from flask_babel import gettext as _


from watashipanel.auth import login_required
from watashipanel.database import db
from watashipanel.panel import watashi
from watashipanel.models import *
from watashipanel import hutils
from watashipanel.panel.user import watashi_page


class UserView(FlaskView):

    def index(self):
        return self.auto_sub()

    @route('/ua')
    def user_agent(self):
        ua= str(g.user_agent)+"\n"+str(request.user_agent)
        print(ua)
        return ua

    def auto_sub(self):
        if g.user_agent['is_browser']:
            return self.new()
        return self.get_proper_config() or self.links_imp(base64=True)

    # former /sub/ or /sub (it was auto actually but we named it as /sub/)
    @route('/auto/')
    @route('/auto')
    @login_required(roles={Role.user})
    def force_sub(self):
        return self.get_proper_config() or self.links_imp(base64=False)

    # region new endpoints
    @route("/sub/")
    @route("/sub")
    @login_required(roles={Role.user})
    def sub(self):
        '''Returns proxy links (not base64 encoded)'''
        return self.links_imp(base64=False)

    @route("/sub64/")
    @route("/sub64")
    @login_required(roles={Role.user})
    def sub64(self):
        '''Returns proxy links (base64 encoded)'''
        return self.links_imp(base64=True)

    @route("/xray/")
    @route("/xray")
    @login_required(roles={Role.user})
    def xray(self):
        '''Returns Xray JSON proxy config'''
        # if not hconfig(ConfigEnum.sub_full_xray_json_enable):
        #     return 'The Full Xray subscription is disabled'
        c = get_common_data(g.account.uuid, mode="new")
        configs = hutils.proxy.xrayjson.configs_as_json(c['domains'], c['user'], c['expire_days'], c['profile_title'])
        # an empty json (no proxy and no usage row) falls back to the plain
        # links, so the auto sub never answers with an empty body.
        if not configs:
            return ''
        return add_headers(configs, c, 'application/json')

    @route("/singbox/")
    @route("/singbox")
    @login_required(roles={Role.user})
    def singbox_full(self):
        '''Returns singbox client JSON config'''
        return self.full_singbox_imp()

    @route("/singbox-ssh/")
    @route("/singbox-ssh")
    @login_required(roles={Role.user})
    def singbox_ssh(self):
        '''Returns singbox client JSON config (ssh)'''
        return self.singbox_ssh_imp()

    @route("/wireguard/")
    @route("/wireguard")
    @login_required(roles={Role.user})
    def wireguard(self):
        '''Returns wireguard client config'''
        c = get_common_data(g.account.uuid, 'new')
        wireguards = []
        servers = set()
        # watashi: tunnel separation v12.2.59
        for pinfo in hutils.proxy.get_valid_proxies(c['domains'], only_tunnels=True):
            if pinfo['proto'] != ProxyProto.wireguard:
                continue
            wireguards.append(pinfo)

            

        if not len(wireguards):
            abort(404)
        resp =""
        for wg in wireguards:
            resp +=f'#========={wg["extra_info"]} {wg["name"]}================\n'
            resp+=hutils.proxy.wireguard.generate_wireguard_config(wg)
            resp+="\n\n"
        return add_headers(resp, c, filename='wireguard.conf')  # watashi v12.2.59

    @route("/amnezia/")
    @route("/amnezia")
    @login_required(roles={Role.user})
    def amnezia(self):
        '''Returns the AmneziaWG config as a downloadable .conf'''
        # watashi: tunnel separation v12.2.59
        c = get_common_data(g.account.uuid, 'new')
        confs = self._tunnel_confs(c, ProxyProto.amnezia)
        if not confs:
            abort(404)
        resp = ''
        for name, conf in confs:
            resp += f'#========={name}================\n{conf}\n\n'
        return add_headers(resp, c, filename='amnezia.conf')

    @route("/mieru/")
    @route("/mieru")
    @login_required(roles={Role.user})
    def mieru(self):
        '''Returns the mieru client config as a downloadable json'''
        # watashi v12.2.112: sing-box cannot run mieru at all, so the row is
        # handed over as the file its own client takes, like the tunnels.
        c = get_common_data(g.account.uuid, 'new')
        rows = [p for p in self._standalone_proxies(c) if p['proto'] == ProxyProto.mieru]
        conf = hutils.proxy.mieru.generate_mieru_config(rows)
        if not conf:
            abort(404)
        return add_headers(conf, c, 'application/json', filename='mieru.json')

    def _standalone_proxies(self, c) -> list:
        '''Every config of this account that leaves on its own. The leading
        underscore keeps flask_classful from exposing this as a route.'''
        # watashi v12.2.112
        try:
            return hutils.proxy.get_valid_proxies(c['domains'], only_tunnels=True)
        except Exception:
            return []

    # watashi v12.2.85: this page is about every config now, not only the
    # tunnels, so it answers on /configs as well. The old address stays.
    @route("/configs/")
    @route("/configs")
    @route("/tunnels/")
    @route("/tunnels")
    @login_required(roles={Role.user})
    def tunnels(self):
        '''Every config of this account, one by one: the links that live inside
        the subscription, and the tunnel files that no v2ray client can run
        beside them.'''
        # watashi: tunnel separation v12.2.59
        # watashi v12.2.130ap: the page reads the language the customer
        # picked, exactly like the user page, instead of whatever babel
        # felt like handing it.
        c = get_common_data(g.account.uuid, 'new')
        tuns = tunnel_rows(c)
        confs = config_rows(c)  # watashi v12.2.85
        note = ws_tunnel_note(c)  # watashi v12.2.130ai
        lang, picked = watashi_page.ws_lang_now(c.get('user'))  # watashi v12.3.44dev: with the design of the user page

        def draw():
            return render_template('tunnel_configs.html', **c, items=tuns,
                                   tunnel_note=note, configs=confs,
                                   **watashi_page.configs_data(c, confs, tuns, note))

        body = None
        try:
            from flask_babel import force_locale
            with force_locale(lang):
                body = draw()
        except Exception:
            body = None
        if body is None:
            body = draw()
        answer = make_response(body)
        if picked:
            answer.set_cookie('watashi_lang', picked, max_age=15552000, samesite='Lax')
        return answer

    def _tunnel_confs(self, c, proto) -> list:
        '''(name, conf) for every tunnel proxy of one protocol. The leading
        underscore keeps flask_classful from exposing this as a route.'''
        # watashi: tunnel separation v12.2.59
        res = []
        for pinfo in hutils.proxy.get_valid_proxies(c['domains'], only_tunnels=True):
            if pinfo['proto'] != proto:
                continue
            if proto == ProxyProto.amnezia:
                conf = hutils.proxy.wireguard.generate_amnezia_config(pinfo)
            else:
                conf = hutils.proxy.wireguard.generate_wireguard_config(pinfo)
            res.append((f'{pinfo["extra_info"]} {pinfo["name"]}', conf))
        return res

    @route("/clash/")
    @route("/clash")
    @login_required(roles={Role.user})
    def clash(self):
        '''Returns clash client config'''
        return self.clash_config_imp(meta_or_normal="normal")

    @route("/clashmeta/")
    @route("/clashmeta")
    @login_required(roles={Role.user})
    def clashmeta(self):
        '''Returns clash meta client config'''
        return self.clash_config_imp(meta_or_normal="meta")
    # endregion

    @ route('/new/')
    @ route('/new')
    @login_required(roles={Role.user})
    def new(self):
        conf = self.get_proper_config()
        if conf:
            return conf

        c = get_common_data(g.account.uuid, mode="new")
        user_agent = user_agents.parse(request.user_agent.string)
        return draw_watashi_page(c, user_agent)

    def get_proper_config(self):
        '''Returns proper config based on user agent'''
        if g.user_agent['is_browser']:
            return None

        ua = request.user_agent.string
        if g.user_agent['is_singbox'] or re.match('^(HiddifyNext|Dart|SFI|SFA)', ua, re.IGNORECASE):
            return self.full_singbox_imp()

        # watashi v12.3.50dev: the flags already carry the family words found
        # anywhere in the agent (mihomo, FlClash, Verge, sing-box core, ...).
        if g.user_agent['is_clash_meta']:
            return self.clash_config_imp(meta_or_normal="meta")
        if g.user_agent['is_clash']:
            return self.clash_config_imp(meta_or_normal="normal")

        if hconfig(ConfigEnum.sub_full_xray_json_enable):
            # return the old "Subscription link b64" sub if the "Full Xray" sub is disabled (wanted by user)
            if g.user_agent.get('is_v2rayng') and hutils.flask.is_client_version(hutils.flask.ClientVersion.v2ryang, 1, 8, 17):
                return self.xray()
            elif g.user_agent.get('is_streisand'):
                return self.xray()

        if re.match('^(Hiddify|FoXray|Fair|v2rayNG|SagerNet|Shadowrocket|V2Box|Loon|Liberty|Streisand)', ua, re.IGNORECASE):
            return self.links_imp(base64=True)

    @route('/clash/<meta_or_normal>/proxies.yml')
    @route('/clash/proxies.yml')
    @login_required(roles={Role.user})
    def clash_proxies(self, meta_or_normal="normal"):
        mode = request.args.get("mode")
        domain = request.args.get("domain", None)

        c = get_common_data(g.account.uuid, mode, filter_domain=domain)
        # watashi v12.3.85dev: this endpoint skipped the device-limit guard, so a
        # blocked user could still pull the proxies file. It runs through the
        # same add_headers guard as every other subscription route.
        resp = add_headers(render_template('clash_proxies.yml',
                           meta_or_normal=meta_or_normal, **c), c, "text/plain",
                           filename="proxies.yml")
        resp.mimetype = "text/plain"
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'

        return resp

    # @ route('/report', methods=["POST"])
    # @login_required(roles={Role.user})
    # def report(self):

    #     # THE REPORT MODEL IS NOT COMPLETED YET.

    #     data = request.get_json()
    #     user_ip = hutils.network.auto_ip_selector.get_real_user_ip()
    #     report = Report()
    #     report.asn_id = hutils.network.auto_ip_selector.get_asn_id(user_ip)
    #     report.country = hutils.network.auto_ip_selector.get_country(user_ip)

    #     city_info = hutils.network.auto_ip_selector.get_city(user_ip)
    #     report.city = city_info['name']
    #     report.latitude = city_info['latitude']
    #     report.longitude = city_info['longitude']
    #     report.accuracy_radius = city_info['accuracy_radius']

    #     report.date = datetime.datetime.now()
    #     sub_update_time = data['sub_update_time']
    #     sub_url = data['sub_url']

    #     db.session.add(report)
    #     db.session.commit()
    #     proxy_map = {p.name: p.id for p in Proxy.query.all()}

    #     for name, ping in data['pings']:
    #         detail = ReportDetail()
    #         detail.report_id = report.id
    #         detail.proxy_id = proxy_map.get(name, -1)
    #         del proxy_map[name]
    #         if detail.proxy_id < 0:
    #             print("Error. Proxy not found!")
    #             continue
    #         detail.ping = ping
    #         db.session.add(detail)
    #     db.session.commit()

    @ route('/clash/<typ>.yml', methods=["GET", "HEAD"])
    @ route('/clash/<meta_or_normal>/<typ>.yml', methods=["GET", "HEAD"])
    @login_required(roles={Role.user})
    def clash_config_imp(self, meta_or_normal="normal", typ="all.yml"):
        mode = request.args.get("mode")
        if meta_or_normal == 'meta' and not hconfig(ConfigEnum.sub_full_clash_meta_enable):
            return 'The Clash meta subscription is disabled'
        elif meta_or_normal == 'normal' and not hconfig(ConfigEnum.sub_full_clash_enable):
            return 'The Clash subscription is disabled'

        c = get_common_data(g.account.uuid, mode)

        hash_rnd = random.randint(0, 1000000)  # hash(f'{c}')
        if request.method == 'HEAD':
            resp = ""
        else:
            resp = render_template(
                'clash_config.yml', typ=typ, meta_or_normal=meta_or_normal, **c, hash=hash_rnd)

        return add_headers(resp, c)

    @ route('/full-singbox.json', methods=["GET", "HEAD"])
    @login_required(roles={Role.user})
    def full_singbox_imp(self):
        # if not hconfig(ConfigEnum.sub_full_singbox_enable):
        #     return 'The Full Singbox subscription is disabled'

        mode = "new"  # request.args.get("mode")
        c = get_common_data(g.account.uuid, mode)
        # response.content_type = 'text/plain';
        if request.method == 'HEAD':
            resp = ""
        else:
            resp = hutils.proxy.singbox.configs_as_json(**c)

        return add_headers(resp, c, 'application/json')

    @ route('/singbox.json', methods=["GET", "HEAD"])
    @login_required(roles={Role.user})
    def singbox_ssh_imp(self):
        if not hconfig(ConfigEnum.ssh_server_enable):
            return "The SSH server is disabled"
        # elif not hconfig(ConfigEnum.sub_singbox_ssh_enable):
        #     return "The Singbox: SSH subscription is disabled"

        mode = "new"  # request.args.get("mode")
        c = get_common_data(g.account.uuid, mode)
        # response.content_type = 'text/plain';
        if request.method == 'HEAD':
            resp = ""
        else:
            resp = render_template('singbox_config.json', **c, host_keys=hutils.proxy.get_ssh_hostkeys(get_hconfigs(),True),
                                   ssh_client_version=watashi.get_ssh_client_version(user), ssh_ip=hutils.network.get_direct_host_or_ip(4), base64=False)

        return add_headers(resp, c)

    @route('/all.txt', methods=["GET", "HEAD"])
    @login_required(roles={Role.user})
    def links_imp(self, base64=False):
        '''Returns subscription links (base64 or not)'''
        mode = "new"  # request.args.get("mode")
        base64 = base64 or request.args.get("base64", "").lower() == "true"
        # if base64 and not hconfig(ConfigEnum.sub_full_links_b64_enable):
        #     return 'The Subscription link b64 is disabled'
        # if not base64 and not hconfig(ConfigEnum.sub_full_links_enable):
        #     return 'The Subscription link is disabled'

        c = get_common_data(g.account.uuid, mode)
        # response.content_type = 'text/plain';
        if request.method == 'HEAD':
            resp = ""
        else:
            # render_template('all_configs.txt', **c, base64=hutils.encode.do_base_64)
            resp = hutils.proxy.xray.make_v2ray_configs(c['domains'], c['user'], c['expire_days'], c['ip_debug'])

        if base64:
            resp = hutils.encode.do_base_64(resp)
        return add_headers(resp, c)

    @ route("/offline.html")
    @login_required(roles={Role.user})
    def offline():
        return f"Not Connected <a href='{watashi.get_account_panel_link(g.account, request.host)}'>click for reload</a>"

    # backward compatiblity
    @route("/admin/<path:path>")
    @login_required()
    def admin(self, path):
        return ""


# def do_base_64(str):
#     import base64
#     resp = base64.b64encode(f'{str}'.encode("utf-8"))
#     return resp.decode()


# @cache.cache(ttl=300)
# watashi v12.2.85: both the customer page and the configs page need these,
# so the walking lives here instead of inside one view. The tunnel files are
# drawn as cards beside the other subscription cards now, and every single
# link inside the subscription can be copied on its own.
# watashi v12.2.130ai: AmneziaWG travels over udp to this server itself, so a
# cdn, worker or relay domain can never carry it and no file is offered. The
# page says so rather than showing an empty list.
def ws_tunnel_note(c) -> str:
    try:
        if not hconfig(ConfigEnum.amnezia_enable):
            return ''
        for d in (c.get('domains') or []):
            if getattr(d, 'mode', None) == DomainType.direct:  # watashi v12.2.130aj
                return ''
        return str(_('AmneziaWG needs a domain that points straight at the server. This account only has CDN or relay domains, so no AmneziaWG file can be built. Ask your provider for a direct domain.'))
    except Exception:
        return ''


def tunnel_rows(c) -> list:
    '''One row per WireGuard or AmneziaWG file of this account.'''
    rows = []
    for proto, app in ((ProxyProto.wireguard, 'WireGuard'), (ProxyProto.amnezia, 'AmneziaWG')):
        seen = 0
        try:
            found = hutils.proxy.get_valid_proxies(c['domains'], only_tunnels=True)
        except Exception:
            found = []
        for pinfo in found:
            if pinfo['proto'] != proto:
                continue
            if proto == ProxyProto.amnezia:
                conf = hutils.proxy.wireguard.generate_amnezia_config(pinfo)
            else:
                conf = hutils.proxy.wireguard.generate_wireguard_config(pinfo)
            seen += 1
            rows.append({'app': app, 'name': f'{pinfo["extra_info"]} {pinfo["name"]}',
                         'conf': conf, 'file': f'{app.lower()}-{seen}.conf'})
    # watashi v12.2.112: mieru joins the files. Its own client reads the json
    # of the whole account, and a mihomo based client reads one link per
    # server, so both are offered instead of one of them.
    try:
        found = hutils.proxy.get_valid_proxies(c['domains'], only_tunnels=True)
    except Exception:
        found = []
    mierus = [p for p in found if p['proto'] == ProxyProto.mieru]
    seen = 0
    for pinfo in mierus:
        link = hutils.proxy.mieru.generate_mieru_simple_link(pinfo)
        if not link:
            continue
        seen += 1
        # watashi v12.2.130ao: the two mieru rows are different files, and the
        # card words in watashi_page.FILE_WORDS say so.
        rows.append({'app': 'Mieru', 'name': f'{pinfo["extra_info"]} {pinfo["name"]}',
                     'conf': link, 'file': f'mieru-{seen}.txt'})
    conf = hutils.proxy.mieru.generate_mieru_config(mierus)
    if conf:
        rows.append({'app': 'Mieru (json)', 'name': 'mieru client config',
                     'conf': conf, 'file': 'mieru.json'})
    return rows


def config_rows(c) -> list:
    '''Every link the subscription carries, so one of them can be taken alone.'''
    # watashi v12.2.85
    rows = []
    try:
        found = hutils.proxy.get_valid_proxies(c['domains'])
    except Exception:
        return rows
    for pinfo in found:
        try:
            link = hutils.proxy.xray.to_link(pinfo)
        except Exception:
            continue
        if not isinstance(link, str) or '://' not in link:
            continue
        rows.append({'name': f'{pinfo["extra_info"]} {pinfo["name"]}',
                     'kind': link.split('://', 1)[0].upper(),
                     'link': link})
    return rows


def draw_watashi_page(common, ua):
    '''Draws the page a customer sees when opening their own link.'''
    # watashi v12.2.130ap: one helper decides the language of every
    # customer page, so /configs and this page can never disagree.
    lang, picked = watashi_page.ws_lang_now(common.get('user'))  # watashi v12.3.44dev: with the design of the user page

    def draw():
        # watashi v12.2.130ao: the files are walked once and handed to the one
        # card builder. up_tunnels stays for the /configs page, which
        # still draws the raw list.
        tuns = tunnel_rows(common)  # watashi v12.2.85
        return render_template('watashi_user.html', **common, ua=ua,
                               up_tunnels=tuns,
                               **watashi_page.page_data(common, lang, tuns))

    body = None
    try:  # watashi v12.2.130ap
        from flask_babel import force_locale
        with force_locale(lang):
            body = draw()
    except Exception:
        body = None
    if body is None:
        body = draw()

    answer = make_response(body)
    if picked:
        answer.set_cookie('watashi_lang', picked, max_age=15552000, samesite='Lax')
    return answer


def get_domain_information(no_domain=False, filter_domain=None, alternative=None):
    domains = []
    default_asn = request.args.get("asn", '')
    if filter_domain:
        domain = filter_domain
        db_domain = Domain.query.filter(Domain.domain == domain).first() or Domain(
            domain=domain, mode=DomainType.direct, cdn_ip='', show_domains=[], child_id=0)
        domains = [db_domain]
    else:
        domain = alternative if not no_domain else None
        db_domain = Domain.query.filter(Domain.domain == domain).first()

        if not db_domain:
            parts = domain.split('.')  # TODO fix bug domain maybe null
            parts[0] = "*"
            domain_new = ".".join(parts)
            db_domain = Domain.query.filter(Domain.domain == domain_new).first()

        if not db_domain:
            db_domain = Domain(domain=domain, show_domains=[])
            hutils.flask.flash(_("This domain does not exist in the panel!" + domain))

        # what the writers read: the configs built on this domain itself, then
        # the ones of every domain ticked in its settings. Ticking nothing means
        # this domain alone. A sub link domain carries no config of its own, so
        # it hands out the ticked domains (every one when nothing is ticked).
        picked = [d for d in (db_domain.show_domains or []) if d.enable is not False]
        if db_domain.id is None:
            domains = Domain.query.filter(Domain.enable != False, Domain.sub_link_only != True).all()
        elif db_domain.sub_link_only or db_domain.enable is False:
            domains = picked or Domain.query.filter(Domain.enable != False, Domain.sub_link_only != True).all()
        else:
            domains = [db_domain] + [d for d in picked if d.id != db_domain.id]

    # a domain switched off on the Domains page is left out of every link and
    # config; the list the writers read has to follow the same rule, or the
    # subscription keeps handing out the configs of a domain nobody serves
    domains = [d for d in domains if d.enable is not False]
    if not domains:
        domains = Domain.query.filter(Domain.enable != False, Domain.sub_link_only != True).all()

    has_auto_cdn = False
    # for d in domains:
        # db.session.expunge(d)
        # d.has_auto_ip = False
        # if d.mode == DomainType.auto_cdn_ip or d.cdn_ip:
        #     has_auto_cdn = True
        #     d.has_auto_ip = d.mode == DomainType.auto_cdn_ip or (
        #         d.cdn_ip and "MTN" in d.cdn_ip)
        #     d.cdn_ip = hutils.network.auto_ip_selector.get_clean_ip(
        #         d.cdn_ip, d.mode == DomainType.auto_cdn_ip, default_asn)
            # print("autocdn ip mode ", d.cdn_ip)
        # if "*" in d.domain:
        #     d.domain = d.domain.replace("*", hutils.random.get_random_string(5, 15))

    if len(domains) == 0:
        domains = [Domain(id=0, domain=alternative, mode=DomainType.direct, cdn_ip='', show_domains=[], child_id=0)]
        # domains[0].has_auto_ip = True

    # watashi v12.2.130at: the list handed to the writers is already in the
    # admin's order, so the pages that read it before the writers do - the
    # account page and the config list - show the same order as the links.
    from watashipanel.models.domain import ws_sort_domains
    domains = ws_sort_domains(domains)

    return domains, db_domain, has_auto_cdn


def get_common_data(user_uuid, mode, no_domain=False, filter_domain=None):
    '''Usable for user account'''
    # uuid_secret=str(uuid.UUID(user_secret))
    domains, db_domain, has_auto_cdn = get_domain_information(no_domain, filter_domain, request.host)

    domain = db_domain.domain
    user: User = g.account if g.account.uuid == user_uuid else User.by_uuid(f'{user_uuid}')
    if user is None:
        abort(401, "Invalid User")

    package_mode_dic = {
        UserMode.daily: 1,
        UserMode.weekly: 7,
        UserMode.monthly: 30

    }

    expire_days = user.remaining_days
    reset_days = user.days_to_reset()
    if reset_days >= expire_days:
        reset_days = 1000

    expire_s = int((datetime.date.today() + datetime.timedelta(days=expire_days) - datetime.date(1970, 1, 1)).total_seconds())

    user_ip = hutils.network.auto_ip_selector.get_real_user_ip()
    asn = hutils.network.auto_ip_selector.get_asn_short_name(user_ip)
    profile_title = f'{db_domain.alias or db_domain.domain} {user.name}'
    # watashi v12.3.44dev: an admin who picked "Name and user name" in the user
    # page designer has the apps show their name instead of the address
    try:
        design = watashi_page.design_of(user)
        if design.get('app_title') == 'brand' and design.get('brand'):
            profile_title = f"{design['brand']} {user.name}"
    except Exception as err:
        from loguru import logger  # watashi v12.3.44dev
        logger.warning(f'watashi: the profile name of the design could not be read: {err}')
    profile_url = watashi.get_account_panel_link(user, request.host)
    if has_auto_cdn and asn != 'unknown':
        profile_title += f" {asn}"

    return {
        # 'direct_host':direct_host,
        'profile_title': profile_title,
        'user': user,
        'user_activate': user.is_active,
        'domain': domain,
        'mode': mode,
        'fake_ip_for_sub_link': datetime.datetime.now().strftime(f"%H.%M--%Y.%m.%d.time:%H%M"),
        'usage_limit_b': int(user.usage_limit_GB * 1024 * 1024 * 1024),
        'usage_current_b': int(user.current_usage_GB * 1024 * 1024 * 1024),
        'expire_s': expire_s,
        'expire_days': expire_days,
        'expire_rel': hutils.convert.format_timedelta(datetime.timedelta(days=expire_days)),
        'reset_day': reset_days,
        'hconfigs': get_hconfigs(),
        'hdomains': Domain.modes_and_domains(),
        'ConfigEnum': ConfigEnum,
        'link_maker': hutils.proxy,
        'domains': domains,
        "bot": g.get('bot', None),
        "db_domain": db_domain,
        "telegram_enable": watashi.is_telegram_proxy_enable(domains),
        "ip": user_ip,
        "ip_debug": hutils.network.auto_ip_selector.get_real_user_ip_debug(user_ip),
        "asn": asn,
        "country": hutils.network.auto_ip_selector.get_country(user_ip),
        'has_auto_cdn': has_auto_cdn,
        'profile_url': profile_url
    }


def add_headers(res, c, mimetype="text/plain", filename=None):
    # Device (HWID) limit enforcement: hide the subscription (404) when blocked.
    from watashipanel.panel import hwid_limit
    if not hwid_limit.enforce(c.get('user')):
        if getattr(g, 'hwid_not_supported', False):
            msg = "App_Not_Supported_For_Device_Limit"
        elif getattr(g, 'hwid_max_reached', False):
            msg = "Device_Limit_Reached"
        else:
            msg = "Device_Limit_Enforced"
            
        dummy_url = f"vless://00000000-0000-0000-0000-000000000000@127.0.0.1:443?encryption=none&security=none&type=tcp#{msg}"
        if mimetype == "application/x-v2ray-dict" or "base64" in mimetype or (isinstance(res, str) and not res.startswith("vless://") and not res.startswith("vmess://") and not res.startswith("trojan://") and not "://" in res):
            # Assume base64
            res = hutils.encode.do_base_64(dummy_url)
        else:
            res = dummy_url

    resp = Response(res)
    resp.mimetype = mimetype
    resp.headers['Subscription-Userinfo'] = f"upload=0;download={c['usage_current_b']};total={c['usage_limit_b']};expire={c['expire_s']}"
    resp.headers['profile-web-page-url'] = request.base_url.rsplit('/', 1)[0].replace("http://", "https://") + "/"
    # resp.headers['test-url'] = f"http://127.0.0.1:90/{hconfig(ConfigEnum.proxy_path_client)}/generate_204"
    # resp.headers['test-url'] = f"http://{request.host}/{hconfig(ConfigEnum.proxy_path_client)}/generate_204"
    # resp.headers['test-url'] = "http://connectivitycheck.gstatic.com/generate_204"

    # watashi v12.3.44dev: the support link of the user's admin (it falls back on
    # the owner's, which is the branding site setting)
    try:
        support = watashi_page.design_of(c.get('user')).get('support') or ''
    except Exception:
        support = ''
    support = support or hconfig(ConfigEnum.branding_site)
    if support and not str(support).isascii():
        import urllib.parse  # a header carries latin-1 only
        support = urllib.parse.quote(str(support), safe=":/?#[]@!$&'()*+,;=%~")
    if support:
        resp.headers['support-url'] = support
    resp.headers['profile-update-interval'] = 1
    # watashi: tunnel separation v12.2.59 - tunnels are handed over as a file
    if filename:
        resp.headers['content-disposition'] = f'attachment; filename="{filename}"'
    # resp.headers['content-disposition']=f'attachment; filename="{c["db_domain"].alias or c["db_domain"].domain} {c["user"].name}"'

    resp.headers['profile-title'] = 'base64:' + hutils.encode.do_base_64(c['profile_title'])
    
    # Prevent caching by CDNs (e.g. Cloudflare) so that clients receive updated configs
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '0'

    from watashipanel.panel import hwid_limit
    resp = hwid_limit.apply_response_headers(resp)
    return resp
