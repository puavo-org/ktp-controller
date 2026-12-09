# Third-party imports
import pydantic

# Internal imports
import ktp_controller.pydantic

# Relative imports


__all__ = [
    # Types:
    "GetRolePermissionsData",
]


# Types:


class GetRolePermissionsData(ktp_controller.pydantic.BaseModel):
    role: pydantic.StrictStr
