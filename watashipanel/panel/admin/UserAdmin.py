# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
import re
from flask_admin.actions import action
from flask_admin import expose
import datetime
import random
import string
import uuid
from apiflask import abort
from flask_bootstrap import SwitchField, BooleanField
from flask_babel import gettext as __
from .adminlte import AdminLTEModelView
from wtforms.validators import NumberRange
from flask_babel import lazy_gettext as _
from flask import g, request, redirect, jsonify, session
from markupsafe import Markup
from sqlalchemy import desc, func
from flask_admin.contrib.sqla import form, filters as sqla_filters, tools
from watashipanel.hutils.flask import hurl_for
from wtforms.validators import Regexp, ValidationError
from flask import current_app
from urllib.parse import parse_qsl, urlencode, urlsplit


# watashi v12.2.130ac: every save on the users page used to answer with the bare
# list address, which threw away the page number and the search box. An
# admin who renewed somebody on page 5, or who searched for one person and
# edited them, landed back on page 1 with an empty search and had to find
# their place again. The list state travels with the form in ws_return and
# comes back here; the referrer is the fallback for anything posted
# without it. Only the arguments the list itself understands are kept, so
# nothing else can be smuggled into the redirect.
WS_LIST_ARGS = ('page', 'page_size', 'sort', 'desc', 'search')


def ws_list_url():
    base = hurl_for("flask.user.index_view")
    raw = ''
    try:
        raw = (request.form.get('ws_return') or '').strip()
    except Exception:
        raw = ''
    if not raw:
        try:
            raw = urlsplit(request.referrer or '').query
        except Exception:
            raw = ''
    if not raw:
        return base
    keep = []
    try:
        for key, value in parse_qsl(raw.lstrip('?'), keep_blank_values=False):
            # watashi v12.2.130aw: the filters of the toolbar are all named
            # ws_something, and none of them was on the list above, so a save
            # with a filter on came back to the whole list. ws_return is the
            # carrier itself and must never travel inside what it carries.
            wanted = (key in WS_LIST_ARGS
                      or key.startswith('flt')
                      or (key.startswith('ws_') and key != 'ws_return'))
            if wanted:
                keep.append((key, value))
    except Exception:
        return base
    if not keep:
        return base
    return base + ('&' if '?' in base else '?') + urlencode(keep)

import watashipanel
from watashipanel.models import *
from watashipanel.models.admin import WS_ONE_GIG  # watashi v12.2.130bp
from watashipanel.drivers import user_driver
from watashipanel.panel import watashi, custom_widgets
from watashipanel.auth import login_required
from watashipanel import hutils


# ---- extra list filters and ordering (users page toolbar) ----

WS_ONLINE_WINDOW = 120  # seconds; matches the "online now" badge in the list
WS_SORT_KEYS = ('name', 'status', 'mode', 'usage', 'usage_pct', 'days',
                'expire', 'online', 'uuid')
WS_STATUS_ORDER = {'active': 0, 'expired': 1, 'banned': 2}
WS_MODE_ORDER = {'no_reset': 0, 'daily': 1, 'weekly': 2, 'monthly': 3}
WS_FAR = float(10 ** 9)  # sorts "never" and "unlimited" to one end


def ws_filter_args(args):
    """Read the toolbar filters out of the query string.

    Everything is optional and anything unparsable is ignored, so a hand edited
    URL can never break the page.
    """
    def text(key, default='all'):
        raw = (args.get(key) or '').strip()
        return raw or default

    def num(key):
        raw = (args.get(key) or '').strip()
        if not raw:
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    status = text('ws_status')
    mode = text('ws_mode')
    note = text('ws_note')
    sort = text('ws_sort', '')
    f = {
        'status': status if status in ('all', 'active', 'expired', 'banned') else 'all',
        'mode': mode if mode in ('all',) + tuple(WS_MODE_ORDER) else 'all',
        'note': note if note in ('all', 'with', 'without') else 'all',
        'online': text('ws_online', '') in ('1', 'true', 'on', 'yes'),
        'usage_min': num('ws_usage_min'),
        'usage_max': num('ws_usage_max'),
        'days_min': num('ws_days_min'),
        'days_max': num('ws_days_max'),
        'sort': sort if sort in WS_SORT_KEYS else '',
        'dir': 'desc' if text('ws_dir', 'asc') == 'desc' else 'asc',
    }
    f['count'] = ws_filter_count(f)
    return f


def ws_filter_count(f):
    """How many filters the user has switched on, for the toolbar badge."""
    n = 0
    for key in ('status', 'mode', 'note'):
        if f.get(key, 'all') != 'all':
            n += 1
    if f.get('online'):
        n += 1
    if f.get('usage_min') is not None or f.get('usage_max') is not None:
        n += 1
    if f.get('days_min') is not None or f.get('days_max') is not None:
        n += 1
    return n


def ws_has_custom_list(f):
    """True when we must take over listing instead of the stock query."""
    return bool(f.get('count')) or f.get('sort') in WS_SORT_KEYS


def ws_user_status(user):
    if not getattr(user, 'enable', True):
        return 'banned'
    try:
        return 'active' if user.is_active else 'expired'
    except Exception:
        return 'expired'


def ws_usage_percent(user):
    try:
        limit = float(user.usage_limit_GB or 0)
        used = float(user.current_usage_GB or 0)
    except Exception:
        return 0.0
    if limit <= 0:
        return 0.0
    return (used / limit) * 100.0


def ws_seconds_since_online(user):
    """Seconds since the last connection, or None when never seen."""
    stamp = getattr(user, 'last_online', None)
    if not stamp:
        return None
    try:
        if stamp.year <= 1:  # the datetime.min placeholder means never
            return None
        delta = (datetime.datetime.now() - stamp).total_seconds()
    except Exception:
        return None
    return max(0.0, float(delta))


def ws_expire_order(user):
    """A sortable moment for the expiry column.

    Unlimited packages and packages whose clock has not started have no date,
    so they are pushed to the far end instead of being compared to a real one.
    """
    days = getattr(user, 'package_days', None)
    start = getattr(user, 'start_date', None)
    if days is None or not start:
        return WS_FAR
    try:
        return float((start + datetime.timedelta(days=days)).toordinal())
    except Exception:
        return WS_FAR


def ws_filter_users(users, f):
    kept = []
    for user in users:
        if f['status'] != 'all' and ws_user_status(user) != f['status']:
            continue
        if f['mode'] != 'all' and str(getattr(user, 'mode', '') or '') != f['mode']:
            continue
        if f['note'] != 'all':
            note = str(getattr(user, 'comment', '') or '').strip()
            if f['note'] == 'with' and not note:
                continue
            if f['note'] == 'without' and note:
                continue
        if f['online']:
            seen = ws_seconds_since_online(user)
            if seen is None or seen > WS_ONLINE_WINDOW:
                continue
        if f['usage_min'] is not None or f['usage_max'] is not None:
            pct = ws_usage_percent(user)
            if f['usage_min'] is not None and pct < f['usage_min']:
                continue
            if f['usage_max'] is not None and pct > f['usage_max']:
                continue
        if f['days_min'] is not None or f['days_max'] is not None:
            days = ws_remaining_days(user)
            if f['days_min'] is not None and days < f['days_min']:
                continue
            if f['days_max'] is not None and days > f['days_max']:
                continue
        kept.append(user)
    return kept


def ws_sort_value(user, key):
    """One comparable value per row; name breaks ties so paging stays stable."""
    name = str(getattr(user, 'name', '') or '').strip().lower()
    if key == 'name':
        return (name, '')
    if key == 'uuid':
        return (str(getattr(user, 'uuid', '') or ''), name)
    if key == 'status':
        return (float(WS_STATUS_ORDER.get(ws_user_status(user), 9)), name)
    if key == 'mode':
        mode = str(getattr(user, 'mode', '') or '')
        return (float(WS_MODE_ORDER.get(mode, 9)), name)
    if key == 'usage':
        try:
            return (float(getattr(user, 'current_usage', 0) or 0), name)
        except (TypeError, ValueError):
            return (0.0, name)
    if key == 'usage_pct':
        return (ws_usage_percent(user), name)
    if key == 'days':
        return (ws_remaining_days(user), name)
    if key == 'expire':
        return (ws_expire_order(user), name)
    if key == 'online':
        seen = ws_seconds_since_online(user)
        return (WS_FAR if seen is None else seen, name)
    return (name, '')


