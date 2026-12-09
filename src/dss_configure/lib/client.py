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


@contextmanager
def bounded_requests(client, timeout):
    """Apply a requests connect/read timeout while SDK methods run synchronously."""
    from functools import partial
    from dss_configure.lib.config import ConfigureError
    session = getattr(client, '_session', None)
    request = getattr(session, 'request', None)
    if not callable(request) or type(timeout) is not int or timeout <= 0:
        raise ConfigureError('Cannot establish an HTTP timeout for the attach attempt; no Start/Attach call made.')
    session.request = partial(request, timeout=timeout)
    try:
        yield
    finally:
        session.request = request
