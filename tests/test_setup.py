"""Setup, services and the ding trigger inside a real Home Assistant."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from pathlib import Path
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components
custom_components.__path__ = [*custom_components.__path__, str(Path(__file__).parents[1] / 'custom_components')]

D = 'ring_kiosk_intercom'
M = f'custom_components.{D}'
NET = {'n1': {'address': '127.0.0.1', 'label': 'eth0'}}
DATA = {'display_name': 'Front Entrance', 'key': 'k' * 20, 'tls': False, 'port': 18790, 'network': 'n1',
        'rtsp_url': 'rtsp://127.0.0.1:8554/ring-intercom', 'ding_entity': 'event.ding', 'kiosk': 'Echo Show'}


@pytest.fixture(scope='session')
def mock_bluetooth_adapters():
    yield  # Bluetooth is not involved here.


@pytest.fixture(autouse=True)
def custom(enable_custom_integrations, socket_enabled):
    with (patch(f'{M}.async_available_networks', AsyncMock(return_value=NET)),
          patch(f'{M}.config_flow.async_available_networks', AsyncMock(return_value=NET)),
          patch(f'{M}.Announcer') as announcer, patch(f'{M}.KioskDiscovery') as discovery,
          patch(f'{M}.async_get_async_instance', AsyncMock())):
        for m in (announcer, discovery):
            m.return_value.start = AsyncMock(); m.return_value.stop = AsyncMock()
        discovery.return_value.peers = {}
        discovery.return_value.snapshot.return_value = []
        yield


async def test_flow_setup_reconfigure_unload(hass):
    r = await hass.config_entries.flow.async_init(D, context={'source': 'user'})
    assert r['type'] == 'form'
    r = await hass.config_entries.flow.async_configure(r['flow_id'], {**DATA, 'key': 'short'})
    assert r['errors'] == {'key': 'short_key'}
    r = await hass.config_entries.flow.async_configure(r['flow_id'], DATA)
    assert r['type'] == 'create_entry'
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(D)[0]
    assert entry.state is ConfigEntryState.LOADED
    r = await hass.config_entries.flow.async_init(D, context={'source': 'reconfigure', 'entry_id': entry.entry_id})
    r = await hass.config_entries.flow.async_configure(r['flow_id'], {**DATA, 'kiosk': 'Kitchen'})
    assert r['reason'] == 'reconfigure_successful'
    await hass.async_block_till_done()
    assert entry.data['kiosk'] == 'Kitchen'
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not hass.data[D]


@pytest.mark.parametrize('port,entity', [(18791, 'event.ding'), (18792, 'binary_sensor.ding')])
async def test_ding_and_services(hass, port, entity):
    entry = MockConfigEntry(domain=D, data={**DATA, 'port': port, 'ding_entity': entity}); entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ring = hass.data[D][entry.entry_id]['line']
    with patch.object(ring, 'call', AsyncMock()) as call:
        event = entity.startswith('event')
        old = (dt_util.utcnow() - timedelta(days=60)).isoformat()
        hass.states.async_set(entity, 'unavailable'); hass.states.async_set(entity, old if event else 'on')
        await hass.async_block_till_done(wait_background_tasks=True)
        assert call.await_count == 0          # A sensor coming back is not a ring.
        if not event: hass.states.async_set(entity, 'off')
        hass.states.async_set(entity, dt_util.utcnow().isoformat() if event else 'on')
        await hass.async_block_till_done(wait_background_tasks=True)
        call.assert_awaited_once_with('Echo Show')
        await hass.services.async_call(D, 'call', {'kiosk': 'Kitchen'}, blocking=True)
        call.assert_awaited_with('Kitchen')
    with pytest.raises(HomeAssistantError, match='No kiosk called'):
        await hass.services.async_call(D, 'call', {}, blocking=True)
    await hass.services.async_call(D, 'hang_up', {}, blocking=True)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize('n,entity,action', [(0, 'lock.door', 'unlock'), (1, 'button.door', 'press'), (2, 'script.door', 'turn_on')])
async def test_open_door_calls_the_right_action(hass, n, entity, action):
    entry = MockConfigEntry(domain=D, data={**DATA, 'port': 18800 + n, 'door_entity': entity}); entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    bridge = hass.data[D][entry.entry_id]['line'].bridge
    calls = []
    async def record(call): calls.append(call.data['entity_id'])
    hass.services.async_register(entity.split('.')[0], action, record)
    with pytest.raises(HomeAssistantError, match='not available'):
        await bridge.open_door()
    hass.states.async_set(entity, 'locked')
    await bridge.open_door()
    assert calls == [entity]
    assert await hass.config_entries.async_unload(entry.entry_id)
