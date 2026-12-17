# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from enum import auto
import ipaddress
import re
from typing import Dict, List
from flask import request

from sqlalchemy.orm import backref
from strenum import StrEnum


from watashipanel.database import db
from watashipanel.models.config import hconfig
from .child import Child
from watashipanel.models.config_enum import ConfigEnum


class DomainType(StrEnum):
    direct = auto()
    sub_link_only = auto()
    cdn = auto()
    auto_cdn_ip = auto()
    relay = auto()
    worker = auto()
    fake = auto()

    reality = auto() #deprecated
    special_reality_tcp = auto()
    special_reality_xhttp = auto()
    special_reality_grpc = auto()
    old_xtls_direct = auto() #deprecated
    # special_shadowtls = auto()

    # fake_cdn = "fake_cdn"
    # telegram_faketls = "telegram_faketls"
    # ss_faketls = "ss_faketls"


ShowDomain = db.Table('show_domain',
                      db.Column('domain_id', db.Integer, db.ForeignKey('domain.id'), primary_key=True),
                      db.Column('related_id', db.Integer, db.ForeignKey('domain.id'), primary_key=True)
                      )



class Domain(db.Model):
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    child_id = db.Column(db.Integer, db.ForeignKey('child.id'), default=0)
    domain = db.Column(db.String(200), nullable=True, unique=False)
    alias = db.Column(db.String(200))
    sub_link_only = db.Column(db.Boolean, nullable=False, default=False)
    mode = db.Column(db.Enum(DomainType), nullable=False, default=DomainType.direct)
    cdn_ip = db.Column(db.Text(2000), nullable=True, default='')
    # port_index=db.Column(db.Integer, nullable=True, default=0)
    grpc = db.Column(db.Boolean, nullable=True, default=False)
    servernames = db.Column(db.String(1000), nullable=True, default='')
    # show_all=db.Column(db.Boolean, nullable=True)
    show_domains = db.relationship('Domain', secondary=ShowDomain,
                                   primaryjoin=id == ShowDomain.c.domain_id,
                                   secondaryjoin=id == ShowDomain.c.related_id,
                                   backref=backref('showed_by_domains', lazy='dynamic')
                                   )
    download_domain_id= db.Column(db.Integer, db.ForeignKey('domain.id', ondelete='SET NULL'), default=None,nullable=True)
    download_domain = db.relationship('Domain',remote_side=[id],    foreign_keys=[download_domain_id])
    extra_params = db.Column(db.String(200), nullable=True, default='')
    resolve_ip= db.Column(db.Boolean, nullable=True, default=False)
    # watashi: an admin can switch a domain off instead of deleting it.
    # An older database has no such column, so a missing value counts as on.
    enable = db.Column(db.Boolean, nullable=True, default=True)
    # watashi v12.2.130at: the place this domain takes in the list. The admin
    # arranges it on the domains page and every subscription is written in the
    # same order. A database that never saw this column, and a domain that was
    # never arranged, both read as nothing, which counts as the far end.
    sort_order = db.Column(db.Integer, nullable=True, default=0)
    # watashi v12.3.57dev: the proxy names this domain delivers. An empty (or
    # missing) list means every enabled proxy, which is what panels before
    # this column always did.
    allowed_proxies = db.Column(db.Text, nullable=True, default=None)
    # watashi v12.3.66dev: a domain that belongs to a node of the Nodes page.
    # It is listed on the Domains page with a badge, never feeds a normal
    # config, and only the node's own multi-location configs use it.
    node_owner = db.Column(db.String(32), nullable=True, default='')

    def __repr__(self):
        return f'{self.domain}'

    def get_allowed_proxies(self):
        return [x.strip() for x in str(self.allowed_proxies or '').split(',') if x.strip()]

    def get_cdn_ips_parsed(self):
        ips = re.split('[ \t\r\n;,]+', self.cdn_ip.strip())
        res = set()
        for ip in ips:
            try:
                res.add(ipaddress.ip_address(ip))
            except ValueError:
                # watashi v12.2.60: a bad address in the list is still skipped,
                # but a real failure is no longer swallowed along with it
                pass
        return res

    def to_dict(self, dump_ports=False, dump_child_id=False):
        data = {
            'domain': self.domain.lower(),
            'mode': self.mode,
            'alias': self.alias,
            'sub_link_only': self.sub_link_only,
            'child_unique_id': self.child.unique_id if self.child else '',  # type: ignore
            'cdn_ip': self.cdn_ip,
            'servernames': self.servernames,
            'grpc': self.grpc,
            'download_domain':self.download_domain.domain if self.download_domain else "",
            'show_domains': [dd.domain for dd in self.show_domains],  # type: ignore
            "resolve_ip":self.resolve_ip,
            # watashi v12.2.130at: the order travels with a backup, otherwise a
            # restore would put every domain back in the order of its id.
            'sort_order': int(self.sort_order or 0),
            # watashi v12.3.57dev: which proxies this domain hands out ('' = all)
            'allowed_proxies': ','.join(self.get_allowed_proxies()),
            # watashi v12.3.66dev: '' for the panel's own domains, the node
            # name for a domain that only that node's configs use
            'node_owner': str(self.node_owner or ''),
        }
        if dump_child_id:
            data['child_id'] = self.child_id
        if dump_ports:
            data["internal_port_hysteria2"] = self.internal_port_hysteria2
            data["internal_port_tuic"] = self.internal_port_tuic
            data["internal_port_special"] = self.internal_port_special
            data["internal_port_mieru"] = self.internal_port_mieru
            data["internal_port_naive"] = self.internal_port_naive
            data["internal_port_amnezia"] = self.internal_port_amnezia
            data["internal_port_anytls"] = self.internal_port_anytls
            data["internal_port_snell"] = self.internal_port_snell
            data["need_valid_ssl"] = self.need_valid_ssl

        return data

    @staticmethod
    def from_schema(schema):
        return schema.dump(Domain())

    def to_schema(self):
        domain_dict = self.to_dict()
        # watashi v12.2.130at: the parent is told everything but the place. The
        # schema on the parent side only knows the names it was written with,
        # and a parent running an older panel would refuse a whole sync over
        # one name it does not know. Which domain comes first is a decision of
        # this node anyway, and the backup still carries it.
        domain_dict.pop('sort_order', None)
        # watashi v12.3.57dev: same reason as sort_order — a parent on an older
        # panel would refuse the whole sync over a name it does not know. The
        # backup still carries it, and the node reads its own column.
        domain_dict.pop('allowed_proxies', None)
        domain_dict.pop('node_owner', None)
        from watashipanel.panel.commercial.restapi.v2.parent.schema import DomainSchema
        return DomainSchema().load(domain_dict)


    def auto_cdn_ip(self):
        from watashipanel import hutils
        if self.cdn_ip:
            return hutils.network.auto_ip_selector.get_clean_ip(self.cdn_ip)
        return None

    @property
    def need_valid_ssl(self):
        return self.mode in [DomainType.direct, DomainType.cdn, DomainType.worker, DomainType.relay, DomainType.auto_cdn_ip, DomainType.old_xtls_direct, DomainType.sub_link_only]

    @property
    def port_index(self):
        return self.id

    @property
    def internal_port_hysteria2(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        # TODO: check validity of the range of the port
        # print("child_id",self.child_id)
        return int(hconfig(ConfigEnum.hysteria_port, self.child_id) or 443) + self.port_index

    @property
    def internal_port_tuic(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        # TODO: check validity of the range of the port
        return int(hconfig(ConfigEnum.tuic_port, self.child_id) or 443) + self.port_index

    # watashi v12.2.101: every listener of these two shifts by port_index the
    # same way hysteria2 and tuic do, so two domains on one box never fight
    # over the same port.
    @property
    def internal_port_anytls(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        return int(hconfig(ConfigEnum.anytls_port, self.child_id) or 443) + self.port_index

    @property
    def internal_port_snell(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        return int(hconfig(ConfigEnum.snell_port, self.child_id) or 443) + self.port_index

    @property
    def internal_port_mieru(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        # TODO: check validity of the range of the port
        return int(hconfig(ConfigEnum.mieru_port, self.child_id) or 443) + self.port_index

    @property
    def internal_port_naive(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        # TODO: check validity of the range of the port
        return int(hconfig(ConfigEnum.naive_port, self.child_id) or 443) + self.port_index

    @property
    def internal_port_amnezia(self):
        if self.mode not in [DomainType.direct, DomainType.relay, DomainType.fake]:
            return 0
        # watashi v12.2.130u: every other protocol here runs inside a core that
        # is given one listener per domain, which is what port_index is
        # for. AmneziaWG is a single awg-quick interface with one
        # ListenPort, written from amnezia_port alone, so adding the index
        # here sent every config on a second or third domain to a port
        # nothing was listening on, and the firewall opened that same empty
        # port. The number now says what the daemon really does.
        return int(hconfig(ConfigEnum.amnezia_port, self.child_id) or 443)

    @property
    def internal_port_special(self):
        if self.mode != DomainType.reality and "special" not in self.mode.value:
            return 0
        # TODO: check validity of the range of the port
        return int(hconfig(ConfigEnum.special_port, self.child_id) or 443) + self.port_index

    @classmethod
    def by_mode(cls, mode: DomainType) -> List['Domain']:
        domains = Domain.query.filter(Domain.mode == mode, Domain.enable != False).all()
        if domains:
            return [d.domain for d in domains]
        return []

    @classmethod
    def modes_and_domains(cls) -> Dict[DomainType, List['Domain']]:
        return {mode: cls.by_mode(mode) for mode in DomainType}

    @classmethod
    def by_domain(cls, domain: str) -> 'Domain | None':
        return Domain.query.filter(Domain.domain == domain).first()

    @classmethod
    def get_panel_link(cls, child_id: int | None = None) -> str | None:
        if child_id is None:
            child_id = Child.current().id  # type: ignore
        domains = Domain.query.filter(Domain.mode.in_(
            [DomainType.direct, DomainType.cdn, DomainType.worker, DomainType.relay, DomainType.auto_cdn_ip, DomainType.old_xtls_direct, DomainType.sub_link_only]),
            Domain.child_id == child_id,
            Domain.enable != False,
            db.or_(Domain.node_owner == '', Domain.node_owner.is_(None))
        ).all()
        if not domains:
            # nothing is on: hand the first domain out so the panel still has
            # an address, rather than sending the pages to no link at all
            domains = Domain.query.filter(Domain.mode.in_(
                [DomainType.direct, DomainType.cdn, DomainType.worker, DomainType.relay, DomainType.auto_cdn_ip, DomainType.old_xtls_direct, DomainType.sub_link_only]),
                Domain.child_id == child_id,
                db.or_(Domain.node_owner == '', Domain.node_owner.is_(None))
            ).all()
        if not domains:
            return None
        return domains[0].domain

    @classmethod
    def get_domains(cls, always_add_ip=False, always_add_all_domains=False, include_sub_link_only=False) -> List['Domain']:
        from watashipanel import hutils
        domains = []
        # watashi v12.3.49dev: a sub-link-only domain is a signpost, never a
        # host. It only feeds the subscription picker, so it can never be the
        # answer here - the old "if some exist, use them alone" branch handed
        # the whole panel (cli export, panel links, tunnels) a domain that is
        # not allowed to carry a config.
        domains = db.session.query(Domain).filter(Domain.enable != False, Domain.child_id == Child.current().id, Domain.mode.notin_([DomainType.sub_link_only, DomainType.fake, DomainType.reality, DomainType.special_reality_tcp, DomainType.special_reality_xhttp, DomainType.special_reality_grpc]), db.or_(Domain.node_owner == '', Domain.node_owner.is_(None))).all()
        if not len(domains) or always_add_all_domains:
            domains = db.session.query(Domain).filter(Domain.enable != False, Domain.mode.notin_([DomainType.sub_link_only, DomainType.fake, DomainType.reality,DomainType.special_reality_tcp,DomainType.special_reality_xhttp,DomainType.special_reality_grpc]), db.or_(Domain.node_owner == '', Domain.node_owner.is_(None))).all()

        # watashi v12.3.63dev: a caller that builds LINKS (the panel links of
        # current.json, the user-page share links, the admin column, the cli
        # export) does want the sub-link-only domains - hiding them here is
        # what made every update since 49 report "my sub links turned into
        # cdn domains". Those callers pass include_sub_link_only=True and get
        # the sub-link-only domains first, exactly like the pre-49 order.
        # Config builders keep the default: no sub-link-only domain can
        # become a config, that guard from 49 stays intact.
        if include_sub_link_only:
            sub_only = db.session.query(Domain).filter(Domain.enable != False, Domain.child_id == Child.current().id, Domain.mode == DomainType.sub_link_only, db.or_(Domain.node_owner == '', Domain.node_owner.is_(None))).all()
            if sub_only:
                domains = sub_only + domains

        if len(domains) == 0 and request:
            domains = [Domain(domain=request.host)]  # type: ignore
        if len(domains) == 0 or always_add_ip:
            domains += [Domain(domain=hutils.network.get_ip_str(4))]  # type: ignore
        return domains

    @classmethod
    def add_or_update(cls, commit=True, child_id=0, **domain):
        dbdomain = Domain.query.filter(Domain.domain == domain['domain']).first()
        if not dbdomain:
            dbdomain = Domain(domain=domain['domain'])  # type: ignore
            db.session.add(dbdomain)
        dbdomain.child_id = child_id

        dbdomain.mode = domain['mode']
        if (str(domain.get('sub_link_only', False)).lower() == 'true'):
            dbdomain.mode = DomainType.sub_link_only
        dbdomain.cdn_ip = domain.get('cdn_ip', '')
        dbdomain.alias = domain.get('alias', '')
        dbdomain.grpc = domain.get('grpc', False)
        dbdomain.servernames = domain.get('servernames', '')
        dbdomain.resolve_ip=domain.get("resolve_ip",False)
        # watashi v12.2.130at: a file written before this round has no place in
        # it, and zero means the domain was never arranged.
        try:
            dbdomain.sort_order = int(domain.get('sort_order') or 0)
        except BaseException:
            dbdomain.sort_order = 0
        # watashi v12.3.57dev: the proxy whitelist of this domain. A missing or
        # empty value means every enabled proxy (the old behaviour).
        dbdomain.allowed_proxies = str(domain.get('allowed_proxies', '') or '')
        show_domains = domain.get('show_domains', [])
        dbdomain.show_domains = Domain.query.filter(Domain.domain.in_(show_domains)).all()
        dl_domain=domain.get("download_domain")
        if dl_domain:
            dbdldomain = Domain.query.filter(Domain.domain == dl_domain).first()
            if not dbdldomain:
                dbdldomain = Domain(domain=dl_domain)  # type: ignore
                db.session.add(dbdldomain)
                db.session.commit()
                dbdldomain=Domain.query.filter(Domain.domain == dl_domain).first()
            assert dbdldomain
            dbdomain.download_domain_id=dbdldomain.id
        if commit:
            db.session.commit()

    @classmethod
    def bulk_register(cls, domains, commit=True, remove=False, force_child_unique_id: str | None = None):
        from watashipanel.panel import watashi
        child_ids = {}
        for domain in domains:
            child_id = watashi.get_child(unique_id=force_child_unique_id)
            child_ids[child_id] = 1
            cls.add_or_update(commit=False, child_id=child_id, **domain)
        if remove and len(child_ids):
            dd = {d['domain']: 1 for d in domains}
            for d in Domain.query.filter(Domain.child_id.in_(child_ids)):
                if d.domain not in dd:
                    db.session.delete(d)

        if commit:
            db.session.commit()


def ws_domain_rank(domain):
    """watashi v12.2.130at: one sorting key, used by every list in the panel.

    A domain the admin has arranged carries 1, 2, 3 ... and comes first in that
    order. A domain that was never arranged carries nothing and keeps the order
    it always had, the order of its id, behind the arranged ones. So a panel
    where nobody touched the new handle behaves exactly as it did before.
    """
    try:
        place = int(getattr(domain, 'sort_order', 0) or 0)
    except BaseException:
        place = 0
    if place < 1:
        place = 1000000
    try:
        born = int(getattr(domain, 'id', 0) or 0)
    except BaseException:
        born = 0
    return (place, born)


def ws_sort_domains(domains):
    'The same list, in the order the admin arranged.'
    try:
        return sorted(list(domains or []), key=ws_domain_rank)
    except BaseException:
        return list(domains or [])
