import os
import ssl


def database_connect_args() -> dict:
    ca_file = os.getenv("DATABASE_SSL_CA", "").strip()
    if not ca_file:
        return {}
    return {"ssl": ssl.create_default_context(cafile=ca_file)}
