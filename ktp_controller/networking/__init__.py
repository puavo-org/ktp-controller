import subprocess


def run(*args: str) -> None:
    subprocess.check_call(
        [
            "sudo",
            "--preserve-env=_KTPC_PROD_MODE",
            "-n",
            "/opt/ktp-controller/bin/ktp-controller-networking",
            *list(args),
        ]
    )
