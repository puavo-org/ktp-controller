import pytest

import ktp_controller.wui.auth as auth


def _status_report(username="invigilator1", passphrase="s3cret"):
    return {
        "abitti2": {
            "supervisor_username": username,
            "supervisor_passphrase": passphrase,
        }
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("username", "password", "expected"),
    [
        pytest.param("invigilator1", "s3cret", True, id="matching_credentials"),
        pytest.param("invigilator1", "wrong", False, id="wrong_password"),
        pytest.param("someoneelse", "s3cret", False, id="wrong_username"),
    ],
)
async def test_authenticate(mocker, username, password, expected):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=_status_report(),
    )

    assert await auth.authenticate(username, password) is expected


@pytest.mark.anyio
async def test_authenticate_raises_when_passphrase_unavailable(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_last_status_report",
        return_value=None,
    )

    with pytest.raises(RuntimeError):
        await auth.authenticate("invigilator1", "s3cret")


@pytest.mark.anyio
async def test_session_store_roundtrip():
    session_id = await auth._SESSION_STORE.create(
        {"username": "alice", "permissions": ["wui.invigilator.view"]}
    )
    try:
        data = await auth._SESSION_STORE.get(session_id)
        assert data == {"username": "alice", "permissions": ["wui.invigilator.view"]}

        await auth._SESSION_STORE.touch(session_id)
        assert await auth._SESSION_STORE.get(session_id) is not None
    finally:
        await auth._SESSION_STORE.delete(session_id)

    assert await auth._SESSION_STORE.get(session_id) is None


@pytest.mark.anyio
async def test_create_session_stores_permissions_from_api(mocker):
    mocker.patch(
        "ktp_controller.api.client.get_role_permissions",
        return_value=["wui.invigilator.view"],
    )

    session_id = await auth.create_session("alice", locale="fi")
    try:
        data = await auth._SESSION_STORE.get(session_id)
        assert data == {
            "username": "alice",
            "permissions": ["wui.invigilator.view"],
            "locale": "fi",
            "user_role": "invigilator",
        }
    finally:
        await auth.destroy_session(session_id)


@pytest.mark.anyio
async def test_create_session_looks_up_permissions_by_given_user_role(mocker):
    get_role_permissions = mocker.patch(
        "ktp_controller.api.client.get_role_permissions",
        return_value=["wui.landing.view"],
    )

    session_id = await auth.create_session("alice", locale="fi", user_role="teacher")
    try:
        get_role_permissions.assert_awaited_once_with("teacher")

        data = await auth._SESSION_STORE.get(session_id)
        assert data["user_role"] == "teacher"
    finally:
        await auth.destroy_session(session_id)
