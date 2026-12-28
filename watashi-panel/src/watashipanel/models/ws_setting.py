# watashi v12.3.65dev: key/value settings for the panel's own screens (the
# defaults the Advanced Tools modal hands to the create-user forms).
from watashipanel.database import db


class WsSetting(db.Model):
    __tablename__ = 'ws_setting'

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(512), nullable=False, default='')

    @staticmethod
    def get(key, default=''):
        row = WsSetting.query.filter_by(key=key).first()
        return row.value if row is not None else default

    @staticmethod
    def put(key, value):
        row = WsSetting.query.filter_by(key=key).first()
        if row is None:
            row = WsSetting(key=key, value=str(value))
            db.session.add(row)
        else:
            row.value = str(value)
        return row
