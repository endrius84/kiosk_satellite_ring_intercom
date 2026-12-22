"""The kiosk bridge plus Kiosk Satellite's "caller buttons": a Door button on the tablet."""
import asyncio
import logging

from aiohttp import web

from .vendor.bridge import Bridge

_LOGGER = logging.getLogger(__name__)
OPEN_DOOR = {'id': 'open_door', 'label': 'Door', 'icon': 'mdi:door-open'}
# The tablet gives up on a tap after 4 seconds.
OPEN_TIMEOUT = 3


class DoorBridge(Bridge):
    """open_door is an async callable, or None for no button."""
    open_door = None

    def _invite_payload(self, c):
        payload = super()._invite_payload(c)
        if self.open_door and c.kind == 'call':
            payload['actions'] = [OPEN_DOOR]
        return payload

    async def signal(self, request):
        try:
            body = await asyncio.wait_for(request.json(), 3)  # aiohttp keeps it for super().
        except (ValueError, TypeError, asyncio.TimeoutError):
            raise web.HTTPBadRequest()
        if not isinstance(body, dict) or body.get('action') != 'custom':
            return await super().signal(request)
        if self.tls and not request.secure:
            return web.json_response({'status': 'tls'}, status=426)
        # Only the kiosk we are calling, during that call, with a fresh one-use token.
        c, call_id = self.call, request.match_info['call_id']
        if (not self._is_lan(request) or not self.open_door or not c or not c.outgoing or c.kind != 'call'
                or c.state not in ('calling', 'connecting', 'in_call') or c.call_id != call_id
                or request.remote != c.address or body.get('id') != OPEN_DOOR['id']
                or not self.verifier.verify(self._bearer(request), call_id, c.caller_id)):
            raise web.HTTPForbidden()
        try:
            async with asyncio.timeout(OPEN_TIMEOUT):
                await self.open_door()
        except Exception as err:
            _LOGGER.warning('Could not open the door: %s', err or type(err).__name__)
            raise web.HTTPForbidden() from err
        _LOGGER.info('%s opened the door', c.name)
        return web.json_response({'ok': True})
