# Standard library imports
import logging

# Third-party imports
import fastapi
import sqlalchemy.orm

# Internal imports
from ktp_controller.api import models
from ktp_controller.api.database import get_db

# Relative imports
from . import schemas

_LOGGER = logging.getLogger(__name__)


__all__ = [
    "router",
]

router = fastapi.APIRouter(tags=["user"])


@router.post(
    "/get_role_permissions",
    response_model=list[str],
    summary="Get the permissions granted to a role",
)
async def _get_role_permissions(
    data: schemas.GetRolePermissionsData,
    db: sqlalchemy.orm.Session = fastapi.Depends(get_db),
) -> list[str]:
    permissions = db.query(models.Permission).filter_by(role=data.role).all()

    if not permissions:
        _LOGGER.warning("no permissions found for role %r", data.role)

    return sorted(permission.name for permission in permissions)
