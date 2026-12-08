"""Async client for the SchoolSoft guardian ("Vårdnadshavare") API.

This is a Python port of the auth and data flow reverse-engineered by the
MIT-licensed project ``sebdanielsson/better-schoolsoft`` (see NOTICE). That
project is a browser app; here the same endpoints are driven server-side with
aiohttp so Home Assistant can poll them.

Endpoints (``{base}`` defaults to ``https://sms.schoolsoft.se``):

Auth (``clientId=vApp``)
    GET  {base}/{school}/rest-api/login/parent/bankid/secure        -> QR + session
    GET  {base}/{school}/rest-api/login/parent/bankid/secure/collect -> poll
    GET  {base}/{school}/rest-api/login/parent/bankid/secure/redirect -> 302 ?code=
    POST {base}/{school}/rest-api/login/token?clientId=vApp&grantType=code&code=&codeVerifier=
    POST {base}/{school}/rest-api/login/token?clientId=vApp&grantType=refresh_token&refreshToken=

Eva data (``Authorization: Bearer``)
    GET {base}/{school}/eva/api/v1/parent
    GET {base}/{school}/eva/api/v2/parent/{uid}/schools/{org}/news?studentId=&langId=1
    GET {base}/{school}/eva/api/v1/parent/{uid}/schools/{org}/news/calendarevent/next?studentId=
    GET {base}/{school}/eva/api/v1/schools/{org}/student/{sid}/lessons/week/{w}/day/{d}/next?langId=1
    GET {base}/{school}/eva/api/v1/schools/{org}/lunchmenu/{week}
    GET {base}/{school}/eva/api/v1/parent/{uid}/schools/{org}/messages/inbox

Cookie session (JSESSIONID, minted from the Eva token)
    GET {base}/{school}/eva-apps/auth/login/parent    (headers: token,userId,orgId,childInFocus,...)
    GET {base}/{school}/rest-api/parent/ps/assignments/start-page?week=&year=
    GET {base}/{school}/rest-api/parent/calendar/lessons/week/{week}
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

_PKCE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
_APP_HEADERS = {"appos": "android", "appversion": "2.3.14", "deviceid": "home-assistant"}


class SchoolSoftError(Exception):
    """A SchoolSoft request failed."""


class SchoolSoftAuthError(SchoolSoftError):
    """Authentication failed or the stored token is no longer valid."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def normalize_endpoint(base_url: str, school: str) -> tuple[str, str]:
    """Clean up what the user typed into (base, school).

    People often paste the whole start-page URL
    (``https://sms.schoolsoft.se/engelska/react/#/parent/startpage``) into the
    base field, or leave a ``/engelska`` path on it. The REST path is built as
    ``{base}/{school}/rest-api/...`` so any stray path turns into a 404 served
    by the web front-end. Reduce the base to ``scheme://host`` and take the
    school as a single slug, borrowing it from the base path if the field is
    left empty.
    """
    base_url = (base_url or "").strip()
    school = (school or "").strip()

    parsed = urlparse(base_url if "://" in base_url else f"https://{base_url}")
    host = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else base_url
    path_segments = [seg for seg in parsed.path.split("/") if seg]

    if "://" in school:
        school_path = [seg for seg in urlparse(school).path.split("/") if seg]
        school = school_path[0] if school_path else ""
    else:
        school = school.strip("/").split("/")[0] if school.strip("/") else ""

    if not school and path_segments:
        school = path_segments[0]

    return host.rstrip("/"), school


def generate_pkce() -> tuple[str, str, str]:
    """Return (code_verifier, code_challenge, state), matching the SPA's PKCE."""
    verifier = "".join(secrets.choice(_PKCE_ALPHABET) for _ in range(128))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = "".join(secrets.choice(_PKCE_ALPHABET) for _ in range(24))
    return verifier, challenge, state


@dataclass
class BankIdSession:
    """An in-flight BankID login."""

    session_id: str
    qr_svg_b64: str
    autostart_token: str
    verifier: str
    state: str


