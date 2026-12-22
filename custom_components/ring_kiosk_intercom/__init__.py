"""Make a Ring Intercom, reached through go2rtc, appear as a Kiosk Satellite kiosk."""
import logging
from contextlib import suppress
from datetime import timedelta

import voluptuous as vol
from homeassistant.components.zeroconf import async_get_async_instance
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import CONF_DING, CONF_DOOR, CONF_KIOSK, CONF_RTSP, CONF_TLS, DOMAIN
from .door_bridge import DoorBridge
from .session import RingLine
from .vendor.discovery import IdentityCoordinator, KioskDiscovery
from .vendor.mdns import Announcer, announcement
from .vendor.network import async_available_networks
from .vendor.tls import server_context

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def is_ring(event, now):
    """True for a real new ding, not a restart or a sensor coming back."""
    new, old = event.data['new_state'], event.data['old_state']
    if new is None or new.state in ('unknown', 'unavailable'):
        return False
    if new.entity_id.startswith('event.'):
        stamp = dt_util.parse_datetime(new.state)
        return bool(stamp and (old is None or old.state != new.state)
                    and now - stamp < timedelta(seconds=30))
    return new.state == 'on' and old is not None and old.state == 'off'


async def open_door(hass, entity_id):
    state = hass.states.get(entity_id)
    if state is None or state.state == 'unavailable':
        raise HomeAssistantError(f'{entity_id} is not available')
    domain = entity_id.split('.')[0]
    action = {'lock': 'unlock', 'button': 'press'}.get(domain, 'turn_on')
    await hass.services.async_call(domain, action, {'entity_id': entity_id}, blocking=True)


async def async_setup(hass, config):
    def line():
        lines = list(hass.data.get(DOMAIN, {}).values())
        if not lines:
            raise HomeAssistantError('Kiosk Satellite Ring Intercom is not set up')
        return lines[0]

    async def call(service):
        current = line()
        try:
            await current['line'].call(service.data.get('kiosk') or current['kiosk'])
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def hang_up(service):
        await line()['line'].hang_up()

    hass.services.async_register(DOMAIN, 'call', call, vol.Schema({vol.Optional('kiosk'): cv.string}))
    hass.services.async_register(DOMAIN, 'hang_up', hang_up, vol.Schema({}))
    return True


async def async_setup_entry(hass, entry):
    data = entry.data
    networks = await async_available_networks(hass)
    if data['network'] not in networks:
        raise ConfigEntryNotReady('The selected network is not available')
    ip = networks[data['network']]['address']
    virtual_id = 'phone-ring-' + entry.entry_id.lower()[:20]
    tls = data.get(CONF_TLS, False)
    context = await hass.async_add_executor_job(server_context, ip) if tls else None

    ring = RingLine(data[CONF_RTSP])
    bridge = DoorBridge(data['key'], ip, data['port'], virtual_id, data['display_name'], ring.publish, ring.notify,
                        management_url=lambda: None, call_ended=ring.call_ended, tls=tls, ssl_context=context,
                        play_announcements_live=lambda: False)
    if door := data.get(CONF_DOOR):
        bridge.open_door = lambda: open_door(hass, door)
    ring.bridge = bridge
    parts = []
    try:
        await bridge.start()
        parts.append(bridge)
        announcer = Announcer(ip, announcement(virtual_id, data['display_name'], ip, data['port']),
                              announcement(virtual_id, data['display_name'], ip, data['port'], 0))
        parts.append(announcer)
        await announcer.start()
        zeroconf = await async_get_async_instance(hass)
        bridge.discovery = KioskDiscovery(zeroconf.zeroconf, bridge, IdentityCoordinator())
        parts.append(bridge.discovery)
        await bridge.discovery.start()
    except Exception as err:
        await _stop(parts)
        raise ConfigEntryNotReady(f'Could not start the Ring kiosk: {err}') from err

    if ding := data.get(CONF_DING):
        async def ring_kiosk():
            try:
                await ring.call(data.get(CONF_KIOSK, ''))
            except ValueError as err:
                _LOGGER.warning('The door rang but the kiosk could not be called: %s', err)

        @callback
        def on_ding(event):
            if is_ring(event, dt_util.utcnow()) and bridge.call is None:
                entry.async_create_background_task(hass, ring_kiosk(), 'ring kiosk call')

        entry.async_on_unload(async_track_state_change_event(hass, [ding], on_ding))

    async def shutdown(event):
        await ring.hang_up()
        await ring.stop()

    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, shutdown))
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        'line': ring, 'parts': parts, 'kiosk': data.get(CONF_KIOSK, '')}
    return True


async def _stop(parts):
    for part in reversed(parts):
        with suppress(Exception):
            await part.stop()


async def async_unload_entry(hass, entry):
    current = hass.data[DOMAIN].pop(entry.entry_id)
    with suppress(Exception):
        await current['line'].hang_up()
    await current['line'].stop()
    await _stop(current['parts'])
    return True
