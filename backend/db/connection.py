import os
import ssl

CONNECT_TIMEOUT = 5


def database_connect_args() -> dict:
    ca_file = os.getenv("DATABASE_SSL_CA", "").strip()
    args: dict = {"timeout": CONNECT_TIMEOUT}
    if ca_file:
        args["ssl"] = ssl.create_default_context(cafile=ca_file)
    return args
