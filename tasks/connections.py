"""Clone one connection on the same DSS instance without overwriting."""
from copy import deepcopy
from lib.config import ConfigureError


def clone_connection(client, source, target):
    if not source.strip() or not target.strip() or source == target:
        raise ConfigureError("Source and new connection names must be nonempty and different.")
    existing = client.list_connections()
    if source not in existing:
        raise ConfigureError("Source connection does not exist.")
    if target in existing:
        raise ConfigureError("Target connection already exists; no changes made.")
    definition = deepcopy(client.get_connection(source).get_settings().get_raw())
    # Retain encrypted settings in memory; never print, decrypt, or export them.
    try:
        created = client.create_connection(
            name=target, type=definition["type"], params=definition.get("params", {}),
            usable_by=definition.get("usableBy", "ALLOWED"),
            allowed_groups=definition.get("allowedGroups", []), description=definition.get("description"))
    except Exception:
        raise ConfigureError("Connection creation failed; inspect the target before retrying because DSS may have accepted it.") from None
    try:
        settings = created.get_settings()
        raw = settings.get_raw()
        for field, value in definition.items():
            if field not in ("name", "id", "creationTag"):
                raw[field] = value
        settings.save()
        verified = client.get_connection(target).get_settings().get_raw()
        if verified.get("type") != definition["type"] or verified.get("usableBy") != definition.get("usableBy", "ALLOWED"):
            raise ValueError()
    except Exception:
        raise ConfigureError("Target connection was created, but full settings save/verification failed. Inspect it before retrying; it was not automatically deleted.") from None
    return {"source": source, "connection": target, "status": "cloned"}
