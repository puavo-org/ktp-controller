# Internal imports
import ktp_controller.pydantic
import ktp_controller.schemas

# Relative imports


__all__ = [
    # Types:
    "GetRolePermissionsData",
]


# Types:


class GetRolePermissionsData(ktp_controller.pydantic.BaseModel):
    role: ktp_controller.schemas.UserRole
