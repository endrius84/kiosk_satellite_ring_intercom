<p align="center"><img src="custom_components/ring_kiosk_intercom/brand/icon@2x.png" width="120" alt="Kiosk Satellite Ring Intercom icon"></p>

# Kiosk Satellite Ring Intercom for Home Assistant

Makes an **audio-only Ring Intercom** show up as a kiosk on the
[Kiosk Satellite](https://github.com/jxlarrea/kiosk-satellite) intercom. Someone rings downstairs,
your wall tablet rings like a phone, you answer and **talk both ways**, and you can **open the door**
from the call screen.

No dashboard to build and no YAML automations: fill in a few boxes and it works.

> ## ⚠️ Status: beta / testing period
> This works on the author's setup (details below), but that is the **only** setup it has been tested
> on. Expect rough edges. **Testers are very welcome**: please open an issue with what worked and what didn't.

| Someone rings | On the call |
|---|---|
| ![The tablet ringing: Front Entrance is calling, with Door, Decline and Answer](screenshots/ringing.png) | ![On the call, with Door, Hold to talk and End](screenshots/on-call.png) |

*Real screenshots from an Echo Show 8 running Kiosk Satellite.*

## Thank you

This project stands on other people's work:

- **Nathan Borup ([@HeedfulCrayon](https://github.com/HeedfulCrayon))**, who built
  [Kiosk Satellite HomeAssistant Intercom](https://github.com/HeedfulCrayon/kiosk-satellite-homeassistant-intercom).
  He worked out how Home Assistant can join the kiosk intercom, and his code is the base of this integration.
- **Xavier Larrea ([@jxlarrea](https://github.com/jxlarrea))**, who built
  [Kiosk Satellite](https://github.com/jxlarrea/kiosk-satellite). None of this would exist without it.

If you like this project, please give theirs a star too.

> ## 🔑 Before you start: set up go2rtc first
> This integration does **not** log in to Ring. It takes the sound from **go2rtc**, so you need go2rtc with a
> working Ring stream before you install it. The step-by-step guide, including **how to get your Ring token**
> and your device IDs, is in **[docs/go2rtc-setup.md](docs/go2rtc-setup.md)**.
>
> Already using my [dashboard project](https://github.com/endrius84/ha-ring-intercom-dashboard-2way-audio)?
> Then you've done this part. Use the same stream.

## What you get

- **The door calls your tablet** when someone rings, with 2-way audio.
- **A Door button on the call screen** (optional) that unlocks the door, even while it is still ringing.
- **Ring stays asleep until someone answers**, to save its battery. Hanging up closes the session.
- **Call the door from the tablet**, from the kiosk's own intercom list. It picks up by itself.
- **It can call a phone instead**, through [Kiosk Satellite HomeAssistant Intercom](https://github.com/HeedfulCrayon/kiosk-satellite-homeassistant-intercom).
- **Actions for automations:** `ring_kiosk_intercom.call` and `ring_kiosk_intercom.hang_up`.
- Kiosk announcements are never played at the door.

## How it works

```
Ring Intercom <-> Ring cloud <-> go2rtc <-> this integration <-> Kiosk Satellite intercom <-> tablet
                                                  ^
                                 ding sensor -----+   "someone rang, call the tablet"
```

The sound still travels through Ring's cloud. This integration takes it from go2rtc on your own network
and hands it to the tablet as a normal kiosk call.

## Tested on (author's setup)

- Ring Intercom, **audio-only (battery) model**, first generation
- Home Assistant OS, Core **2026.12.3**
- go2rtc app (add-on) **1.11.0**
- Ring events and door lock from **ring-mqtt**
- Echo Show 8 on LineageOS running **Kiosk Satellite 2026.12.29**, encryption on
- An iPhone as a second kiosk, through Kiosk Satellite HomeAssistant Intercom

## Requirements

1. Home Assistant 2026.10 or newer
2. **go2rtc with a working Ring stream** ([how to set it up](docs/go2rtc-setup.md))
3. A tablet running Kiosk Satellite. The Door button needs version 2026.11.24 or newer
4. A ding sensor and a lock for your intercom, from [ring-mqtt](https://github.com/tsightler/ring-mqtt)
   or the official Ring integration

## Install

**From Home Assistant:** Settings → Marketplace → Add from link, enter
`endrius84/kiosk_satellite_ring_intercom`, install it and restart Home Assistant.

**By hand:** copy the folder `custom_components/ring_kiosk_intercom` from this repo into
`/config/custom_components/` and restart. Check that `manifest.json` ends up directly inside
`/config/custom_components/ring_kiosk_intercom/`, not one folder deeper.
(`ring_kiosk_intercom` is the integration's internal name. Don't rename the folder.)

## Set up

### 1. On the tablet, in Kiosk Satellite

Turn on **Remote Administration**, **Find other kiosks** and **Intercom**. Set an **intercom key** of at
least 16 characters. **Hands free** talk mode is the easiest for a door.

### 2. In Home Assistant

Settings → Devices & services → Add integration → **Kiosk Satellite Ring Intercom**.

| Box | What to put |
|---|---|
| Name shown on the kiosk | Anything, e.g. `Front Entrance` |
| Intercom key | Exactly the same key as on the tablet |
| Encrypt communications | The same setting as on the tablet |
| go2rtc stream address | `rtsp://127.0.0.1:8554/ring-intercom`, with your own stream name at the end |
| Ring ding sensor | Your ding sensor, e.g. `binary_sensor.front_entrance_ding`. Without it the door never calls by itself |
| Door lock | Your intercom's lock, e.g. `lock.front_entrance_lock`. Leave empty for no Door button |
| Kiosk to call | The tablet's device name in Kiosk Satellite, e.g. `Echo Show`. Blank calls the first one found |
| Port | Leave it, unless something else uses it |
| Network | The network your tablet is on |

<p align="center"><img src="screenshots/setup.png" width="480" alt="The setup form in Home Assistant"></p>

To change anything later: the three dots on the entry → **Reconfigure**. It reloads by itself.

### 3. Test it without a visitor

Developer Tools → Actions → **Kiosk Satellite Ring Intercom: Call a kiosk**. The tablet rings; answer it and the
Ring wakes up. You may hear nothing until somebody really presses the buzzer: on some buildings the
line is silent until then. Then get someone to ring the real button.

## Good to know

- **The Door button really opens the door.** The tick on it means Home Assistant accepted the unlock, not
  that the door moved. Test it once for real.
- **The button only shows on calls from the door to a tablet**, not when you call the door, and not on a phone.
- Kiosk Satellite draws the button. The integration can only choose its icon and label.
- **One kiosk is called per ring.** Ringing several at once is on the list.
- **One call at a time through one route.** Don't also open the same stream from a dashboard card or the Ring app.
- **Keep an eye on the battery** for the first days. An open Ring session drains it. After you hang up,
  the light on the Ring should go off. If it doesn't, please open an issue.

More in [docs/troubleshooting.md](docs/troubleshooting.md).

## Security

- Anyone who can use the tablet can press the Door button. Leave the lock box empty if you don't want that.
- Anyone with the intercom key can act as a kiosk on your network. Keep it private and turn encryption on.
- With encryption on, kiosks accept self-signed certificates without checking who they belong to. Use this
  on a network you trust.
- Never post your Ring refresh token, camera or device IDs. Don't expose go2rtc to the internet.

## Roadmap

- Call several kiosks at once
- Tests on other Ring Intercom models and other tablets

## Related

Don't use Kiosk Satellite? My earlier project does 2-way Ring audio with a dashboard:
[ha-ring-intercom-dashboard-2way-audio](https://github.com/endrius84/ha-ring-intercom-dashboard-2way-audio).

## Credits

- [HeedfulCrayon/kiosk-satellite-homeassistant-intercom](https://github.com/HeedfulCrayon/kiosk-satellite-homeassistant-intercom)
  by Nathan Borup and contributors. The kiosk side of this integration **is** their code: the files in
  `custom_components/ring_kiosk_intercom/vendor/` are unmodified copies, under their MIT licence.
- [Kiosk Satellite](https://github.com/jxlarrea/kiosk-satellite) by Xavier Larrea
- [go2rtc](https://github.com/AlexxIT/go2rtc) by AlexxIT and [ring-mqtt](https://github.com/tsightler/ring-mqtt) by tsightler

An independent project, not affiliated with or endorsed by Ring, Amazon, Kiosk Satellite or any project above.
It reaches Ring through go2rtc's **unofficial** Ring source, which can break at any time. Use it at your own risk.

## License

MIT, see [LICENSE](LICENSE).
