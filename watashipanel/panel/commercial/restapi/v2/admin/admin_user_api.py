# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask import current_app as app
from flask import g
from flask.views import MethodView
from apiflask import abort
from watashipanel.auth import login_required
from watashipanel.models import *

from . import has_permission
from .schema import AdminSchema, PatchAdminSchema, SuccessfulSchema


class AdminUserApi(MethodView):
    decorators = [login_required({Role.super_admin, Role.admin, Role.agent, Role.custom})]

    @app.output(AdminSchema)  # type: ignore
    def get(self, uuid):
        """Admin: Get an admin"""
        admin = AdminUser.by_uuid(uuid) or abort(404, "Admin not found")
        if not has_permission(admin):
            abort(403, "you don't have permission to access this admin")
        return admin.to_schema()  # type: ignore

    @app.input(PatchAdminSchema, arg_name='data')  # type: ignore
    @app.output(AdminSchema)  # type: ignore
    def patch(self, uuid, data):
        """Admin: Update an admin"""
        admin = AdminUser.by_uuid(uuid) or abort(404, "Admin not found")
        if not has_permission(admin):
            abort(403, "You don't have permission to access this admin")

        for field in AdminUser.__table__.columns.keys():  # type: ignore
            if field in ['id', 'parent_admin_id']:
                continue
            if field not in data:
                data[field] = getattr(admin, field)
        data['old_uuid'] = uuid
        admin = AdminUser.add_or_update(True, **data) or abort(502, "Unknown issue: Admin is not patched")
        # the add_or_update doesn't update the uuid of AdminUser, so for now just delete old admin after adding new

        # watashi v12.2.130cb: this said "return admins". There is no such name in this
        # function, so PATCH admin/admin_user/<uuid>/ raised NameError and
        # answered 500 every single time - after it had already written the
        # change. The response is the patched admin, the same shape the GET
        # beside it returns.
        return admin.to_schema()

    @app.output(SuccessfulSchema)  # type: ignore
    def delete(self, uuid):
        """Admin: Delete an admin"""
        admin = AdminUser.by_uuid(uuid) or abort(404, "Admin not found")
        if not has_permission(admin):
            abort(403, "You don't have permission to access this admin")
        admin.remove()  # type: ignore
        return {'status': 200, 'msg': 'ok'}
