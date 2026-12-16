"""Parse XML from devices with lxml, hardened (ADR-0029).

Entity resolution and network access are disabled, so a reply cannot expand external entities or make the
parser fetch anything. `huge_tree` is on because YANG library and configuration replies are large.
"""

from lxml import etree

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=True)


def fromstring(xml: str | bytes) -> etree._Element:
    """Parse a device reply with the hardened parser."""
    return etree.fromstring(xml.encode() if isinstance(xml, str) else xml, parser=_PARSER)  # noqa: S320
