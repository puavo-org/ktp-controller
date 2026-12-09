# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Types:
    "GetOrCreateUserPermissionsData",
    "GetRolePermissionsData",
]


# Types:


class GetOrCreateUserPermissionsData(ktp_controller.pydantic.BaseModel):
    username: pydantic.StrictStr


class GetRolePermissionsData(ktp_controller.pydantic.BaseModel):
    role: pydantic.StrictStr
