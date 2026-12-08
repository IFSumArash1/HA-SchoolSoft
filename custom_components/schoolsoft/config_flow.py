"""Config flow for SchoolSoft: BankID QR login with a polling progress step."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import (
    BankIdSession,
    SchoolSoftAuthError,
    SchoolSoftClient,
    SchoolSoftError,
    TokenPair,
    normalize_endpoint,
)
from .const import (
    BANKID_POLL_INTERVAL,
    BANKID_TIMEOUT,
    CONF_BASE_URL,
    CONF_PARENT_NAME,
    CONF_REFRESH_TOKEN,
    CONF_SCHOOL,
    CONF_USER_ID,
    DEFAULT_BASE_URL,
    DEFAULT_SCHOOL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class SchoolSoftConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the SchoolSoft BankID login flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: SchoolSoftClient | None = None
        self._school: str = DEFAULT_SCHOOL
        self._base_url: str = DEFAULT_BASE_URL
        self._bankid: BankIdSession | None = None
        self._login_task: asyncio.Task[TokenPair] | None = None
        self._tokens: TokenPair | None = None
        self._error: str | None = None
        # Note: do not use the name ``_reauth_entry_id`` here — recent Home
        # Assistant defines that as a read-only property on ConfigFlow, and
        # assigning to it raises AttributeError when the flow is constructed.
        self._reauth_id: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the school slug, then move to the BankID QR step."""
        if user_input is not None:
            self._base_url, self._school = normalize_endpoint(
                user_input.get(CONF_BASE_URL, DEFAULT_BASE_URL),
                user_input[CONF_SCHOOL],
            )
            self._client = SchoolSoftClient(
                async_create_clientsession(self.hass), self._school, self._base_url
            )
            return await self.async_step_bankid()

        schema = vol.Schema(
            {
                vol.Required(CONF_SCHOOL, default=DEFAULT_SCHOOL): str,
                vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_bankid(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the QR and poll BankID in the background until it resolves."""
        assert self._client is not None

        if self._login_task is None:
            try:
                self._bankid = await self._client.start_bankid()
            except SchoolSoftError as err:
                _LOGGER.error("BankID start failed: %s", err)
                return self.async_abort(reason="cannot_connect")
            self._login_task = self.hass.async_create_task(self._run_login())

        if not self._login_task.done():
            qr = self._bankid.qr_svg_b64 if self._bankid else ""
            token = self._bankid.autostart_token if self._bankid else ""
            # BankID universal link: tapping it on the same device opens the
            # BankID app with this session's autostart token. redirect=null
            # means "come back here yourself" — the server-side poll finishes
            # the login regardless of where the browser lands.
            launch = (
                f"https://app.bankid.com/?autostarttoken={token}&redirect=null"
                if token
                else ""
            )
            data_uri = f"data:image/svg+xml;base64,{qr}"
            return self.async_show_progress(
                step_id="bankid",
                progress_action="bankid",
                description_placeholders={
                    "qr": f"![BankID QR]({data_uri})" if qr else "",
                    "autostart": launch,
                },
                progress_task=self._login_task,
            )

        try:
            self._tokens = self._login_task.result()
        except SchoolSoftAuthError as err:
            _LOGGER.warning("BankID login failed: %s", err)
            self._error = str(err)
            return self.async_show_progress_done(next_step_id="failed")
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("BankID login error")
            self._error = str(err)
            return self.async_show_progress_done(next_step_id="failed")

        return self.async_show_progress_done(next_step_id="finish")

    async def _run_login(self) -> TokenPair:
        """Poll collect to completion, then exchange for tokens."""
        assert self._client is not None and self._bankid is not None
        waited = 0.0
        while waited < BANKID_TIMEOUT:
            status, _qr = await self._client.poll_bankid(self._bankid)
            if status == "complete":
                return await self._client.finish_bankid(self._bankid)
            await asyncio.sleep(BANKID_POLL_INTERVAL)
            waited += BANKID_POLL_INTERVAL
        raise SchoolSoftAuthError("BankID login timed out")

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the tokens and create (or update) the entry."""
        assert self._client is not None and self._tokens is not None
        try:
            parent = await self._client.get_parent(self._tokens.access_token)
        except SchoolSoftError as err:
            _LOGGER.error("Could not read guardian profile: %s", err)
            self._error = str(err)
            return await self.async_step_failed()

        data = {
            CONF_SCHOOL: self._school,
            CONF_BASE_URL: self._base_url,
            CONF_REFRESH_TOKEN: self._tokens.refresh_token,
            CONF_USER_ID: parent.user_id,
            CONF_PARENT_NAME: parent.name,
        }

        await self.async_set_unique_id(f"{self._school}:{parent.user_id}")
        if self._reauth_id:
            entry = self.hass.config_entries.async_get_entry(self._reauth_id)
            if entry:
                return self.async_update_reload_and_abort(entry, data=data)
        self._abort_if_unique_id_configured()
        title = parent.name or f"SchoolSoft ({self._school})"
        return self.async_create_entry(title=title, data=data)

    async def async_step_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user retry after a failed login."""
        if user_input is not None:
            self._login_task = None
            self._bankid = None
            self._tokens = None
            return await self.async_step_bankid()
        return self.async_show_form(
            step_id="failed",
            data_schema=vol.Schema({}),
            errors={"base": "login_failed"},
            description_placeholders={"error": self._error or "unknown"},
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Triggered when the stored refresh token is rejected."""
        self._reauth_id = self.context["entry_id"]
        self._school = entry_data[CONF_SCHOOL]
        self._base_url = entry_data.get(CONF_BASE_URL, DEFAULT_BASE_URL)
        self._client = SchoolSoftClient(
            async_create_clientsession(self.hass), self._school, self._base_url
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm", data_schema=vol.Schema({})
            )
        return await self.async_step_bankid()
