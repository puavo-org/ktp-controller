import logging
import os
import os.path
import subprocess

import pytest

import ktp_controller.networking.nginx
from ktp_controller import SETTINGS


@pytest.fixture
def nginx_paths(testdir):
    paths = ktp_controller.networking.nginx._Paths(
        "exam", root_conf_dirpath=os.path.join(testdir, "etc-nginx")
    )

    os.makedirs(paths.sites_available_dirpath)
    os.makedirs(paths.sites_enabled_dirpath)

    return paths


def _write(filepath, content):
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)


def _enable_site(paths):
    _write(paths.wui_site_filepath, "dummy-site-config")
    _write(paths.wui_crt_filepath, "dummy-cert")
    _write(paths.wui_key_filepath, "dummy-key")
    os.symlink(paths.wui_symlink_target, paths.wui_symlink_filepath)


def test_enable_wui_reverse_proxy(mocker, testdir, nginx_paths):
    paths = nginx_paths

    crt_filepath = os.path.join(testdir, "exam.crt")
    key_filepath = os.path.join(testdir, "exam.key")
    _write(crt_filepath, "dummy-cert")
    _write(key_filepath, "dummy-key")

    run_mock = mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call", return_value=None
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    ktp_controller.networking.nginx.enable_wui_reverse_proxy(
        "exam", "exam.example.invalid", crt_filepath, key_filepath
    )

    with open(paths.wui_crt_filepath, encoding="utf-8") as f:
        assert f.read() == "dummy-cert"
    with open(paths.wui_key_filepath, encoding="utf-8") as f:
        assert f.read() == "dummy-key"

    with open(paths.wui_site_filepath, encoding="utf-8") as f:
        config = f.read()
    assert f"listen {SETTINGS.wui_tls_port} ssl;" in config
    assert "server_name exam.example.invalid;" in config
    assert f"ssl_certificate {paths.wui_crt_filepath};" in config
    assert f"ssl_certificate_key {paths.wui_key_filepath};" in config
    assert f"proxy_pass http://{SETTINGS.wui_host}:{SETTINGS.wui_port};" in config
    # $host strips the port from the forwarded Host header, which
    # breaks absolute redirects (e.g. Starlette's trailing-slash
    # redirect) when WUI is served on a non-standard port.
    assert "proxy_set_header Host $http_host;" in config

    # A volatile "/remote/<id>" prefix (added by a front door that
    # routes browsers to a specific KTP Controller instance) is
    # forwarded to WUI UNCHANGED (ASGI root_path semantics expect the
    # full, un-stripped path) and reported via X-Forwarded-Prefix,
    # while the unprefixed "/" location keeps working unchanged.
    assert "location ~ ^/remote/([0-9]+)$ {" in config
    assert "return 308 /remote/$1/;" in config
    assert "location ~ ^/remote/([0-9]+)/ {" in config
    assert "proxy_set_header X-Forwarded-Prefix /remote/$1;" in config
    assert "location / {" in config
    assert config.count("server {") == 1

    assert os.path.islink(paths.wui_symlink_filepath)
    assert os.path.realpath(paths.wui_symlink_filepath) == os.path.realpath(
        paths.wui_site_filepath
    )

    run_mock.assert_called_once_with(["systemctl", "reload", "nginx"])


def test_enable_wui_reverse_proxy_replaces_existing_symlink(
    mocker, testdir, nginx_paths
):
    paths = nginx_paths

    crt_filepath = os.path.join(testdir, "ktp-controller-wui.crt")
    key_filepath = os.path.join(testdir, "ktp-controller-wui.key")
    _write(crt_filepath, "dummy-cert")
    _write(key_filepath, "dummy-key")

    stale_target_filepath = os.path.join(testdir, "stale")
    _write(stale_target_filepath, "stale")
    os.symlink(stale_target_filepath, paths.wui_symlink_filepath)

    mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call", return_value=None
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    ktp_controller.networking.nginx.enable_wui_reverse_proxy(
        "exam", "exam.example.invalid", crt_filepath, key_filepath
    )

    assert os.path.realpath(paths.wui_symlink_filepath) == os.path.realpath(
        paths.wui_site_filepath
    )


def test_enable_wui_reverse_proxy_raises_exception_on_reload_failure(
    mocker, testdir, nginx_paths
):
    paths = nginx_paths

    crt_filepath = os.path.join(testdir, "ktp-controller-wui.crt")
    key_filepath = os.path.join(testdir, "ktp-controller-wui.key")
    _write(crt_filepath, "dummy-cert")
    _write(key_filepath, "dummy-key")

    mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call",
        side_effect=subprocess.CalledProcessError(1, ["systemctl", "reload", "nginx"]),
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    with pytest.raises(subprocess.CalledProcessError):
        ktp_controller.networking.nginx.enable_wui_reverse_proxy(
            "exam", "exam.example.invalid", crt_filepath, key_filepath
        )


def test_disable_wui_reverse_proxy(mocker, nginx_paths):
    paths = nginx_paths
    _enable_site(paths)

    run_mock = mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call", return_value=None
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    ktp_controller.networking.nginx.disable_wui_reverse_proxy("exam")

    assert not os.path.exists(paths.wui_symlink_filepath)
    assert not os.path.exists(paths.wui_site_filepath)
    assert not os.path.exists(paths.wui_crt_filepath)
    assert not os.path.exists(paths.wui_key_filepath)

    run_mock.assert_called_once_with(["systemctl", "reload", "nginx"])


def test_disable_wui_reverse_proxy_missing_symlink(mocker, caplog, nginx_paths):
    run_mock = mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call", return_value=None
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=nginx_paths)

    with caplog.at_level(logging.WARNING, logger="ktp_controller.networking.nginx"):
        ktp_controller.networking.nginx.disable_wui_reverse_proxy("exam")

    assert any("does not exist" in record.message for record in caplog.records)
    run_mock.assert_not_called()


def test_disable_wui_reverse_proxy_raises_exception_group_on_partial_failure(
    mocker, nginx_paths
):
    paths = nginx_paths
    # Only the symlink and the site file exist; crt/key are already
    # missing, so removing them fails but the function should still
    # remove what it can and still reload nginx.
    _write(paths.wui_site_filepath, "dummy-site-config")
    os.symlink(paths.wui_symlink_target, paths.wui_symlink_filepath)

    run_mock = mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call", return_value=None
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    with pytest.raises(ExceptionGroup) as exc_info:
        ktp_controller.networking.nginx.disable_wui_reverse_proxy("exam")

    assert not os.path.exists(paths.wui_symlink_filepath)
    assert not os.path.exists(paths.wui_site_filepath)
    assert len(exc_info.value.exceptions) == 2
    assert all(isinstance(e, FileNotFoundError) for e in exc_info.value.exceptions)

    run_mock.assert_called_once_with(["systemctl", "reload", "nginx"])


def test_disable_wui_reverse_proxy_raises_exception_on_reload_failure(
    mocker, nginx_paths
):
    paths = nginx_paths
    _enable_site(paths)

    mocker.patch(
        "ktp_controller.networking.nginx.subprocess.check_call",
        side_effect=subprocess.CalledProcessError(1, ["systemctl", "reload", "nginx"]),
    )
    mocker.patch("ktp_controller.networking.nginx._Paths", return_value=paths)

    with pytest.raises(subprocess.CalledProcessError):
        ktp_controller.networking.nginx.disable_wui_reverse_proxy("exam")
