# Standard library imports
import logging
import typing

# Third-party imports
import jwt
import pydantic

# Internal imports
import ktp_controller.examomatic.client
import ktp_controller.pydantic
import ktp_controller.schemas

_LOGGER = logging.getLogger(__name__)

__all__ = [
    # Types:
    "InvalidKoejajakaTokenError",
    "KoejajakaTokenPayload",
    # Utils:
    "verify_koejajaka_token",
]


# Only asymmetric algorithms are accepted: Exam-O-Matic's JWKS exposes
# public keys, so accepting a symmetric (HS*) algorithm here would let
# an attacker forge tokens using that public key as an HMAC secret,
# and "none" must never be accepted regardless.
_ALLOWED_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"})


class InvalidKoejajakaTokenError(Exception):
    """Raised by verify_koejajaka_token() for any invalid X-Koejajaka-Token.

    Deliberately a single, generic exception: every distinct failure
    mode (malformed token, unknown key, bad signature, unexpected
    payload shape, JWKS unreachable, ...) must be indistinguishable to
    the caller, since all of them are handled identically (bad
    request response).
    """


class KoejajakaTokenPayload(pydantic.BaseModel):
    # The token payload is a JWT claims set, so it may carry standard
    # claims (exp, iat, iss, ...) besides the ktpc_* ones below; unlike
    # ktp_controller.pydantic.BaseModel, extra fields are not an error.
    model_config = {"extra": "ignore"}

    ktpc_user_role: ktp_controller.schemas.UserRole
    ktpc_user_id: ktp_controller.pydantic.StrictPositiveInt


def _find_jwk(
    jwks: dict[str, typing.Any], kid: str | None
) -> dict[str, typing.Any] | None:
    keys = jwks.get("keys")
    if not isinstance(keys, list):
        return None
    for key in keys:
        if isinstance(key, dict) and key.get("kid") == kid:
            return typing.cast(dict[str, typing.Any], key)
    return None


async def verify_koejajaka_token(token: str) -> KoejajakaTokenPayload:
    """Verifies `token` against Exam-O-Matic's JWKS and returns its payload.

    Raises InvalidKoejajakaTokenError for any failure: malformed
    token, disallowed/missing algorithm, no matching key, bad
    signature, or a payload missing the expected claims.
    """
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as error:
        raise InvalidKoejajakaTokenError("malformed token header") from error

    algorithm = header.get("alg")
    if algorithm not in _ALLOWED_ALGORITHMS:
        raise InvalidKoejajakaTokenError("disallowed or missing algorithm", algorithm)

    try:
        jwks = await ktp_controller.examomatic.client.get_jwks()
    except Exception as error:
        raise InvalidKoejajakaTokenError("failed to fetch JWKS") from error

    jwk_dict = _find_jwk(jwks, header.get("kid"))
    if jwk_dict is None:
        raise InvalidKoejajakaTokenError("no matching key in JWKS", header.get("kid"))

    try:
        signing_key = jwt.PyJWK.from_dict(jwk_dict, algorithm=algorithm)
        payload = jwt.decode(token, key=signing_key, algorithms=[algorithm])
    except jwt.PyJWTError as error:
        raise InvalidKoejajakaTokenError("token verification failed") from error

    try:
        return KoejajakaTokenPayload.model_validate(payload)
    except pydantic.ValidationError as error:
        raise InvalidKoejajakaTokenError("invalid token payload") from error
