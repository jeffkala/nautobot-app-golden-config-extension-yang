"""Decide whether a configuration reply holds data (verification probes, SPEC 6.3)."""

import json

from yang_adapters import xmlsafe
from yang_adapters.adapters.base import RawResponse


def has_data(response: RawResponse) -> bool:
    """Whether a `get_config` reply holds configuration at the requested paths.

    gNMI servers answer an unset path with no update or with an empty value; NETCONF servers answer with an
    empty `<data>` element.
    """
    if response.encoding == "xml":
        return len(xmlsafe.fromstring(response.data)) > 0
    reply = json.loads(response.data)
    updates = [
        update for notification in reply.get("notification") or [] for update in notification.get("update") or []
    ]
    return any(update.get("val") not in (None, {}, [], "") for update in updates)
