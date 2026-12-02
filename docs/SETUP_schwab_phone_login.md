# Schwab weekly login from the phone - one-time setup (ADR-010)

After this, the whole weekly routine is: Sunday 6 PM Telegram message -> tap -> Schwab login + 2FA ->
"Done ✅". About 20 seconds, phone only, laptop can be off.

## 1 · Schwab developer portal (phone or laptop, 2 min)

developer.schwab.com -> Dashboard -> your app -> **Modify**:

- Callback URL(s): keep `https://127.0.0.1` **and add**
  `https://cockpit.tailbb1c89.ts.net/schwab/callback`
  (several callbacks are separated by commas).
- Save. If the status flips to a pending / review state, wait until it reads **Ready For Use** again.

## 2 · NAS `.env` (/var/services/homes/drmithil/trading-intel/.env)

Fill in the Schwab block (App Key + Secret from the same app page - type them in yourself; they never
go in chat, git or a log):

```
SCHWAB_APP_KEY=<your app key>
SCHWAB_APP_SECRET=<your app secret>
SCHWAB_CALLBACK_URL=https://cockpit.tailbb1c89.ts.net/schwab/callback
SCHWAB_TOKEN_PATH=secrets/schwab_token.json
```

`SCHWAB_CALLBACK_URL` must match the portal entry exactly (https, no trailing slash).

## 3 · Ship the code + start the login server (NAS, SSH)

```
git push                                     # from the laptop, after committing
sudo sh /var/services/homes/drmithil/trading-intel/scripts/nas/deploy.sh     # cached build, seconds
sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_schwab.sh start
sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_schwab.sh status   # -> "ok (healthz)"
```

The container restarts by itself after a NAS reboot (`--restart unless-stopped`).

## 4 · Publish it on Tailscale (NAS, SSH, once)

```
TS=/var/packages/Tailscale/target/bin/tailscale
sudo $TS serve status                                    # see how the cockpit is served today
sudo $TS serve --bg --set-path /schwab http://127.0.0.1:8182
sudo $TS serve status                                    # cockpit AND /schwab both listed
```

Phone (Tailscale on): open `https://cockpit.tailbb1c89.ts.net/schwab` -> "No Schwab login yet" page.

If `--set-path` is rejected the NAS Tailscale package is old - update it in Package Center.

## 5 · DSM task for the Sunday nudge

Control Panel -> Task Scheduler -> Create -> Scheduled Task -> User-defined script, user **root**,
daily **18:00**:

```
bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh schwab_token_check
```

## 6 · First login (do it now)

Phone -> `https://cockpit.tailbb1c89.ts.net/schwab` -> **Log in to Schwab** -> Schwab login + 2FA ->
**Done ✅** page and a Telegram "✅ Schwab connected - good until ...".

The first time, Schwab may ask you to pick accounts and allow the app access - do that and continue.

## Troubleshooting

| What you see | Fix |
|---|---|
| Page won't open | Tailscale on the phone? `run_schwab.sh status`; `tailscale serve status` lists `/schwab`? |
| Schwab says the redirect / callback is invalid | Portal callback and `.env` `SCHWAB_CALLBACK_URL` differ, or the app is still in review |
| "This login link is old or was already used" | Tap **Try again** (a link works once, for 10 minutes) |
| "Schwab refused the token call (HTTP 401)" | App Key / Secret in `.env` wrong -> fix, `run_schwab.sh start` |
| No Sunday message | DSM task; `~/ti_schwab_token_check.log`; `run_job.sh schwab_token_check` by hand |
