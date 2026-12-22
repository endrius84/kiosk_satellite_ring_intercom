# Troubleshooting

The reason a call failed is in Settings → System → Logs. Search for **Ring audio stopped** or **ring_kiosk_intercom**.

| What you see | Likely cause | Fix |
|---|---|---|
| Integration not found, or "Not loaded" after an update | The folder is nested twice | `manifest.json` must be directly inside `custom_components/ring_kiosk_intercom/`. Move it up and restart |
| `No kiosk called "..." has been found` | The name doesn't match, or the tablet isn't visible | Use the device name from Kiosk Satellite. Turn on Remote Administration, Find other kiosks and Intercom |
| `Kiosk is not ready: tls` | Encryption is on at one end only | Set it the same on both, then reload the integration |
| `Kiosk is not ready: key` | Different intercom keys | Copy the key again. It is case sensitive |
| `Kiosk is not ready: dnd` or `off` | The tablet is on Do not disturb, or its intercom is off | Change it in Kiosk Satellite |
| A real ring does nothing, but "Call a kiosk" works | Wrong ding sensor | Watch the sensor in Developer Tools → States while someone rings. With both Ring integrations installed there may be two; pick the one that changes |
| `go2rtc could not open the stream` | Wrong stream name, or Ring refused the token | Check the name. See [go2rtc-setup.md](go2rtc-setup.md) for tokens |
| `go2rtc wants a username and password` | RTSP login is set in go2rtc | Put it in the address: `rtsp://user:password@host:8554/name` |
| `this go2rtc stream has no two-way Opus audio` | The stream isn't a direct `ring:` source | Use the Ring stream itself, not an ffmpeg copy of it |
| Connected but silent | On some buildings the line is dead until someone presses the buzzer | Test with a real ring |
| No Door button | No lock chosen, an old Kiosk Satellite, or you called the door | Pick a lock in Reconfigure. Needs Kiosk Satellite 2026.11.24+. It only shows on calls coming from the door |
| Door button shows an error mark | The lock is unavailable or didn't answer in 3 seconds | Try the lock from Home Assistant first |
| Squealing | The tablet's speaker feeds back into the door | Lower the intercom volume, or use Push to talk |
| Light on the Ring stays on after hanging up | Something still has a Ring session open | Close go2rtc web pages, dashboard cards and the Ring app. If it still stays on, open an issue |

## Reporting a problem

Please include your Ring Intercom model, and the versions of Home Assistant, go2rtc and Kiosk Satellite.
Remove your intercom key, Ring token, and camera and device IDs from anything you paste.