def ws_sort_users(users, f):
    key = f.get('sort')
    if key not in WS_SORT_KEYS:
        return list(users)
    return sorted(users, key=lambda u: ws_sort_value(u, key),
                  reverse=(f.get('dir') == 'desc'))


def ws_page_slice(users, page, page_size):
    try:
        page = int(page or 0)
    except (TypeError, ValueError):
        page = 0
    try:
        page_size = int(page_size or 20)
    except (TypeError, ValueError):
        page_size = 20
    if page < 0:
        page = 0
    if page_size <= 0:
        page_size = 20
    start = page * page_size
    return users[start:start + page_size]


WS_ADMIN_ROLES = {
    'super_admin': _('Owner'),
    'admin': _('Admin'),
    'agent': _('Agent'),
}


def ws_can(cap):
    from watashipanel.models.admin_perms import ws_can as _ws_can
    return _ws_can(cap)


def ws_deny_text(cap):
    if cap == 'user_delete':
        return _('You are not allowed to delete users.')
    if cap == 'user_reset':
        return _('You are not allowed to reset users.')
    return _('You are not allowed to change users.')


# watashi v12.3.65dev: the Advanced Tools modal writes these defaults and the
# create-user forms read them, so an admin sets "0 GB / 30 days" once instead of
# retyping it on every user. They live in the database, not in one browser.
WS_USER_DEFAULT_KEYS = {
    'volume': ('ws_default_volume', 0.0),
    'days': ('ws_default_days', 30),
    'hwid': ('ws_default_hwid', 0),
    'bulk_prefix': ('ws_default_bulk_prefix', ''),
    'bulk_name_mode': ('ws_default_bulk_name_mode', 'random_alnum'),
    'bulk_count': ('ws_default_bulk_count', 10),
    'bulk_volume': ('ws_default_bulk_volume', 0.0),
    'bulk_days': ('ws_default_bulk_days', 30),
    'bulk_hwid': ('ws_default_bulk_hwid', 0),
}


def ws_number(raw, fallback=0.0):
    try:
        return float(str(raw).strip().replace(',', '.') or fallback)
    except (TypeError, ValueError):
        return fallback


def ws_user_defaults():
    from watashipanel.models import WsSetting
    out = {}
    for name, (key, fallback) in WS_USER_DEFAULT_KEYS.items():
        raw = WsSetting.get(key, '')
        try:
            if isinstance(fallback, float):
                out[name] = float(raw) if raw != '' else fallback
            elif isinstance(fallback, int):
                out[name] = int(float(raw)) if raw != '' else fallback
            else:
                out[name] = raw if raw != '' else fallback
        except (TypeError, ValueError):
            out[name] = fallback
    return out


def ws_remaining_days(user, today=None):
    today = today or datetime.date.today()
    days = int(user.package_days or 0)
    if not user.start_date:
        return days
    return days - (today - user.start_date).days


# watashi v12.3.81dev: the suffix bulk create appends after the prefix is now
# the admin's choice — random letters+digits, random digits, or plain counting.
WS_BULK_NAME_MODES = ('random_alnum', 'random_digits', 'seq_digits', 'seq_alnum')


def ws_bulk_names(prefix, count, mode):
    from watashipanel.models import User
    base = (prefix or '').strip()[:32] or 'User'
    if mode not in WS_BULK_NAME_MODES:
        mode = 'random_alnum'
    try:
        safe = base.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        taken = {row[0] for row in User.query.with_entities(User.name)
                 .filter(User.name.like(safe + '\\_%', escape='\\')).all()}
    except Exception:
        taken = {row[0] for row in User.query.with_entities(User.name).all()}
    names = []
    if mode in ('random_alnum', 'random_digits'):
        while len(names) < count:
            if mode == 'random_alnum':
                suffix = uuid.uuid4().hex[:4]
            else:
                suffix = '%04d' % random.randint(0, 9999)
            candidate = f'{base}_{suffix}'
            if candidate in taken:
                continue
            taken.add(candidate)
            names.append(candidate)
    else:
        index = 0
        while len(names) < count:
            if mode == 'seq_digits':
                candidate = f'{base}_{index + 1}'
            else:
                # a1..a99, then b1..b99: letters and numbers, both in order
                candidate = f'{base}_{string.ascii_lowercase[(index // 99) % 26]}{(index % 99) + 1}'
            index += 1
            if candidate in taken:
                continue
            taken.add(candidate)
            names.append(candidate)
    return names


class UserAdmin(AdminLTEModelView):
    column_default_sort = ('id', False)  # Sort by username in ascending order

    column_sortable_list = ["is_active", "name", "current_usage", 'mode', "remaining_days", "comment", 'last_online', "uuid"]
    column_searchable_list = ["uuid", "name"]
    @property
    def can_create(self):
        from watashipanel.models.admin_perms import ws_can
        return ws_can('user_add')

    @property
    def can_edit(self):
        from watashipanel.models.admin_perms import ws_can
        return ws_can('user_edit')

    @property
    def can_delete(self):
        from watashipanel.models.admin_perms import ws_can
        return ws_can('user_delete')

    column_list = ["is_active", "name", "UserLinks", "current_usage", "remaining_days", "comment", "last_online", "mode", "admin", "uuid"]
    column_editable_list = ["comment", "name", "uuid"]
    form_extra_fields = {
        'reset_days': SwitchField(_("Reset package days"), default=False),
        'reset_usage': SwitchField(_("Reset package usage"), default=False),
        # 'disable_user': SwitchField(_("Disable User"))
    }
    list_template = 'users_list.html'