@dataclass
class TokenPair:
    """An Eva OAuth token pair."""

    access_token: str
    refresh_token: str
    expires: int = 0


@dataclass
class Pupil:
    """One child of the signed-in guardian."""

    student_id: int
    first_name: str
    last_name: str
    org_id: int
    class_name: str = ""

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class ParentAccount:
    user_id: int
    name: str
    pupils: list[Pupil] = field(default_factory=list)


class SchoolSoftClient:
    """Drives the SchoolSoft guardian API for one account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        school: str,
        base_url: str,
    ) -> None:
        self._session = session
        self._base, self._school = normalize_endpoint(base_url, school)

    @property
    def _root(self) -> str:
        return f"{self._base}/{self._school}"

    def _login_params(self, state: str) -> dict[str, str]:
        from .const import CLIENT_ID, REDIRECT_URI

        return {"state": state, "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI}

    # ---------- BankID login ----------

    async def start_bankid(self) -> BankIdSession:
        """Begin a mobile BankID login and return the QR/session to display."""
        verifier, _challenge, state = generate_pkce()
        url = f"{self._root}/rest-api/login/parent/bankid/secure"
        data = await self._get_json(url, params=self._login_params(state))
        session_id = data.get("sessionId") or data.get("grandidObject", {}).get("sessionId")
        qr = data.get("QRCode") or data.get("grandidObject", {}).get("QRCode")
        autostart = data.get("autoStartToken") or data.get("grandidObject", {}).get(
            "autoStartToken"
        )
        if not session_id or not qr:
            raise SchoolSoftError("BankID start did not return a session/QR code")
        return BankIdSession(session_id, qr, autostart or "", verifier, state)

    async def poll_bankid(self, sess: BankIdSession) -> tuple[str, str | None]:
        """Poll once. Return (status, qr). status in pending|complete|failed.

        On a fresh QR the SVG is returned so the dialog can animate it.
        """
        url = f"{self._root}/rest-api/login/parent/bankid/secure/collect"
        params = {**self._login_params(sess.state), "grandidsession": sess.session_id}
        data = await self._get_json(url, params=params)
        grandid = data.get("grandidObject", data)
        # Completed: the collect payload carries the verified identity.
        if data.get("username") or data.get("userAttributes"):
            return "complete", None
        message = grandid.get("message") or {}
        status = message.get("status")
        if status == "complete":
            return "complete", None
        if status == "failed":
            raise SchoolSoftAuthError(
                f"BankID login failed: {message.get('hintCode', 'unknown')}"
            )
        new_qr = grandid.get("QRCode")
        return "pending", new_qr

    async def finish_bankid(self, sess: BankIdSession) -> TokenPair:
        """Turn an approved BankID session into an Eva token pair.

        The React SPA finishes by letting SchoolSoft redirect to
        ``redirect_uri?code=<code>&state=<state>`` and then exchanges the code.
        We follow that redirect manually to read the code, then exchange it.
        """
        code = await self._collect_auth_code(sess)
        return await self._exchange_code(code, sess.verifier)

    async def _collect_auth_code(self, sess: BankIdSession) -> str:
        url = f"{self._root}/rest-api/login/parent/bankid/secure/redirect"
        params = {**self._login_params(sess.state), "grandidsession": sess.session_id}
        async with self._session.get(
            url, params=params, headers=_APP_HEADERS, allow_redirects=False
        ) as resp:
            # Preferred: a 3xx to redirect_uri?code=...
            location = resp.headers.get("Location")
            if location:
                code = _code_from_url(location)
                if code:
                    return code
            body = await resp.text()
            if resp.status == 401 or "No client" in body:
                raise SchoolSoftAuthError(
                    "SchoolSoft rejected the login hand-off with "
                    f"'No client' (HTTP {resp.status}). The redirect_uri/client "
                    "pairing is not accepted for this instance. See the README "
                    "'No client' section."
                )
            code = _code_from_url(str(resp.url))
            if code:
                return code
            raise SchoolSoftAuthError(
                f"Could not read an auth code from the BankID redirect (HTTP {resp.status})."
            )

    async def _exchange_code(self, code: str, verifier: str) -> TokenPair:
        from .const import CLIENT_ID

        url = f"{self._root}/rest-api/login/token"
        params = {
            "clientId": CLIENT_ID,
            "grantType": "code",
            "code": code,
            "codeVerifier": verifier,
        }
        data = await self._post_json(url, params=params)
        return _token_from_json(data)

    # ---------- token refresh ----------

    async def refresh(self, refresh_token: str) -> TokenPair:
        """Exchange a refresh token for a new token pair (the refresh rotates)."""
        from .const import CLIENT_ID

        url = f"{self._root}/rest-api/login/token"
        params = {
            "clientId": CLIENT_ID,
            "grantType": "refresh_token",
            "refreshToken": refresh_token,
        }
        try:
            data = await self._post_json(url, params=params)
        except SchoolSoftAuthError:
            raise
        except SchoolSoftError as err:
            raise SchoolSoftAuthError(str(err)) from err
        return _token_from_json(data)

    # ---------- Eva (Bearer) data ----------

    async def get_parent(self, token: str) -> ParentAccount:
        data = await self._eva_get(f"{self._root}/eva/api/v1/parent", token)
        pupils: list[Pupil] = []
        for child in data.get("children", []) or []:
            schools = child.get("schools") or [{}]
            first_school = schools[0] if schools else {}
            pupils.append(
                Pupil(
                    student_id=int(child["studentId"]),
                    first_name=child.get("firstName", ""),
                    last_name=child.get("lastName", ""),
                    org_id=int(first_school.get("orgId", 0)),
                    class_name=first_school.get("className", ""),
                )
            )
        name = f"{data.get('firstName', '')} {data.get('lastName', '')}".strip()
        return ParentAccount(user_id=int(data["userId"]), name=name, pupils=pupils)

    async def get_news(self, token: str, user_id: int, pupil: Pupil) -> list[dict[str, Any]]:
        url = (
            f"{self._root}/eva/api/v2/parent/{user_id}/schools/{pupil.org_id}"
            f"/news?studentId={pupil.student_id}&langId=1"
        )
        return await self._eva_get_list(url, token)

    async def get_next_calendar_event(
        self, token: str, user_id: int, pupil: Pupil
    ) -> dict[str, Any] | None:
        url = (
            f"{self._root}/eva/api/v1/parent/{user_id}/schools/{pupil.org_id}"
            f"/news/calendarevent/next?studentId={pupil.student_id}"
        )
        return await self._eva_get(url, token)

    async def get_next_lesson(
        self, token: str, pupil: Pupil, when: date
    ) -> dict[str, Any] | None:
        week = when.isocalendar().week
        day = when.isoweekday()
        url = (
            f"{self._root}/eva/api/v1/schools/{pupil.org_id}/student/{pupil.student_id}"
            f"/lessons/week/{week}/day/{day}/next?langId=1"
        )
        return await self._eva_get(url, token)

    async def get_lunch_week(
        self, token: str, pupil: Pupil, when: date
    ) -> list[dict[str, Any]]:
        week = when.isocalendar().week
        url = f"{self._root}/eva/api/v1/schools/{pupil.org_id}/lunchmenu/{week}"
        return await self._eva_get_list(url, token)

    async def get_messages_inbox(
        self, token: str, user_id: int, pupil: Pupil
    ) -> list[dict[str, Any]]:
        url = (
            f"{self._root}/eva/api/v1/parent/{user_id}/schools/{pupil.org_id}"
            f"/messages/inbox"
        )
        return await self._eva_get_list(url, token)

    # ---------- cookie-session data ----------

    async def _mint_cookies(self, token: str, user_id: int, pupil: Pupil) -> None:
        """Trade the Eva token for a JSESSIONID bound to this child."""
        url = f"{self._root}/eva-apps/auth/login/parent"
        headers = {
            "token": token,
            "userId": str(user_id),
            "orgId": str(pupil.org_id),
            "childInFocus": str(pupil.student_id),
            "userOS": "android",
            "language": "sw",
        }
        async with self._session.get(
            url, headers=headers, allow_redirects=False
        ) as resp:
            # A 3xx is expected; it carries the Set-Cookie. 2xx is fine too.
            if resp.status >= 400:
                raise SchoolSoftError(f"Cookie session bootstrap failed ({resp.status})")

    async def get_assignments(
        self, token: str, user_id: int, pupil: Pupil, when: date
    ) -> list[dict[str, Any]]:
        """Assignments/tests for the pupil's current week (cookie session)."""
        await self._mint_cookies(token, user_id, pupil)
        iso = when.isocalendar()
        url = (
            f"{self._root}/rest-api/parent/ps/assignments/start-page"
            f"?week={iso.week}&year={iso.year}"
        )
        return await self._cookie_get_list(url)

    async def get_schedule_week(
        self, token: str, user_id: int, pupil: Pupil, when: date
    ) -> Any:
        """The pupil's lessons for the ISO week of ``when`` (cookie session)."""
        await self._mint_cookies(token, user_id, pupil)
        week = when.isocalendar().week
        url = f"{self._root}/rest-api/parent/calendar/lessons/week/{week}"
        return await self._cookie_get(url)

    # ---------- low-level helpers ----------

    async def _get_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        async with self._session.get(url, params=params, headers=_APP_HEADERS) as resp:
            return await _json_or_raise(resp)

    async def _post_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        async with self._session.post(url, params=params, headers=_APP_HEADERS) as resp:
            return await _json_or_raise(resp)

    async def _eva_get(self, url: str, token: str) -> Any:
        headers = {"Authorization": f"Bearer {token}", **_APP_HEADERS}
        async with self._session.get(url, headers=headers) as resp:
            if resp.status == 401:
                raise SchoolSoftAuthError("Eva token rejected (401)")
            return await _json_or_raise(resp, allow_empty=True)

    async def _eva_get_list(self, url: str, token: str) -> list[dict[str, Any]]:
        data = await self._eva_get(url, token)
        return data if isinstance(data, list) else []

    async def _cookie_get(self, url: str) -> Any:
        async with self._session.get(url, headers=_APP_HEADERS) as resp:
            if resp.status == 401:
                raise SchoolSoftAuthError("Cookie session rejected (401)")
            return await _json_or_raise(resp, allow_empty=True)

    async def _cookie_get_list(self, url: str) -> list[dict[str, Any]]:
        data = await self._cookie_get(url)
        return data if isinstance(data, list) else []


def _token_from_json(data: dict[str, Any]) -> TokenPair:
    access = data.get("access_token")
    refresh = data.get("refresh_token")
    if not access or not refresh:
        raise SchoolSoftAuthError("Token response missing access/refresh token")
    return TokenPair(access, refresh, int(data.get("expires", 0) or 0))


def _code_from_url(url: str) -> str | None:
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    for part in (parsed.query, parsed.fragment):
        if part and "code=" in part:
            codes = parse_qs(part).get("code")
            if codes:
                return codes[0]
    return None


async def _json_or_raise(resp: aiohttp.ClientResponse, allow_empty: bool = False) -> Any:
    text = await resp.text()
    if resp.status >= 400:
        detail = text[:200]
        if resp.status in (401, 403) or "No client" in detail:
            raise SchoolSoftAuthError(f"HTTP {resp.status}: {detail}")
        raise SchoolSoftError(f"HTTP {resp.status}: {detail}")
    if not text:
        if allow_empty:
            return None
        raise SchoolSoftError("Empty response")
    try:
        import json

        return json.loads(text)
    except ValueError as err:
        raise SchoolSoftError(f"Invalid JSON response: {text[:120]}") from err
