"""Constants for the SchoolSoft (guardian) integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "schoolsoft"

# Config entry keys
CONF_SCHOOL = "school"
CONF_BASE_URL = "base_url"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_USER_ID = "user_id"
CONF_PARENT_NAME = "parent_name"

DEFAULT_BASE_URL = "https://sms.schoolsoft.se"
DEFAULT_SCHOOL = "engelska"

# OAuth / app client used by the official "Vårdnadshavare" app.
CLIENT_ID = "vApp"
USER_TYPE = "parent"
# A loopback redirect the BankID flow reports the auth code to. The code is
# read out of the redirect ourselves; nothing actually listens on this port.
REDIRECT_URI = "http://127.0.0.1:43117/callback"

# The access token lives ~15 min; refresh comfortably inside that.
UPDATE_INTERVAL = timedelta(minutes=10)

# How long to keep polling BankID collect before giving up (seconds).
BANKID_TIMEOUT = 180
BANKID_POLL_INTERVAL = 2.0
