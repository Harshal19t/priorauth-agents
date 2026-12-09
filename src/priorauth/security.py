"""Who is calling? Bearer-token authentication with two roles.

client   may create cases and read them
reviewer may read cases and record decisions

Tokens are secrets set outside the code (wrangler secret / .dev.vars). If they
are missing, too short, or identical, the service refuses everything but
/health: it fails closed instead of running open.
"""

import hmac
from enum import StrEnum

MIN_TOKEN_LENGTH = 20


class Role(StrEnum):
    CLIENT = "client"
    REVIEWER = "reviewer"


def tokens_configured(client_token: str | None, reviewer_token: str | None) -> bool:
    if not client_token or not reviewer_token:
        return False
    if len(client_token) < MIN_TOKEN_LENGTH or len(reviewer_token) < MIN_TOKEN_LENGTH:
        return False
    return client_token != reviewer_token  # equal tokens would merge the two roles


def _same(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())  # constant time


def authenticate(
    authorization: str | None, client_token: str | None, reviewer_token: str | None
) -> Role | None:
    """Return the caller's role, or None. Never says which part was wrong."""
    if not tokens_configured(client_token, reviewer_token) or not authorization:
        return None
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer" or not given:
        return None
    given = given.strip()
    assert client_token is not None and reviewer_token is not None  # for the type checker
    is_client = _same(given, client_token)
    is_reviewer = _same(given, reviewer_token)  # both compared, so timing does not leak
    if is_client:
        return Role.CLIENT
    if is_reviewer:
        return Role.REVIEWER
    return None
