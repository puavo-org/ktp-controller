def test_get_role_permissions_returns_role_permissions(client, testdb):
    response = client.post(
        "/api/v1/user/get_role_permissions",
        json={"role": "invigilator"},
    )

    assert response.status_code == 200
    assert response.json() == [
        "wui.actions.change-student-access-code",
        "wui.actions.end-exam",
        "wui.actions.set-exam-session-permission-to-use-browsers",
        "wui.invigilator.view",
    ]


def test_get_role_permissions_returns_no_permissions_for_unknown_role(client, testdb):
    response = client.post(
        "/api/v1/user/get_role_permissions",
        json={"role": "nonexistent"},
    )

    assert response.status_code == 200
    assert response.json() == []
