import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import CONF_DING, CONF_DOOR, CONF_KIOSK, CONF_RTSP, CONF_TLS, DOMAIN
from .vendor.network import async_available_networks


class RingKioskConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        self._async_abort_entries_match({})
        networks = await async_available_networks(self.hass)
        if not networks:
            return self.async_abort(reason='no_network')
        return await self._form('user', networks, user_input, {})

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        return await self._form('reconfigure', await async_available_networks(self.hass), user_input, entry.data, entry)

    async def _form(self, step, networks, user_input, saved, entry=None):
        errors = {}
        if user_input is not None:
            user_input['key'] = user_input['key'].strip()
            if len(user_input['key']) < 16:
                errors['key'] = 'short_key'
            if not user_input[CONF_RTSP].startswith('rtsp://'):
                errors[CONF_RTSP] = 'bad_url'
            if not errors:
                if entry:
                    return self.async_update_reload_and_abort(entry, data=user_input)
                return self.async_create_entry(title=user_input['display_name'], data=user_input)
        now = user_input or saved
        text = selector.TextSelector
        password = text(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        schema = vol.Schema({
            vol.Required('display_name', default=now.get('display_name', 'Front Entrance')):
                vol.All(str, vol.Length(min=1, max=50)),
            vol.Required('key', default=now.get('key', vol.UNDEFINED)): password,
            vol.Required(CONF_TLS, default=now.get(CONF_TLS, False)): bool,
            vol.Required(CONF_RTSP, default=now.get(CONF_RTSP, 'rtsp://127.0.0.1:8554/ring-intercom')): text(),
            vol.Optional(CONF_DING, description={'suggested_value': now.get(CONF_DING)}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain=['binary_sensor', 'event'])),
            vol.Optional(CONF_DOOR, description={'suggested_value': now.get(CONF_DOOR)}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain=['lock', 'button', 'script'])),
            vol.Optional(CONF_KIOSK, description={'suggested_value': now.get(CONF_KIOSK)}): text(),
            vol.Required('port', default=now.get('port', 8790)): vol.All(vol.Coerce(int), vol.Range(min=1024, max=65535)),
            vol.Required('network', default=now.get('network') if now.get('network') in networks else next(iter(networks), vol.UNDEFINED)):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=[{'value': k, 'label': v['label']} for k, v in networks.items()],
                    mode=selector.SelectSelectorMode.DROPDOWN)),
        })
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
