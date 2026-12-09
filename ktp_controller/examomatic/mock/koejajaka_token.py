# Standard library imports
import typing
import uuid

# Third-party imports
import jwt
import jwt.algorithms
from cryptography.hazmat.primitives.asymmetric import rsa

__all__ = [
    # Utils:
    "get_jwks",
    "create_koejajaka_token",
]


# Generated once per mock server process: nothing outside this process
# ever needs to verify tokens against a key from a previous run.
_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = str(uuid.uuid4())
_ALGORITHM = "RS256"


def get_jwks() -> dict[str, typing.Any]:
    public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(
        _PRIVATE_KEY.public_key(), as_dict=True
    )
    public_jwk.update({"kid": _KID, "alg": _ALGORITHM, "use": "sig"})
    return {"keys": [public_jwk]}


def create_koejajaka_token(
    *,
    ktpc_user_role: str = "invigilator",
    ktpc_user_id: int = 12345,
    extra_claims: dict[str, typing.Any] | None = None,
    kid: str | None = _KID,
    key: typing.Any = None,
    algorithm: str = _ALGORITHM,
) -> str:
    """Mints a signed X-Koejajaka-Token for tests/dev-run.

    `kid`, `key` and `algorithm` default to this mock's own signing
    key, producing a token `verify_koejajaka_token()` accepts; override
    them to produce tokens exercising its failure paths (unknown kid,
    wrong key, disallowed algorithm).
    """
    payload: dict[str, typing.Any] = {
        "ktpc_user_role": ktpc_user_role,
        "ktpc_user_id": ktpc_user_id,
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        key=_PRIVATE_KEY if key is None else key,
        algorithm=algorithm,
        headers={"kid": kid} if kid is not None else None,
    )
