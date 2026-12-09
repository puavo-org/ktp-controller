import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import ktp_controller.examomatic.koejajaka_token as koejajaka_token
import ktp_controller.examomatic.mock.koejajaka_token as mock_koejajaka_token


@pytest.fixture(autouse=True)
def _mock_jwks(mocker):
    mocker.patch(
        "ktp_controller.examomatic.client.get_jwks",
        side_effect=mock_koejajaka_token.get_jwks,
    )


@pytest.mark.anyio
async def test_verify_koejajaka_token_accepts_valid_token():
    token = mock_koejajaka_token.create_koejajaka_token(
        ktpc_user_role="invigilator", ktpc_user_id=12345
    )

    payload = await koejajaka_token.verify_koejajaka_token(token)

    assert payload.ktpc_user_role == "invigilator"
    assert payload.ktpc_user_id == 12345


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_malformed_token():
    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token("not-a-jwt")


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_disallowed_algorithm():
    token = jwt.encode(
        {"ktpc_user_role": "invigilator", "ktpc_user_id": 12345},
        key="",
        algorithm="none",
    )

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_unknown_role():
    token = mock_koejajaka_token.create_koejajaka_token(ktpc_user_role="teacher")

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_unknown_kid():
    token = mock_koejajaka_token.create_koejajaka_token(kid="unknown-kid")

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_token_missing_kid():
    token = mock_koejajaka_token.create_koejajaka_token(kid=None)

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_wrong_signing_key():
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = mock_koejajaka_token.create_koejajaka_token(key=other_key)

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_missing_claim():
    token = jwt.encode(
        {"ktpc_user_role": "invigilator"},
        key=mock_koejajaka_token._PRIVATE_KEY,
        algorithm="RS256",
        headers={"kid": mock_koejajaka_token._KID},
    )

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_wrong_claim_type():
    token = mock_koejajaka_token.create_koejajaka_token(
        extra_claims={"ktpc_user_id": "not-an-int"}
    )

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)


@pytest.mark.anyio
async def test_verify_koejajaka_token_rejects_when_jwks_fetch_fails(mocker):
    mocker.patch(
        "ktp_controller.examomatic.client.get_jwks",
        side_effect=RuntimeError("boom"),
    )
    token = mock_koejajaka_token.create_koejajaka_token()

    with pytest.raises(koejajaka_token.InvalidKoejajakaTokenError):
        await koejajaka_token.verify_koejajaka_token(token)
