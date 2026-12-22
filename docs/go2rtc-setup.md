# Set up the Ring stream in go2rtc

Do this first. The integration needs a go2rtc stream that already reaches your Ring Intercom.
You need go2rtc (the Home Assistant app/add-on, or standalone) and any computer with Node.js, once.

These are the same steps as in my earlier project,
[ha-ring-intercom-dashboard-2way-audio](https://github.com/endrius84/ha-ring-intercom-dashboard-2way-audio).
If you already set up its stream, skip to step 4.

## 1. Get a Ring refresh token (there is no API key)

Ring does not offer a normal API key or developer portal for this. What go2rtc (and ring-mqtt,
and the official integration) use is an **OAuth refresh token** for your Ring account, created
by the unofficial [`ring-client-api`](https://github.com/dgreif/ring) tooling. You create it once
on any computer that has Node.js:

```bash
npx -y -p ring-client-api@latest ring-auth-cli
```

1. Enter your **Ring e-mail and password**.
2. Enter the **2FA code** Ring sends you (SMS / authenticator app).
3. The tool prints a long string called the **refresh token**. Copy it somewhere safe.

Things to know:
- The token is as powerful as your Ring login. **Never commit it, post it, or paste it into screenshots.**
- Each integration should have its **own** token. The token shows up in Ring's *Control Center →
  Authorized Client Devices* (go2rtc appears as `ring-client-go`), where you can revoke it.
- Tokens are effectively **single use**: Ring rotates them. If you paste a token into go2rtc's
  web "Add → Ring" page, it is **consumed** and the same token will later fail with
  `401 invalid_grant`.
- go2rtc's own web login can fail with `406 Not Acceptable`. Creating the token with
  `ring-auth-cli` as above avoids that.

## 2. Find your intercom's `camera_id` and `device_id`

The go2rtc Ring source needs three values. The two IDs are listed by go2rtc itself:

1. Open go2rtc's web UI → **Add → Ring**, paste the refresh token from step 1 and log in.
2. It lists your Ring devices. Note the **camera id** and **device id** of your Intercom
   (the generated `ring:?camera_id=…&device_id=…` link shows both).
3. Because that page used up the token, run `ring-auth-cli` **again** to create a **fresh** token
   for the real configuration.

## 3. Add the stream to go2rtc

Copy [`go2rtc/go2rtc.yaml.example`](../go2rtc/go2rtc.yaml.example) into your go2rtc configuration and fill in the three
placeholders with the **fresh** token and the two IDs. All three values are required; no quotes;
write a trailing `==` in the token as `%3D%3D`. Restart go2rtc.
**Do not add the stream to `preload:`.**

## 4. Find the address

The stream address for the integration is `rtsp://<go2rtc host>:8554/<stream name>`. With the go2rtc app on the
same Home Assistant and the example above, that is `rtsp://127.0.0.1:8554/ring-intercom`.

If you set a username and password for RTSP in go2rtc, put them in the address:
`rtsp://user:password@host:8554/ring-intercom`.
