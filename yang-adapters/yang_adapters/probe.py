"""Decide whether a configuration reply holds data (verification probes, SPEC 6.3)."""

import json

from yang_adapters import normalize
from yang_adapters.types import RawResponse


def has_data(response: RawResponse) -> bool:
    """Whether a `get_config` reply holds configuration at the requested paths.

    gNMI servers answer an unset path with no update or with an empty value; NETCONF servers answer with an
    empty `<data>` element; `RestconfAdapter` leaves out paths without data.
    """
    if response.encoding == "xml":
        return bool(normalize.xml_documents(response.data))
    reply = json.loads(response.data)
    if response.encoding == "json":
        return any(reply if isinstance(reply, list) else [reply])
    updates = [
        update for notification in reply.get("notification") or [] for update in notification.get("update") or []
    ]
    return any(update.get("val") not in (None, {}, [], "") for update in updates)
