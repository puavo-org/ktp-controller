# TODOs

Each item has a unique incrementing id, starting from TODO1, next is
TODO2 and so on. When an item is done, remove it from this document.

When adding new items, always update the following line to define the
ID of the next TODO item.
Next ID: TODO67

## TODO66

Web UI: POST /login: verify JWS from X-Koejajaka-Token header field.

If the header is missing, the behavior must be exactly the same as currently.

If the header is defined, the contents must be a valid JWS token.

Any error in token verification must cause bad request response.

JWKS is obtained from:

    jwks_url = ktp_controller.utils.get_url(
        SETTINGS.examomatic_host,
        "/.well-known/jwks.json",
        scheme="https" if SETTINGS.examomatic_use_tls else "http",
    )


Token payload is expected to have following items:

```
"ktpc_user_role": "invigilator",
"ktpc_user_id": 12345,
```

Other roles will be implemented in near-future TODOs. User ID is
hard-coded for now, it will be used in future.
