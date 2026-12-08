"""Config flow for SchoolSoft: app username/password with a TOTP second step.

Guardian ("Vårdnadshavare") accounts sign in with an *app* username and
password; SchoolSoft then forces a TOTP (Google Authenticator) code. We do
that once here, exchange the resulting auth code for an Eva token pair, and
store only the rotating refresh token — the coordinator keeps it alive from
then on without any further interaction.

(BankID is intentionally not used: SchoolSoft rejects the BankID web auth-code
hand-off for non-registered clients with HTTP 401 "No client".)
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import (
    PasswordLogin,
    SchoolSoftAuthError,
    SchoolSoftClient,
    SchoolSoftError,
    TokenPair,
    normalize_endpoint,
)
from .const import (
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
    """Handle the SchoolSoft app-login flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: SchoolSoftClient | None = None
        self._school: str = DEFAULT_SCHOOL
        self._base_url: str = DEFAULT_BASE_URL
        self._pending: PasswordLogin | None = None
        self._tokens: TokenPair | None = None
        self._reauth_id: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect school + app credentials and start the login."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._base_url, self._school = normalize_endpoint(
                user_input.get(CONF_BASE_URL, DEFAULT_BASE_URL),
                user_input[CONF_SCHOOL],
            )
            self._client = SchoolSoftClient(
                async_create_clientsession(self.hass), self._school, self._base_url
            )
            try:
                result = await self._client.start_password(
                    user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except SchoolSoftAuthError:
                errors["base"] = "invalid_auth"
            except SchoolSoftError:
                errors["base"] = "cannot_connect"
            else:
                if isinstance(result, TokenPair):
                    self._tokens = result
                    return await self.async_step_finish()
                self._pending = result
                return await self.async_step_totp()

        schema = vol.Schema(
            {
                vol.Required(CONF_SCHOOL, default=self._school): str,
                vol.Required(CONF_BASE_URL, default=self._base_url): str,
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_totp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the TOTP (authenticator) code and finish authentication."""
        assert self._client is not None and self._pending is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._tokens = await self._client.submit_2fa(
                    self._pending, user_input["code"]
                )
            except SchoolSoftAuthError:
                errors["base"] = "invalid_code"
            except SchoolSoftError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_finish()

        return self.async_show_form(
            step_id="totp",
            data_schema=vol.Schema({vol.Required("code"): str}),
            errors=errors,
        )

    async def async_step_finish(self) -> ConfigFlowResult:
        """Read the guardian profile and create (or update) the entry."""
        assert self._client is not None and self._tokens is not None
        try:
            parent = await self._client.get_parent(self._tokens.access_token)
        except SchoolSoftError:
            return self.async_abort(reason="cannot_connect")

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

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Triggered when the stored refresh token is rejected."""
        self._reauth_id = self.context["entry_id"]
        self._school = entry_data[CONF_SCHOOL]
        self._base_url = entry_data.get(CONF_BASE_URL, DEFAULT_BASE_URL)
        return await self.async_step_user()
