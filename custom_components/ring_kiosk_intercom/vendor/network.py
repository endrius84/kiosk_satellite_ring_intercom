"""Resolve Home Assistant's enabled IPv4 networks for the intercom."""
import ipaddress
import json

from homeassistant.components.network import async_get_adapters

from .bridge import LAN_NETWORKS


async def async_available_networks(hass):
    """Return stable adapter/subnet identifiers with their current addresses."""
    networks = {}
    for adapter in await async_get_adapters(hass):
        if not adapter['enabled']:
            continue
        for configured in adapter['ipv4']:
            try:
                interface = ipaddress.IPv4Interface(
                    f"{configured['address']}/{configured['network_prefix']}"
                )
            except (KeyError, ValueError, TypeError):
                continue
            if interface.ip.is_loopback or not any(interface.ip in net for net in LAN_NETWORKS):
                continue
            identifier = json.dumps([adapter['name'], str(interface.network)], separators=(',', ':'))
            networks.setdefault(identifier, {
                'address': str(interface.ip),
                'label': f"{adapter['name']} — {interface.ip}/{interface.network.prefixlen}",
            })
    return networks