# "max_ips",
    form_columns = ["name","comment", "usage_limit", "reset_usage", "hwid_limit", "hwid_enforce", "hwid_disabled", "package_days", "reset_days", "mode", "uuid", "enable"]
    # form_excluded_columns = ['current_usage', 'monthly', 'telegram_id', 'last_online', 'expiry_time', 'last_reset_time', 'current_usage_GB',
    #  'start_date', 'added_by', 'admin', 'details', 'max_ips', 'ed25519_private_key', 'ed25519_public_key', 'username', 'password']
    page_size = 20
    # edit_modal=True
    # create_modal=True
    # column_display_pk = True
    # can_export = True
    # form_overrides = dict(monthly=SwitchField)
    form_overrides = {
        'start_date': custom_widgets.DaysLeftField,
        'mode': custom_widgets.EnumSelectField,
        'usage_limit': custom_widgets.UsageField
    }

    # form_overrides = dict(expiry_time=custom_widgets.DaysLeftField,last_reset_time=custom_widgets.LastResetField)
    form_widget_args = {
        'current_usage_GB': {'min': '0'},
        'usage_limit_GB': {'min': '0'},
        'current_usage': {'min': '0'},
        'usage_limit': {'min': '0', 'step': 'any'},  # watashi v12.2.65: half a gig is a real number

    }
    form_args = {
        'hwid_limit': {
            'validators': [NumberRange(min=0, max=10000)],
            'label': _('Device limit'),
            'description': _('0 = use global default; >0 = max devices for this user')
        },
        'hwid_enforce': {  # watashi v12.2.71
            'label': _('Enforce device limit'),
            'description': _('When this is on, the device limit applies to this user even if the global switch is off.')
        },
        'hwid_disabled': {
            'label': _('Bypass Device Limit'),
            'description': _('If enabled, this user is exempt from device limit restrictions.')
        },
        'mode': {'enum': UserMode},
        'uuid': {
            'validators': [Regexp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', message=__("Should be a valid uuid"))]
            #     'label': 'First Name',
            #     'validators': [required()]
        },
        
        # ,
        # 'expiry_time':{
        # "":'%Y-%m-%d'
        # }
    }
    # column_labels={'uuid':_("user.UUID")}
    # column_filters=["usage_limit_GB","current_usage_GB",'admin','is_active']

    column_labels = {
        "Actions": _("actions"),
        "name": _("user.name"),
        "UserLinks": _("user.user_links"),
        "usage_limit": _("user.usage_limit_GB"),
        "monthly": _("Reset every month"),
        "mode": _("Mode"),
        "admin": _("Added by"),
        "current_usage": _("user.current_usage_GB"),
        "start_date": _("Start Date"),
        "remaining_days": _("user.expiry_time"),
        "last_reset_time": _("user.last_reset_time"),
        "uuid": _("user.UUID"),
        "comment": _("Note"),
        'last_online': _('Last Online'),
        "package_days": _('Package Days'),
        "hwid_limit": _('Device limit'),
        "hwid_enforce": _('Enforce device limit'),  # watashi v12.2.71
        "hwid_disabled": _('Bypass Device Limit'),
        "enable": _('Enable'),
        "is_active": _('Active'),
        # Watashi v12.2.34b: the label of the removed log column went too.
    }
    
    can_set_page_size = True

    def search_placeholder(self):
        return f"{_('search')} {_('user.UUID')} {_('user.name')}"
    # def get_column_name(self,field):
    #         return "x"
    #  return column_labels[field]
    column_descriptions = dict(
        # name=_'just for remembering',
        # usage_limit_GB="in GB",
        # current_usage_GB="in GB"
        comment=_("Add some text that is only visible to you."),
        mode=_("user.define_mode"),
        last_reset_time=_("If monthly is enabled, the usage will be reset after 30 days from this date."),
        start_date=_("From when the user package will be started? Empty for start from first connection"),
        package_days=_("How many days this package should be available?")
    )
    # column_editable_list=["usage_limit_GB","current_usage_GB","expiry_time"]
    # form_extra_fields={
    #     'uuid': {'label_name':"D"}

    #     }

    # can_edit = False
    # def on_model_change(self, form, model, is_created):
    #     model.password = generate_password_hash(model.password)
    def _enable_formatter(view, context, model, name):
        if model.is_active:
            link = '<i class="fa-solid fa-circle-check text-success"></i> '
        elif len(model.devices):
            link = f'<i class="fa-solid fa-users-slash text-danger" title="{_("Too many Connected IPs")}"></i>'
        else:
            link = '<i class="fa-solid fa-circle-xmark text-danger"></i> '

        if hconfig(ConfigEnum.telegram_bot_token):
            if model.telegram_id:
                link += f'<button class="btn hbtn bg-h-blue btn-xs " onclick="show_send_message({model.id})" ><i class="fa-solid fa-paper-plane"></i></button> '
            else:
                link += f'<button class="btn hbtn bg-h-grey btn-xs disabled"><i class="fa-solid fa-paper-plane"></i></button> '

        return Markup(link)

    # def _name_formatter(view, context, model, name):
    #     # print("model.telegram_id",model.telegram_id)

    def _ul_formatter(view, context, model, name):
        href = f'{watashi.get_account_panel_link(model, request.host, is_https=True)}#{hutils.encode.unicode_slug(model.name)}'

        link = f"""<a target='_blank' class='share-link btn btn-xs btn-primary' data-copy='{href}' href='{href}'>
        <i class='fa-solid fa-arrow-up-right-from-square'></i>
        {_("Current Domain")} </a>"""

        # watashi v12.3.63dev: share links, so sub-link-only domains belong
        # here too (get_domains hides them since 49)
        domains = [d for d in Domain.get_domains(include_sub_link_only=True) if d.domain != request.host]
        return Markup(link + " ".join([watashi.get_html_user_link(model, d) for d in domains]))

    # def _usage_formatter(view, context, model, name):
    #     return round(model.current_usage_GB,3)

    def _usage_formatter(view, context, model, name):
        u = round(model.current_usage_GB, 3)
        t = max(round(model.usage_limit_GB, 3), 0.001)  # Prevent division by zero
        rate = min(round(u * 100 / t), 100)  # Cap at 100%
        state = "danger" if u >= t else ('warning' if rate > 80 else 'success')
        color = "#ff7e7e" if u >= t else ('#ffc107' if rate > 80 else '#9ee150')
        return Markup(f"""
        <div class="progress progress-lg position-relative" style="min-width: 100px;">
          <div class="progress-bar progress-bar-striped" role="progressbar" style="width: {rate}%;background-color: {color};" aria-valuenow="{rate}" aria-valuemin="0" aria-valuemax="100"></div>
              <span class='badge position-absolute' style="left:auto;right:auto;width: 100%;font-size:1em">{u} {_('user.home.usage.from')} {t} GB</span>

        </div>
        """)

    def _expire_formatter(view, context, model: User, name):
        remaining = model.remaining_days

        diff = datetime.timedelta(days=remaining)

        state = 'success' if diff.days > 7 else ('warning' if diff.days > 0 else 'danger')
        formated = hutils.convert.format_timedelta(diff)
        return Markup(f"<span class='badge badge-{state}'>{'*' if not model.start_date else ''} {formated} </span>")
        # return Markup(f"<span class='badge ltr badge-}'>{days}</span> "+_('days'))

    def _admin_formatter(view, context, model, name):
        return Markup(f"<a href='{hurl_for('flask.user.index_view',admin_id=model.added_by)}' class='btn btn-xs btn-default'>{model.admin.name}</a>")

    def _online_formatter(view, context, model, name):
        if not model.last_online:
            return Markup("-")
        diff = model.last_online - datetime.datetime.now()

        if diff.days < -1000:
            return Markup("-")
        if diff.total_seconds() > -60 * 2:
            return Markup(f"<span class='badge badge-success'>{_('Online')}</span>")
        state = "danger" if diff.days < -3 else ("success" if diff.days >= -1 else "warning")
        return Markup(f"<span class='badge badge-{state}'>{hutils.convert.format_timedelta(diff,granularity='min')}</span>")

        # return Markup(f"<span class='badge ltr badge-{'success' if days>7 else ('warning' if days>0 else 'danger') }'>{days}</span> "+_('days'))

    column_formatters = {
        # 'name': _name_formatter,
        'UserLinks': _ul_formatter,
        # 'uuid': _uuid_formatter,
        'current_usage': _usage_formatter,
        "remaining_days": _expire_formatter,
        'last_online': _online_formatter,
        'admin': _admin_formatter,
        "is_active": _enable_formatter,
        # Watashi v12.2.34: the dead 'Logs' column went with the per-user log
        # page. The users list draws its own rows from its template, so this
        # map is only a fallback and must not name a route that is gone.
    }

    def on_model_delete(self, model):
        if len(User.query.all()) <= 1:
            raise ValidationError(f"at least one user should exist")
        user_driver.remove_client(model)
        # hutils.flask.flash_config_success()

    # ---- watashi: notifications that name what this panel manages -------
    def _ws_flash_mark(self):
        """How many messages were already queued before an operation ran."""
        try:
            return len(session.get('_flashes', []) or [])
        except Exception:
            return 0

    def _ws_flash_rewrite(self, mark, success_message):
        """Replace the generic messages queued by the admin library after
        `mark` with wording that names the user. Failure messages are kept
        untouched because they carry the real reason."""
        try:
            queued = list(session.get('_flashes', []) or [])
        except Exception:
            return
        if len(queued) <= mark:
            return
        rebuilt = list(queued[:mark])
        for item in queued[mark:]:
            try:
                category, message = item
            except Exception:
                rebuilt.append(item)
                continue
            kind = str(category or 'message').lower()
            if 'error' in kind or 'danger' in kind or 'warning' in kind:
                rebuilt.append((category, message))
            else:
                rebuilt.append((category, str(success_message)))
        try:
            session['_flashes'] = rebuilt
            session.modified = True
        except Exception:
            pass

    @expose('/delete/', methods=['POST'])
    def delete_view(self):
        if not ws_can('user_delete'):
            hutils.flask.flash(ws_deny_text('user_delete'), 'danger')
            return redirect(ws_list_url())
        name = ''
        try:
            rowid = request.form.get('id') or request.form.get('rowid') or ''
            if rowid:
                target = self.get_one(rowid)
                if target is not None:
                    name = (target.name or '').strip()
        except Exception:
            name = ''
        mark = self._ws_flash_mark()
        response = super().delete_view()
        if name:
            message = _('User %(name)s was successfully deleted.', name=name)
        else:
            message = _('The user was successfully deleted.')
        self._ws_flash_rewrite(mark, message)
        # watashi v12.2.130aw: flask-admin builds its own answer here out of
        # get_redirect_target(), which reads a form field named url. This page
        # sends ws_return instead, so the answer was always the bare list and
        # a delete from page 5, or during a search, landed on page 1. The row
        # is already gone by now; only the address is replaced.
        try:
            if getattr(response, 'status_code', 0) in (301, 302, 303, 307, 308):
                response = redirect(ws_list_url())
        except BaseException as err:
            # loguru is not imported in this module, so the note goes to stdout
            print('watashi: cannot point the delete back at the list', err)
        return response

    def is_accessible(self):
        if login_required(roles={Role.super_admin, Role.admin, Role.agent, Role.custom})(lambda: True)() != True:
            return False
        return True

    def on_form_prefill(self, form, id=None):
        # print("================",form._obj.start_date)
        if form._obj is None:
            return

        if id is None or form._obj.start_date is None or form._obj.current_usage==0:
            msg = _("Package not started yet.")
            # form.reset['class']="d-none"
        if form._obj.start_date is None:
            if hasattr(form, 'reset_days'):
                delattr(form, 'reset_days')
        else:
            remaining = form._obj.remaining_days
            relative_remaining = hutils.convert.format_timedelta(datetime.timedelta(days=remaining))
            msg = _("Remaining about %(relative)s, exactly %(days)s days", relative=relative_remaining, days=remaining)
            form.reset_days.label.text += f" ({msg})"
            form.reset_days.data = False

        # Handle reset_usage field
        if form._obj.current_usage == 0:
            if hasattr(form, 'reset_usage'):
                delattr(form, 'reset_usage')
        else:
            usr_usage = f" ({_('user.home.usage.title')} {round(form._obj.current_usage_GB,3)}GB)"
            if hasattr(form, 'reset_usage'):
                form.reset_usage.label.text += usr_usage
                form.reset_usage.data = False
            
            if hasattr(form, 'usage_limit'):
                form.usage_limit.label.text += usr_usage

        # Handle package days info
        if form._obj.start_date and hasattr(form, 'package_days'):
            started = form._obj.start_date - datetime.date.today()
            msg = _("Started from %(relative)s", relative=hutils.convert.format_timedelta(started))
            form.package_days.label.text += f" ({msg})"
            if started.days <= 0:
                exact_start = _("Started %(days)s days ago", days=-started.days)
            else:
                exact_start = _("Will Start in %(days)s days", days=started.days)
            form.package_days.description += f" ({exact_start})"

    def get_edit_form(self):
        form = super().get_edit_form()
        # print(form.__dict__)
        # user=User.query.filter(User.uuid==form.uuid).first()
        # if user and user.start_date:
        #     form.reset = SwitchField("Reset")
        return form

    def on_model_change(self, form, model, is_created):
        from sqlalchemy import inspect as _sa_inspect
        _uuid_hist = _sa_inspect(model).attrs.uuid.history
        _old_uuid = _uuid_hist.deleted[0] if _uuid_hist.has_changes() and _uuid_hist.deleted else None
        # Validate hwid_limit (0 = use global default)
        try:
            model.hwid_limit = max(0, min(int(model.hwid_limit or 0), 10000))
        except (ValueError, TypeError):
            model.hwid_limit = 0
            
        # Show donation message
        if len(User.query.all()) % 4 == 0:
            hutils.flask.flash(('<div id="show-modal-donation"></div>'), ' d-none')
            
        # Validate UUID
        if not re.match("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", model.uuid):
            raise ValidationError('Invalid UUID e.g.,' + str(uuid.uuid4()))
            
        # Handle reset flags
        if hasattr(form, 'reset_usage') and form.reset_usage.data:
            model.current_usage_GB = 0
            
        if hasattr(form, 'reset_days') and form.reset_days.data:
            model.start_date = None
            
        # Validate package days
        try:
            model.package_days = min(int(model.package_days), 10000)
        except (ValueError, TypeError):
            model.package_days = 10000
            
        # Handle user ownership
        old_user = User.by_id(model.id)
        if not model.added_by or model.added_by == 1:
            model.added_by = g.account.id
            
        # Validate user limits
        if not g.account.can_have_more_users():
            raise ValidationError(_('You reached your user limit! You can have only %(total)s users', total=g.account.max_users))
        if not old_user and not g.account.can_have_more_data():
            raise ValidationError(_('Your traffic quota is finished! Ask your administrator for more data.'))
        # watashi v12.2.130bp: the size written in the box is charged to the
        # admin right here, so a ten gig admin cannot hand out two hundred.
        # On an edit only the difference is asked for.
        if not g.account.ws_charge_fits(model.usage_limit, user_id=(old_user.id if old_user else None)):
            raise ValidationError(_('Your traffic quota has room for only %(left)s GB, so a %(need)s GB user does not fit.',
                                    left=round(g.account.remaining_data() / WS_ONE_GIG, 2),
                                    need=round((model.usage_limit or 0) / WS_ONE_GIG, 2)))
                                  
        # Handle UUID changes. NOTE: User.by_id() returns the identity-
        # mapped instance (the same object as model after form populate),
        # so old_user.uuid always equals model.uuid here and the old
        # client was never removed. Use the attribute history captured
        # at function entry, before any query autoflushes the change.
        if _old_uuid and _old_uuid != model.uuid:
            from types import SimpleNamespace as _NS
            user_driver.remove_client(_NS(uuid=_old_uuid, ed25519_public_key=model.ed25519_public_key))
        elif old_user and old_user.uuid != model.uuid:
            user_driver.remove_client(old_user)

        # generated automatically
        # if not model.ed25519_private_key:
        #     priv, publ = hutils.crypto.get_ed25519_private_public_pair()
        #     model.ed25519_private_key = priv
        #     model.ed25519_public_key = publ
        # if not model.wg_pk:
        #     model.wg_pk, model.wg_pub, model.wg_psk = hutils.crypto.get_wg_private_public_psk_pair()

        # model.expiry_time=datetime.date.today()+datetime.timedelta(days=model.expiry_time)
        # if model.current_usage_GB < model.usage_limit_GB:
        #     xray_api.add_client(model.uuid)
        # else:
        #     xray_api.remove_client(model.uuid)
        # hutils.flask.flash_config_success()

    def after_model_change(self, form, model, is_created):
        if hconfig(ConfigEnum.first_setup):
            set_hconfig(ConfigEnum.first_setup, False)
        user = User.query.filter(User.uuid == model.uuid).first() or abort(404)
        if user.is_active:
            user_driver.add_client(model)
        else:
            user_driver.remove_client(model)
        watashi.quick_apply_users()

        if hutils.node.is_parent():
            hutils.node.run_node_op_in_bg(hutils.node.parent.request_childs_to_sync)

    def after_model_delete(self, model):
        user_driver.remove_client(model)
        watashi.quick_apply_users()

        if hutils.node.is_parent():
            hutils.node.run_node_op_in_bg(hutils.node.parent.request_childs_to_sync)

    def get_list(self, page, sort_column, sort_desc, search, filters, page_size=50, *args, **kwargs):
        res = None
        self._auto_joins = {}
        # print('aaa',args, kwargs)
        ws = ws_filter_args(request.args)
        if ws_has_custom_list(ws):
            # The toolbar filters and ordering have to see every row, not just
            # the current page, so the whole set is fetched, reduced, ordered
            # and only then sliced. The count must be the filtered count or the
            # pager would offer pages that do not exist.
            query = self.get_query()
            if search:
                from sqlalchemy import or_
                query = query.filter(or_(self.model.name.contains(search),
                                         self.model.uuid == search))
            data = ws_filter_users(query.all(), ws)
            count = len(data)
            data = ws_sort_users(data, ws)
            return count, ws_page_slice(data, page, page_size)

        if sort_column in ['remaining_days', 'is_active']:
            query = self.get_query()

            if search:
                from sqlalchemy import or_
                search_conditions = or_(self.model.name.contains(search), self.model.uuid == search)
                query = query.filter(search_conditions)

            data = query.all()
            count = len(data)
            data = sorted(data, key=lambda p: getattr(p, sort_column), reverse=sort_desc)

            # Applying pagination
            start = page * page_size
            end = start + page_size
            data = data[start: end]
            res = count, data
        else:
            res = super().get_list(page, sort_column, sort_desc, search=search, filters=filters, page_size=page_size, *args, **kwargs)
        return res

        # Override the default get_list method to use the custom sort function
        # query = self.session.query(self.model)
        # if self._sortable_columns:
        #     # print("sor",self._sortable_columns['remaining_days'])
        #     for column, direction in self._get_default_order():
        #         # if column == 'remaining_days':
        #         #     # Use the custom sort function for 'remaining_days'
        #         #     query = query.order_by(self.model.remaining_days.asc() if direction == 'asc' else self.model.remaining_days.desc())
        #         # else:
        #         # Use the default sort function for other columns
        #         query = query.order_by(getattr(self.model, column).asc() if direction == 'asc' else getattr(self.model, column).desc())
        # count = query.count()
        # data = query.all()
        # return count, data

        # Override get_query() to filter rows based on a specific condition

    def get_query(self):
        # Get the base query
        query = super().get_query()

        admin_id = int(request.args.get("admin_id") or g.account.id)
        if admin_id not in g.account.recursive_sub_admins_ids():
            abort(403)
        admin = AdminUser.query.filter(AdminUser.id == admin_id).first()
        if not admin:
            abort(403)

        query = query.filter(User.added_by.in_(admin.recursive_sub_admins_ids()))

        return query

    # Override get_count_query() to include the filter condition in the count query
    def get_count_query(self):
        # Get the base count query

        # query = self.session.query(func.count(User.id)).

        query = super().get_count_query()

        admin_id = int(request.args.get("admin_id") or g.account.id)
        if admin_id not in g.account.recursive_sub_admins_ids():
            abort(403)
        admin = AdminUser.query.filter(AdminUser.id == admin_id).first()
        if not admin:
            abort(403)

        query = query.filter(User.added_by.in_(admin.recursive_sub_admins_ids()))

        # admin_id=int(request.args.get("admin_id") or g.account.id)
        # if admin_id not in g.account.recursive_sub_admins_ids():
        #     abort(403)
        # admin=AdminUser.query.filter(AdminUser.id==admin_id).first()
        # if not admin:
        #     abort(403)

        return query


    @expose('/bulk_create', methods=['POST'])
    def bulk_create(self):
        try:
            count = int(request.form.get('count', 1))
            # watashi v12.2.130bn: the one by one form asks these two questions
            # before it writes a row, this one used to ask nothing, so an admin
            # with five slots could create ten users in one press.
            if not g.account.can_have_more_users():
                hutils.flask.flash(_('You reached your user limit! You can have only %(total)s users',
                                     total=g.account.max_users), 'danger')
                return redirect(ws_list_url())
            if not g.account.can_have_more_data():
                hutils.flask.flash(_('Your traffic quota is finished! Ask your administrator for more data.'), 'danger')
                return redirect(ws_list_url())
            count = max(1, min(count, 1000))
            # How many slots are really left. Zero or below on max_users means
            # no ceiling at all, the same rule the traffic quota follows.
            allowed = int(getattr(g.account, 'max_users', 0) or 0)
            if allowed > 0 and g.account.mode != AdminMode.super_admin:
                left = max(0, allowed - g.account.recursive_users_query().count())
                if count > left:
                    count = left
                    hutils.flask.flash(_('Your user limit leaves room for only %(left)s more users, so that many were created.',
                                         left=left), 'warning')
            if count <= 0:
                hutils.flask.flash(_('You reached your user limit! You can have only %(total)s users',
                                     total=g.account.max_users), 'danger')
                return redirect(ws_list_url())
            mode = UserMode[request.form.get('mode', 'no_reset')]
            usage_limit_GB = float(request.form.get('usage_limit_GB', 0))
            # watashi v12.2.130bp: ten users of twenty gigs is two hundred gigs
            # taken out of the admin's quota, so the count is cut down to what
            # the quota can really pay for.
            room = g.account.ws_room_for(int(max(0.0, usage_limit_GB) * WS_ONE_GIG))
            if room >= 0 and count > room:
                count = room
                hutils.flask.flash(_('Your traffic quota leaves room for only %(left)s more users, so that many were created.',
                                     left=room), 'warning')
            if count <= 0:
                hutils.flask.flash(_('Your traffic quota has room for only %(left)s GB, so a %(need)s GB user does not fit.',
                                     left=round(g.account.remaining_data() / WS_ONE_GIG, 2),
                                     need=round(max(0.0, usage_limit_GB), 2)), 'danger')
                return redirect(ws_list_url())
            package_days = int(request.form.get('package_days', 0))
            # watashi v12.2.130bp: the same device-limit switch the one by one
            # form has, an unticked checkbox posts nothing at all.
            hwid_limit = int(request.form.get('hwid_limit', 0) or 0)
            hwid_enforce = (request.form.get('hwid_enforce') or '') in ('on', 'true', '1', 'True', 'yes')
            # watashi v12.3.85dev: the bypass switch was a database column without
            # a form, so it could never be set from the panel.
            hwid_disabled = (request.form.get('hwid_disabled') or '') in ('on', 'true', '1', 'True', 'yes')
            comment = request.form.get('comment', '')
            name_prefix = request.form.get('name_prefix', 'User')
            name_mode = (request.form.get('name_mode') or '').strip()
            if name_mode not in WS_BULK_NAME_MODES:
                name_mode = ws_user_defaults().get('bulk_name_mode', 'random_alnum')

            users = []
            for user_name in ws_bulk_names(name_prefix, count, name_mode):
                user = User(
                    name=user_name,
                    uuid=str(uuid.uuid4()),
                    mode=mode,
                    usage_limit_GB=usage_limit_GB,
                    hwid_limit=hwid_limit,
                    hwid_enforce=hwid_enforce,  # watashi v12.2.71
                    hwid_disabled=hwid_disabled,  # watashi v12.3.85dev
                    package_days=package_days,
                    comment=comment,
                    added_by=g.account.id,
                    start_date=None
                )
                self.session.add(user)
                users.append(user)
            
            self.session.commit()
            self.apply(users)
            hutils.flask.flash(_('%(count)s users were successfully created.', count=count), 'success')
        except Exception as e:
            self.session.rollback()  # watashi v12.2.130bn
            hutils.flask.flash(_('Error creating users: %(error)s', error=str(e)), 'danger')
        
        return redirect(ws_list_url())

    @expose('/quick_create', methods=['POST'])
    def quick_create(self):
        try:
            if not g.account.can_have_more_users():
                hutils.flask.flash(_('You have too much users!'), 'danger')
                return redirect(ws_list_url())
            if not g.account.can_have_more_data():
                hutils.flask.flash(_('Your traffic quota is finished! Ask your administrator for more data.'), 'danger')
                return redirect(ws_list_url())
            name = (request.form.get('name') or '').strip() or f"User_{uuid.uuid4().hex[:4]}"
            comment = request.form.get('comment', '')
            usage_limit_GB = float(request.form.get('usage_limit_GB') or 0)
            # watashi v12.2.130bp: charged when handed out, not when burned.
            if not g.account.ws_charge_fits(int(max(0.0, usage_limit_GB) * WS_ONE_GIG)):
                hutils.flask.flash(_('Your traffic quota has room for only %(left)s GB, so a %(need)s GB user does not fit.',
                                     left=round(g.account.remaining_data() / WS_ONE_GIG, 2),
                                     need=round(max(0.0, usage_limit_GB), 2)), 'danger')
                return redirect(ws_list_url())
            hwid_limit = int(request.form.get('hwid_limit') or 0)
            # watashi v12.2.71: an unticked checkbox posts nothing at all,
            # which is exactly the False this column wants to default to.
            hwid_enforce = (request.form.get('hwid_enforce') or '') in ('on', 'true', '1', 'True', 'yes')
            # watashi v12.3.85dev: the bypass switch was a database column without
            # a form, so it could never be set from the panel.
            hwid_disabled = (request.form.get('hwid_disabled') or '') in ('on', 'true', '1', 'True', 'yes')
            package_days = int(request.form.get('package_days') or 0)
            mode = UserMode[request.form.get('mode') or 'no_reset']
            user_uuid = (request.form.get('uuid') or '').strip() or str(uuid.uuid4())
            # watashi v12.2.65: the box is typeable now, so whatever arrives has
            # to be judged here. Every config link is built from this column, so
            # a shape that is not a uuid, or one already taken, is refused
            # instead of being written straight into the database.
            if not re.match('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$', user_uuid):
                hutils.flask.flash(_('Should be a valid uuid'), 'danger')
                return redirect(ws_list_url())
            if User.query.filter(User.uuid == user_uuid).first():
                hutils.flask.flash(_('This uuid already belongs to another user.'), 'danger')
                return redirect(ws_list_url())
            enable = (request.form.get('enable') or '') in ('on', 'true', '1', 'True', 'yes')
            user = User(
                name=name,
                uuid=user_uuid,
                mode=mode,
                usage_limit_GB=usage_limit_GB,
                hwid_limit=hwid_limit,
                hwid_enforce=hwid_enforce,  # watashi v12.2.71
                hwid_disabled=hwid_disabled,  # watashi v12.3.85dev
                package_days=package_days,
                comment=comment,
                enable=enable,
                added_by=g.account.id,
                start_date=None,
            )
            self.session.add(user)
            self.session.commit()
            self.apply([user])
            hutils.flask.flash(_('User was successfully created.'), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error creating user: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    # --- watashi v12.3.65dev: the Advanced Tools modal ------------------------
    # Three jobs in one modal: store the defaults the create forms start from,
    # extend days or gigabytes for a whole group of users, and clear out users
    # whose expiry is long gone. Each one is its own POST so a failure is
    # reported on its own tab instead of somewhere in the middle of another.

    @expose('/tools_defaults', methods=['POST'])
    def tools_defaults(self):
        if not ws_can('user_add'):
            hutils.flask.flash(ws_deny_text('user_add'), 'danger')
            return redirect(ws_list_url())
        from watashipanel.models import WsSetting
        try:
            values = {
                'ws_default_volume': max(0.0, ws_number(request.form.get('default_volume'), 0.0)),
                'ws_default_days': max(0, int(ws_number(request.form.get('default_days'), 30))),
                'ws_default_hwid': max(0, int(ws_number(request.form.get('default_hwid'), 0))),
                'ws_default_bulk_prefix': (request.form.get('bulk_prefix') or '').strip()[:32],
                'ws_default_bulk_name_mode': (request.form.get('bulk_name_mode')
                                              if request.form.get('bulk_name_mode') in WS_BULK_NAME_MODES
                                              else 'random_alnum'),
                'ws_default_bulk_count': max(1, min(1000, int(ws_number(request.form.get('bulk_count'), 10)))),
                'ws_default_bulk_volume': max(0.0, ws_number(request.form.get('bulk_volume'), 0.0)),
                'ws_default_bulk_days': max(0, int(ws_number(request.form.get('bulk_days'), 30))),
                'ws_default_bulk_hwid': max(0, int(ws_number(request.form.get('bulk_hwid'), 0))),
            }
            for key, value in values.items():
                WsSetting.put(key, value)
            self.session.commit()
            hutils.flask.flash(_('The user defaults were saved.'), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error saving the defaults: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    @expose('/tools_extend', methods=['POST'])
    def tools_extend(self):
        if not ws_can('user_edit'):
            hutils.flask.flash(ws_deny_text('user_edit'), 'danger')
            return redirect(ws_list_url())
        try:
            days = int(ws_number(request.form.get('extend_days'), 0))
            gigabytes = ws_number(request.form.get('extend_gb'), 0.0)
            scope = (request.form.get('extend_scope') or 'all').strip()
            if days == 0 and gigabytes <= 0:
                hutils.flask.flash(_('Nothing to apply: enter days, gigabytes, or both.'), 'warning')
                return redirect(ws_list_url())
            today = datetime.date.today()
            rows = self.get_query().all()
            if scope == 'active':
                targets = [u for u in rows if ws_remaining_days(u, today) > 0]
            elif scope == 'expired':
                targets = [u for u in rows if ws_remaining_days(u, today) <= 0]
            else:
                targets = rows
            if not targets:
                hutils.flask.flash(_('No user matched that group, so nothing was changed.'), 'warning')
                return redirect(ws_list_url())
            if gigabytes > 0:
                # the same quota rule the create forms follow: promising traffic
                # has to fit in what the admin still holds.
                need = int(gigabytes * len(targets) * WS_ONE_GIG)
                if not g.account.ws_charge_fits(need):
                    hutils.flask.flash(_('Your traffic quota has room for only %(left)s GB, so %(need)s GB across %(count)s users does not fit.',
                                         left=round(g.account.remaining_data() / WS_ONE_GIG, 2),
                                         need=round(gigabytes * len(targets), 2),
                                         count=len(targets)), 'danger')
                    return redirect(ws_list_url())
            for user in targets:
                if days:
                    user.package_days = max(0, int(user.package_days or 0) + days)
                if gigabytes > 0:
                    user.usage_limit_GB = max(0.0, float(user.usage_limit_GB or 0) + gigabytes)
            self.session.commit()
            self.apply(targets)
            if days:
                hutils.flask.flash(_('%(days)s days were added to %(count)s users.', days=days, count=len(targets)), 'success')
            if gigabytes > 0:
                hutils.flask.flash(_('%(gb)s GB were added to %(count)s users.', gb=gigabytes, count=len(targets)), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error extending users: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    @expose('/tools_cleanup', methods=['POST'])
    def tools_cleanup(self):
        if not ws_can('user_delete'):
            hutils.flask.flash(ws_deny_text('user_delete'), 'danger')
            return redirect(ws_list_url())
        try:
            days = max(0, int(ws_number(request.form.get('cleanup_days'), 30)))
            today = datetime.date.today()
            # "expired for longer than N days": the remaining days are already
            # negative by more than N, so a user who ran out yesterday stays.
            targets = [u for u in self.get_query().all() if ws_remaining_days(u, today) <= -days]
            if not targets:
                hutils.flask.flash(_('No user has been expired for that long, so nothing was deleted.'), 'warning')
                return redirect(ws_list_url())
            for user in targets:
                try:
                    user_driver.remove_client(user)
                except Exception:
                    pass
            count = len(targets)
            for user in targets:
                self.session.delete(user)
            self.session.commit()
            watashi.quick_apply_users()
            hutils.flask.flash(_('%(count)s expired users were deleted.', count=count), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error deleting users: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    @expose('/tools_preview', methods=['GET'])
    def tools_preview(self):
        if not ws_can('user_edit'):
            return jsonify({'ok': False, 'error': ws_deny_text('user_edit')}), 403
        days = max(0, int(ws_number(request.args.get('days'), 30)))
        today = datetime.date.today()
        rows = self.get_query().all()
        remaining = [ws_remaining_days(u, today) for u in rows]
        return jsonify({
            'ok': True,
            'days': days,
            'total': len(rows),
            'expired': sum(1 for r in remaining if r <= 0),
            'cleanup': sum(1 for r in remaining if r <= -days),
            'active': sum(1 for r in remaining if r > 0),
        })

    @expose('/edit_user', methods=['POST'])
    def edit_user(self):
        try:
            uid = request.form.get('user_id') or ''
            query = tools.get_query_for_ids(self.get_query(), self.model, [uid])
            user = query.first()
            if not user:
                hutils.flask.flash(_('User not found.'), 'danger')
                return redirect(ws_list_url())
            from types import SimpleNamespace as _NS
            _old_uuid_snapshot = _NS(uuid=user.uuid, ed25519_public_key=user.ed25519_public_key)
            name = (request.form.get('name') or '').strip()
            if name:
                user.name = name
            user.comment = request.form.get('comment') or None
            gb = request.form.get('usage_limit_GB')
            if gb not in (None, ''):
                user.usage_limit_GB = float(gb)
            hw = request.form.get('hwid_limit')
            if hw not in (None, ''):
                user.hwid_limit = int(hw)
            user.hwid_enforce = (request.form.get('hwid_enforce') or '') in ('on', 'true', '1', 'True', 'yes')  # watashi v12.2.71
            user.hwid_disabled = (request.form.get('hwid_disabled') or '') in ('on', 'true', '1', 'True', 'yes')  # watashi v12.3.85dev
            pd = request.form.get('package_days')
            if pd not in (None, ''):
                user.package_days = int(pd)
            mode = request.form.get('mode')
            if mode:
                user.mode = UserMode[mode]
            user_uuid = (request.form.get('uuid') or '').strip()
            # watashi v12.2.65: same story as the create form, and worse here,
            # because a clash silently hands one person another person's traffic.
            if user_uuid and user_uuid != (user.uuid or ''):
                if not re.match('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$', user_uuid):
                    hutils.flask.flash(_('Should be a valid uuid'), 'danger')
                    return redirect(ws_list_url())
                if User.query.filter(User.uuid == user_uuid, User.id != user.id).first():
                    hutils.flask.flash(_('This uuid already belongs to another user.'), 'danger')
                    return redirect(ws_list_url())
                user.uuid = user_uuid
            user.enable = (request.form.get('enable') or '') in ('on', 'true', '1', 'True', 'yes')
            if (request.form.get('reset_usage') or '') in ('on', 'true', '1', 'True', 'yes'):
                user.current_usage = 0
                from watashipanel.models.hwid import reset_device_usage
                reset_device_usage(user.id)
            if (request.form.get('reset_days') or '') in ('on', 'true', '1', 'True', 'yes'):
                user.start_date = None
            self.session.commit()
            self.apply([user])
            if _old_uuid_snapshot.uuid != user.uuid:
                user_driver.remove_client(_old_uuid_snapshot)
            hutils.flask.flash(_('User was successfully updated.'), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error updating user: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    def ws_user_links(self, user):
        """Every subscription link for this user, one entry per panel domain.

        watashi v12.3.68dev: the pre-49 rule is back. Once the admin defines
        sub-link-only domains, the share list is exactly that - the domain the
        admin is on right now first, then only the sub-link domains, no CDN or
        direct extras. With no sub-link domains defined, every usable domain
        shows up (current first), exactly like before.

        The domain list is resolved once per request and cached on flask.g,
        otherwise a 50 row page would hit the database 50 times.
        """
        from .DomainAdmin import ws_mode_label, ws_mode_tone

        domains = getattr(g, '_ws_link_domains', None)
        if domains is None:
            try:
                # watashi v12.3.63dev: these are share links, so a sub-link-only
                # domain belongs here - get_domains hides it by default since 49
                domains = Domain.get_domains(include_sub_link_only=True)
            except Exception:
                domains = []
            g._ws_link_domains = domains

        try:
            host = request.host
        except Exception:
            host = ''

        sub_only, direct, cdn, seen, current = [], [], [], set(), None
        for d in domains:
            name = (d.domain or '').strip()
            if '*' in name:
                name = name.replace('*', hutils.random.get_random_string(5, 15))
            if not name or name in seen:
                continue
            seen.add(name)
            try:
                link = watashi.get_account_panel_link(user, name, child_id=d.child_id)
                link += '#' + hutils.encode.unicode_slug(user.name or '')
            except Exception:
                continue
            mode = getattr(d.mode, 'name', str(d.mode or ''))
            # watashi v12.3.71dev: the address the admin is on can carry a port
            # (sub.example.com:4433) while the stored domain does not - match
            # both so the Current badge lands on one row only
            entry = {
                'label': (d.alias or name),
                'domain': name,
                'link': link,
                # kind still drives the row icon; tone/badge carry the domain
                # page's own colour and name for this mode
                'kind': 'cdn' if mode in ('cdn', 'auto_cdn_ip', 'relay', 'worker') else 'direct',
                'tone': ws_mode_tone(mode),
                'badge': str(ws_mode_label(mode)),
                'current': name == host or name == host.partition(':')[0],
            }
            if entry['current']:
                current = entry
            if mode == 'sub_link_only':
                sub_only.append(entry)
            elif entry['kind'] == 'cdn':
                cdn.append(entry)
            else:
                direct.append(entry)

        if current is None and host:
            # the domain the admin is on is not in the panel list (an IP or an
            # unlisted host) - the Current Domain entry always existed, so it
            # still gets one
            try:
                link = watashi.get_account_panel_link(user, host)
                link += '#' + hutils.encode.unicode_slug(user.name or '')
                current = {'label': host, 'domain': host, 'link': link,
                           'kind': 'direct', 'tone': 'direct', 'badge': '',
                           'current': True}
            except Exception:
                current = None

        head = [current] if current else []
        # watashi v12.3.72dev: the sub-link check must run on the sub list
        # BEFORE the current row is deduped out of it - an admin with a single
        # sub-link domain who enters through it emptied the list here and fell
        # through to direct + cdn, which is how every domain came back. The
        # same dedupe guards the no-sub branch: the current row is already
        # head, it must not repeat in direct.
        head_domains = {e['domain'] for e in head}
        if sub_only:
            return head + [e for e in sub_only if e['domain'] not in head_domains]
        return head + [e for e in direct if e['domain'] not in head_domains] + cdn

    def ws_user_protocols(self, user):
        """Protocols the panel has enabled, flagged on/off for this user.

        The panel wide list decides WHAT is listed (so a protocol disabled in
        the panel never shows up here), the per-user list decides which of them
        are on. Resolved once per request and cached on flask.g, otherwise a 50
        row page would repeat the query 50 times.
        """
        proxies = getattr(g, '_ws_panel_proxies', None)
        if proxies is None:
            try:
                proxies = hutils.proxy.get_proxies(Child.current().id, only_enabled=True)
            except Exception:
                proxies = []
            g._ws_panel_proxies = proxies

        disabled = set()
        raw = getattr(user, 'ws_disabled_protos', None)
        if raw:
            disabled = set(x.strip() for x in str(raw).split(',') if x.strip())

        out, seen = [], set()
        for p in proxies:
            name = (p.name or '').strip()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({'name': name, 'enabled': name not in disabled})
        out.sort(key=lambda x: x['name'].lower())
        return out

    def ws_user_expire(self, user):
        """Expiry information for one row of the list.

        The model has no expiry_time attribute: a package is a length in days
        (package_days) whose clock only starts on start_date. The template used
        to read row.expiry_time, which quietly resolved to undefined, so every
        row printed "Never" no matter what was configured.
        """
        days = user.package_days
        if days is None:
            return {'main': __('Unlimited'), 'sub': '', 'state': 'none'}
        if not user.start_date:
            return {'main': __('Not started'),
                    'sub': __('%(days)s day package', days=days),
                    'state': 'idle'}
        expire = user.start_date + datetime.timedelta(days=days)
        remaining = user.remaining_days
        if remaining < 0:
            sub, state = __('expired %(days)s days ago', days=abs(remaining)), 'over'
        elif remaining == 0:
            sub, state = __('expires today'), 'soon'
        elif remaining <= 7:
            sub, state = __('%(days)s days left', days=remaining), 'soon'
        else:
            sub, state = __('%(days)s days left', days=remaining), 'ok'
        return {'main': expire.strftime('%Y-%m-%d'), 'sub': sub, 'state': state}

    def ws_user_creator(self, user):
        """Who created this user.

        added_by holds an admin id, so the details panel used to print a
        bare number such as "1". The name is looked up once per admin and
        cached for the rest of the request, because one page holds many
        rows and most of them were created by the same person.
        """
        cache = getattr(g, '_ws_admin_cache', None)
        if cache is None:
            cache = {}
            g._ws_admin_cache = cache

        admin_id = getattr(user, 'added_by', None)
        if admin_id in cache:
            return cache[admin_id]

        info = {'name': __('Unknown'), 'role': '', 'is_you': False, 'known': False}

        admin = None
        try:
            admin = getattr(user, 'admin', None)
        except Exception:
            admin = None
        if admin is None and admin_id:
            try:
                admin = AdminUser.query.filter(AdminUser.id == admin_id).first()
            except Exception:
                admin = None

        if admin is not None:
            try:
                name = (getattr(admin, 'name', '') or '').strip()
            except Exception:
                name = ''
            if not name:
                # an account with no name still deserves something readable
                name = __('Admin %(id)s', id=admin_id if admin_id else '?')
            info['name'] = name
            info['known'] = True
            try:
                mode = getattr(admin, 'mode', None)
                key = getattr(mode, 'name', None) or (str(mode) if mode else '')
                info['role'] = WS_ADMIN_ROLES.get(key, '')
            except Exception:
                info['role'] = ''
            try:
                info['is_you'] = bool(getattr(g, 'account', None)) and g.account.id == admin.id
            except Exception:
                info['is_you'] = False

        cache[admin_id] = info
        return info

    def ws_tools_counts(self):
        # watashi v12.3.65dev: the counts the Advanced Tools modal shows before
        # anything is applied, so the admin sees the size of the change first.
        today = datetime.date.today()
        try:
            rows = self.get_query().all()
        except Exception:
            return {'total': 0, 'active': 0, 'expired': 0, 'cleanup': 0}
        remaining = [ws_remaining_days(u, today) for u in rows]
        return {
            'total': len(rows),
            'active': sum(1 for r in remaining if r > 0),
            'expired': sum(1 for r in remaining if r <= 0),
            'cleanup': sum(1 for r in remaining if r <= -30),
        }

    def render(self, template, **kwargs):
        kwargs['ws_list_filters'] = ws_filter_args(request.args)
        kwargs['ws_user_expire'] = self.ws_user_expire
        kwargs['ws_user_defaults'] = ws_user_defaults()  # watashi v12.3.65dev
        kwargs['ws_tools_counts'] = self.ws_tools_counts()
        kwargs['ws_user_links'] = self.ws_user_links
        kwargs['ws_user_protocols'] = self.ws_user_protocols
        kwargs['ws_user_creator'] = self.ws_user_creator
        return super().render(template, **kwargs)

    @expose('/save_note', methods=['POST'])
    def save_note(self):
        """Inline auto-save for the Note (comment) field in the user details panel.

        Returns JSON so the details panel can save silently without a page reload.
        The note is cosmetic metadata, so no config re-apply is needed here.
        """
        try:
            uid = request.form.get('user_id') or ''
            query = tools.get_query_for_ids(self.get_query(), self.model, [uid])
            user = query.first()
            if not user:
                return jsonify({'ok': False, 'error': 'User not found.'}), 404
            note = (request.form.get('comment') or '').strip()
            if len(note) > 512:
                note = note[:512]
            user.comment = note or None
            self.session.commit()
            return jsonify({'ok': True, 'comment': user.comment or ''})
        except Exception as e:
            self.session.rollback()
            return jsonify({'ok': False, 'error': str(e)}), 500

    @expose('/save_protocols', methods=['POST'])
    def save_protocols(self):
        """Persist the per-user protocol switches from the details panel.

        Only names the panel itself has enabled are accepted, so a stale page
        can never disable something that no longer exists. Client configs are
        generated per request, so nothing needs re-applying on the nodes.
        """
        try:
            uid = request.form.get('user_id') or ''
            query = tools.get_query_for_ids(self.get_query(), self.model, [uid])
            user = query.first()
            if not user:
                return jsonify({'ok': False, 'error': 'User not found.'}), 404

            valid = set(p['name'] for p in self.ws_user_protocols(user))
            disabled = []
            for name in (request.form.get('disabled') or '').split(','):
                name = name.strip()
                if name and name in valid and name not in disabled:
                    disabled.append(name)

            user.ws_disabled_protos = ','.join(disabled) or None
            self.session.commit()
            return jsonify({'ok': True, 'disabled': disabled, 'active': len(valid) - len(disabled)})
        except Exception as e:
            self.session.rollback()
            return jsonify({'ok': False, 'error': str(e)}), 500

    @expose('/bulk_action', methods=['POST'])
    def bulk_action(self):
        try:
            action_name = request.form.get('action') or ''
            ids = request.form.getlist('rowid')
            ws_bulk_caps = {'enable': 'user_edit', 'disable': 'user_edit',
                            'reset_usage': 'user_reset', 'reset_day': 'user_reset',
                            'delete': 'user_delete'}
            needed = ws_bulk_caps.get(action_name)
            if needed and not ws_can(needed):
                hutils.flask.flash(ws_deny_text(needed), 'danger')
                return redirect(ws_list_url())
            if not ids:
                hutils.flask.flash(_('No users were selected.'), 'warning')
                return redirect(ws_list_url())
            query = tools.get_query_for_ids(self.get_query(), self.model, ids)
            if action_name == 'enable':
                count = query.update({'enable': True})
                self.session.commit()
                self.apply(query.all())
            elif action_name == 'disable':
                count = query.update({'enable': False})
                self.session.commit()
                self.apply(query.all())
            elif action_name == 'reset_usage':
                count = query.update({'current_usage': 0})
                self.session.commit()
                self.apply(query.all())
            elif action_name == 'reset_day':
                count = query.update({'start_date': None})
                self.session.commit()
                self.apply(query.all())
            elif action_name == 'delete':
                users = query.all()
                count = len(users)
                for u in users:
                    user_driver.remove_client(u)
                query.delete()
                self.session.commit()
                watashi.quick_apply_users()
            else:
                hutils.flask.flash(_('Unknown action.'), 'danger')
                return redirect(ws_list_url())
            done = {
                'enable': _('%(count)s users were successfully enabled.', count=count),
                'disable': _('%(count)s users were successfully disabled.', count=count),
                'reset_usage': _('The usage of %(count)s users was successfully reset.', count=count),
                'reset_day': _('The day counter of %(count)s users was successfully reset.', count=count),
                'delete': _('%(count)s users were successfully deleted.', count=count),
            }
            hutils.flask.flash(done.get(action_name) or _('%(count)s users were successfully updated.', count=count), 'success')
        except Exception as e:
            self.session.rollback()
            hutils.flask.flash(_('Error applying action: %(error)s', error=str(e)), 'danger')
        return redirect(ws_list_url())

    @action('disable', 'Disable', 'Are you sure you want to disable selected users?')
    def action_disable(self, ids):
        if not ws_can('user_edit'):
            hutils.flask.flash(ws_deny_text('user_edit'), 'danger')
            return
        query = tools.get_query_for_ids(self.get_query(), self.model, ids)
        count = query.update({'enable': False})

        self.session.commit()
        hutils.flask.flash(_('%(count)s users were successfully disabled.', count=count), 'success')
        self.apply(query.all())

    @action('enable', 'Enable', 'Are you sure you want to enable selected users?')
    def action_enable(self, ids):
        if not ws_can('user_edit'):
            hutils.flask.flash(ws_deny_text('user_edit'), 'danger')
            return
        query = tools.get_query_for_ids(self.get_query(), self.model, ids)
        count = query.update({'enable': True})

        self.session.commit()
        hutils.flask.flash(_('%(count)s users were successfully enabled.', count=count), 'success')
        self.apply(query.all())
    
    @action('delete', 'Delete', 'Are you sure you want to delete selected users?')
    def action_delete(self, ids):
        if not ws_can('user_delete'):
            hutils.flask.flash(ws_deny_text('user_delete'), 'danger')
            return
        query = tools.get_query_for_ids(self.get_query(), self.model, ids)
        count = query.update({'enable': False})
        self.session.commit()
        self.apply(query.all())
        count =query.delete()
        self.session.commit()
        hutils.flask.flash(_('%(count)s users were successfully deleted.', count=count), 'success')
    
    @action('reset usage', 'Reset Usage', 'Are you sure you want to reset usage of selected users?')
    def action_reset_usage(self, ids):
        if not ws_can('user_reset'):
            hutils.flask.flash(ws_deny_text('user_reset'), 'danger')
            return
        query = tools.get_query_for_ids(self.get_query(), self.model, ids)
        count = query.update({'current_usage': 0})
        from watashipanel.models.hwid import reset_device_usage
        for u in query.all():
            reset_device_usage(u.id)
        self.session.commit()
        hutils.flask.flash(_('The usage of %(count)s users was successfully reset.', count=count), 'success')
        self.apply(query.all())

    @action('reset day', 'Reset Day', 'Are you sure you want to reset day of selected users?')
    def action_reset_days(self, ids):
        query = tools.get_query_for_ids(self.get_query(), self.model, ids)
        count = query.update({'start_date': None})
        self.session.commit()
        hutils.flask.flash(_('The day counter of %(count)s users was successfully reset.', count=count), 'success')
        self.apply(query.all())

    def apply(self,users):
        for user in users:
        
            if user.is_active:
                user_driver.add_client(user)
            else:
                user_driver.remove_client(user) 
        watashi.quick_apply_users()