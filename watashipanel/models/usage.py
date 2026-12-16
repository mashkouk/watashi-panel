# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
import datetime
from datetime import timedelta, date

from flask import g
from sqlalchemy import func, case


from watashipanel.database import db



class DailyUsage(db.Model):
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    date = db.Column(db.Date, default=datetime.date.today(), index=True)
    usage = db.Column(db.BigInteger, default=0, nullable=False)
    online = db.Column(db.Integer, default=0, nullable=False)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin_user.id'), default=0, nullable=False)
    child_id = db.Column(db.Integer, db.ForeignKey('child.id'), default=0, nullable=False)

    # def __str__(self):
    #     return str([id,date,usage,online,admin_id,child_id])

    @staticmethod
    def get_daily_usage_stats(admin_id=None, child_id=None):
        """The usage story of this admin: today, yesterday, the last 30 days, all of it.

        watashi v12.2.129.4: the four cards on the dashboard were counted four
        different ways and could not agree with each other or with the usage
        page:

          * "online" meant the number of distinct users last seen inside the
            window for today, the month and the total, but for yesterday it was
            the SUM of the online column of every DailyUsage row of that day -
            one row per admin per child - so a panel with children counted the
            same person several times over.
          * the month was DailyUsage.date >= today - 30, which is 31 days, while
            the usage page draws 30. Same label on screen, different number.
          * h24 and m5 reported a usage of 0, which reads as "no traffic". They
            were never measured at all.

        Now every window is defined once and every figure inside a window is
        taken the same way. Bytes always come from DailyUsage, the table the
        usage page and its charts also read, so the cards and the graphs cannot
        disagree any more. Heads are always distinct users by last_online.
        """
        from .admin import AdminUser
        from .user import User
        if not admin_id:
            admin_id = g.account.id
        admin = AdminUser.query.filter(AdminUser.id == admin_id).first()
        sub_admins = admin.recursive_sub_admins_ids() if admin else [admin_id]

        today = date.today()
        yesterday = today - timedelta(days=1)
        # 30 days means 30 days: today and the twenty nine before it, which is
        # exactly the window UsageAdmin draws.
        month_start = today - timedelta(days=29)
        now = datetime.datetime.now()
        midnight = datetime.datetime.combine

        # the dashboard asks for this every second: one pass over users and one
        # over daily usage answer every window that used to be its own query.
        user_moments = (
            ("today", midnight(today, datetime.time.min)),
            ("yesterday", midnight(yesterday, datetime.time.min)),
            ("last_30_days", midnight(month_start, datetime.time.min)),
            ("h24", now - timedelta(days=1)),
            ("m5", now - timedelta(minutes=5)),
            ("total", midnight(today - timedelta(days=3650), datetime.time.min)),
        )
        user_cols = [func.coalesce(func.sum(case((User.last_online >= moment, 1), else_=0)), 0)
                     for _key, moment in user_moments]
        user_cols.append(func.count(User.id))
        urow = db.session.query(*user_cols).filter(User.added_by.in_(sub_admins)).one()
        heads = {key: int(urow[i] or 0) for i, (key, _moment) in enumerate(user_moments)}
        total_users = int(urow[-1] or 0)

        usage_query = db.session.query(
            func.coalesce(func.sum(case((DailyUsage.date == today, DailyUsage.usage), else_=0)), 0),
            func.coalesce(func.sum(case((DailyUsage.date == yesterday, DailyUsage.usage), else_=0)), 0),
            func.coalesce(func.sum(case(((DailyUsage.date >= month_start) & (DailyUsage.date <= today), DailyUsage.usage), else_=0)), 0),
            func.coalesce(func.sum(DailyUsage.usage), 0),
        ).filter(DailyUsage.admin_id.in_(sub_admins))
        if child_id:
            usage_query = usage_query.filter(DailyUsage.child_id == child_id)
        urow_usage = usage_query.one()
        today_bytes, yesterday_bytes, month_bytes, total_bytes = [int(v or 0) for v in urow_usage]

        # watashi v12.2.129.4: DailyUsage is written once a day per admin, so a
        # window shorter than a day has no bytes of its own to report. None
        # means "not measured here" and the page shows a dash for it.
        return {
            "today": {"usage": today_bytes, "online": heads["today"]},
            "h24": {"usage": None, "online": heads["h24"]},
            "m5": {"usage": None, "online": heads["m5"]},
            "yesterday": {"usage": yesterday_bytes, "online": heads["yesterday"]},
            "last_30_days": {"usage": month_bytes, "online": heads["last_30_days"]},
            "total": {"usage": total_bytes, "online": heads["total"], "users": total_users},
            "window": {"month_days": 30, "month_start": month_start.isoformat(),
                       "today": today.isoformat()},
        }
