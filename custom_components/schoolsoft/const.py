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
# The app-login flow returns the auth code in a redirect to this URI, which we
# read out of the response ourselves; its value is otherwise unused. (Unlike
# BankID, the username/password flow does not validate it against a whitelist.)
REDIRECT_URI = "http://127.0.0.1:43117/callback"

# The access token lives ~15 min; refresh comfortably inside that.
UPDATE_INTERVAL = timedelta(minutes=10)
