# SchoolSoft (Vårdnadshavare) — Home Assistant integration

Brings SchoolSoft **guardian** data into Home Assistant: each child's unread
news, assignments/tests, next calendar event, tomorrow's next lesson, today's
lunch, and a "PE next school day" binary sensor. It signs in with **mobile
BankID** (QR code shown inside the Home Assistant setup dialog) and keeps
itself signed in by rotating the SchoolSoft refresh token.

It mirrors the sensor idea of the InfoMentor integration, so both children's
school info can live side by side on a dashboard.

> ⚠️ **Unofficial and best-effort.** This uses the same private API as the
> official *Vårdnadshavare* app — there is no public API. It can break when
> SchoolSoft changes their app, its use may be against SchoolSoft's terms, and
> it holds a login to your children's full school records. Use at your own
> risk. See `NOTICE` for attribution and license.

## Status / honesty note

- The **token refresh and all data endpoints** are ported closely from the
  MIT `better-schoolsoft` project and are high-confidence.
- The **BankID login hand-off** (turning an approved BankID session into an
  OAuth code) is the one step that could not be fully verified ahead of time.
  During live probing, the browser flow's final
  `…/bankid/secure/redirect` call returned `401 {"userMessage":"No client"}`.
  The working browser implementations instead receive the code on their
  redirect and exchange it. This integration follows the redirect and reads
  the code out of it. **If the first sign-in fails with a "No client" error,
  that step needs a small adjustment for your instance** — see below.

## Install (Home Assistant 2026.11+)

HACS has been replaced by the built-in **Marketplace**. Add this as a custom
repository:

1. Push this folder to a **public GitHub repository** (the `custom_components/`
   layout here is already correct).
2. In Home Assistant: **Settings → Marketplace → Add from link** (top right).
3. Enter `your-github/schoolsoft-ha` and **Add**. Approve the GitHub device
   sign-in if prompted (read-only, public repos).
4. Select **SchoolSoft** in the list → **Install**.
5. **Restart Home Assistant** if a Repair asks you to.

Alternatively, copy `custom_components/schoolsoft/` into your HA
`config/custom_components/` folder and restart.

## Set up

1. **Settings → Devices & services → Add integration → SchoolSoft**.
2. Enter the school slug — for Internationella Engelska Skolan it is
   **`engelska`** (from `sms.schoolsoft.se/engelska/`). Leave the base URL as
   `https://sms.schoolsoft.se`.
3. A **BankID QR code** appears. Scan it with the BankID app and approve.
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

When the refresh token is eventually rejected, Home Assistant shows a **Reauth**
prompt — open it and scan BankID once more.

## Sensors that may need tuning after first real data

- **Assignments** and **schedule / PE** come from SchoolSoft's cookie-session
  endpoints (`/rest-api/parent/ps/assignments/start-page` and
  `/rest-api/parent/calendar/lessons/week/{week}`). Their exact field names
  weren't verifiable in advance, so the parsing is defensive and the raw data
  is kept in the entity attributes. After the first successful sync, check the
  `assignments` and schedule attributes and adjust `sensor.py` / `coordinator.py`
  (`_has_pe`, `_assignments_split`) to match the real field names if needed.

## The "No client" error

If sign-in fails with `No client`, SchoolSoft rejected the
`client_id` / `redirect_uri` pairing for this instance. Things to try, in
`custom_components/schoolsoft/const.py` and `api.py`:

1. Confirm `CLIENT_ID = "vApp"` and the route is the **parent** route.
2. The `redirect_uri` may need to match a value SchoolSoft accepts. The
   `_collect_auth_code` method in `api.py` is the single place that turns the
   approved BankID session into a code — that is where to adjust the final
   call (e.g. a different `secure/redirect` parameterisation, or reading the
   `code` from a 302 `Location`).
3. Compare against the live flow in your browser's dev tools while signing in
   to `sms.schoolsoft.se/engelska/` and match the exact final requests.

## Credits

Auth and API flow ported from the MIT-licensed
[`better-schoolsoft`](https://github.com/sebdanielsson/better-schoolsoft); the
[`schoolsoft-agent`](https://github.com/grimen/schoolsoft-agent) docs confirmed
the server-to-server token flow. See `NOTICE`.
