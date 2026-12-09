"""Construct the public API client after runtime bootstrap."""
from contextlib import contextmanager


@contextmanager
def api_client(config, key):
    import dataikuapi
    client = dataikuapi.DSSClient(config.url, key)
    try:
        yield client
    finally:
        # The bundled DSSClient owns a requests session; it has no public close API.
        session = getattr(client, "_session", None)
        if session is not None:
            session.close()
