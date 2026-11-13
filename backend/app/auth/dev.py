"""Development identity (`X-Dev-User`), honoured only when settings allow it.

`Settings.dev_auth_active` is true only when `APP_ENV` is development or test
AND `DEV_AUTH_ENABLED=true`; production refuses to start with it enabled. It
is never inferred from missing Clerk or model keys.
"""

from __future__ import annotations

import re

from app.auth.principal import VerifiedIdentity
from app.models.identity import AuthProvider

DEV_USER_HEADER = "X-Dev-User"
_VALID_DEV_USER = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")


def parse_dev_identity(value: str) -> VerifiedIdentity | None:
    name = value.strip()
    if not _VALID_DEV_USER.fullmatch(name):
        return None
    return VerifiedIdentity(provider=AuthProvider.DEV, external_id=name, display_name=name)
