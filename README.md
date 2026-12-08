# SchoolSoft (Vårdnadshavare) — Home Assistant integration

Brings SchoolSoft **guardian** data into Home Assistant: each child's unread
news, assignments/tests, next calendar event, tomorrow's next lesson, today's
lunch, and a "PE next school day" binary sensor. It signs in with your
SchoolSoft **app username and password** (plus a one-time authenticator code)
and keeps itself signed in by rotating the SchoolSoft refresh token — no
further interaction after setup.

It mirrors the sensor idea of the InfoMentor integration, so both children's
school info can live side by side on a dashboard.

> ⚠️ **Unofficial and best-effort.** This uses the same private API as the
> official *Vårdnadshavare* app — there is no public API. It can break when
> SchoolSoft changes their app, its use may be against SchoolSoft's terms, and
> it holds a login to your children's full school records. Use at your own
> risk. See `NOTICE` for attribution and license.

## Why username/password and not BankID?

The guardian **BankID** web flow cannot be completed by a third-party client:
SchoolSoft issues the authorization code only via
`…/bankid/secure/redirect`, which returns `401 {"userMessage":"No client"}`
for any client/`redirect_uri` that is not one of SchoolSoft's own registered
ones. This was verified with live BankID sign-ins — it fails the same way in a
real browser. The **app username/password** flow has no such restriction, so
this integration uses it.

Guardian accounts have a **mandatory TOTP** second factor (Google
Authenticator), so setup asks for a 6-digit code once. After that the rotating
refresh token keeps the integration signed in on its own.

## Before you start — set up an app login in SchoolSoft

If you normally sign in with BankID only, create an app login first:

1. Sign in to SchoolSoft as a guardian.
2. In **Settings**, set an **app username and password**.
3. Set up **two-factor authentication (Google Authenticator / TOTP)** — this is
   mandatory for guardian accounts. Keep your authenticator app handy.

## Install (Home Assistant 2026.11+)

HACS has been replaced by the built-in **Marketplace**. Add this as a custom
repository:

1. In Home Assistant: **Settings → Marketplace → Add from link** (top right).
2. Enter `IFSumArash1/HA-SchoolSoft` and **Add**. Approve the GitHub device
   sign-in if prompted (read-only, public repos).
3. Select **SchoolSoft** in the list → **Install**.
4. **Restart Home Assistant**.

Alternatively, copy `custom_components/schoolsoft/` into your HA
`config/custom_components/` folder and restart.

## Set up

1. **Settings → Devices & services → Add integration → SchoolSoft**.
2. Enter the school slug — for Internationella Engelska Skolan it is
   **`engelska`** (from `sms.schoolsoft.se/engelska/`). Leave the base URL as
   `https://sms.schoolsoft.se`. Enter your **app username and password**.
3. Enter the **6-digit authenticator code** when prompted (one time).
4. The integration finds your children automatically and creates a device per
   child with these entities:

| Entity | What it shows |
| --- | --- |
| `sensor.…_unread_news` | Count of unread news; `news` attribute has the list |
| `sensor.…_assignments` | Count of upcoming assignments; `overdue` in attributes |
| `sensor.…_next_event` | Title of the next calendar event |
| `sensor.…_next_lesson_tomorrow` | Next lesson on the next day |
| `sensor.…_lunch_today` | Today's lunch (full menu in attributes) |
| `binary_sensor.…_pe_next_school_day` | On when PE/idrott is scheduled |

The integration stores only the rotating **refresh token** — not your password.
If the refresh token is eventually rejected, Home Assistant shows a **Reauth**
prompt; sign in again with your app username/password and a fresh code.

## Sensors that may need tuning after first real data

- **Assignments** and **schedule / PE** come from SchoolSoft's cookie-session
  endpoints (`/rest-api/parent/ps/assignments/start-page` and
  `/rest-api/parent/calendar/lessons/week/{week}`). Their exact field names
  weren't verifiable in advance, so the parsing is defensive and the raw data
  is kept in the entity attributes. After the first successful sync, check the
  `assignments` and schedule attributes and adjust `sensor.py` / `coordinator.py`
  (`_has_pe`, `_assignments_split`) to match the real field names if needed.

## Troubleshooting

- **"Wrong username or password, or this account has no app password set."** —
  you need an *app* username/password set in SchoolSoft settings (BankID alone
  is not enough). See "Before you start" above.
- **The verification code was not accepted** — the TOTP code is time-based;
  make sure your phone's clock is correct and enter a fresh code.

## Credits

Auth and API flow ported from the MIT-licensed
[`better-schoolsoft`](https://github.com/sebdanielsson/better-schoolsoft); the
[`schoolsoft-agent`](https://github.com/grimen/schoolsoft-agent) docs confirmed
the server-to-server token flow. See `NOTICE`.
