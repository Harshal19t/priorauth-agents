import pytest

from priorauth.security import MIN_TOKEN_LENGTH, Role, authenticate, tokens_configured

CLIENT = "c" * 32
REVIEWER = "r" * 32


def test_each_token_gives_its_own_role() -> None:
    assert authenticate(f"Bearer {CLIENT}", CLIENT, REVIEWER) == Role.CLIENT
    assert authenticate(f"Bearer {REVIEWER}", CLIENT, REVIEWER) == Role.REVIEWER


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        f"Basic {CLIENT}",
        CLIENT,  # no scheme
        f"Bearer {CLIENT}x",
        f"Bearer {CLIENT[:-1]}",
        "Bearer " + "z" * 32,
    ],
)
def test_anything_else_is_nobody(header: str | None) -> None:
    assert authenticate(header, CLIENT, REVIEWER) is None


def test_scheme_is_case_insensitive_but_the_token_is_exact() -> None:
    assert authenticate(f"bearer {CLIENT}", CLIENT, REVIEWER) == Role.CLIENT
    assert authenticate(f"BEARER {CLIENT.upper()}", CLIENT, REVIEWER) is None


@pytest.mark.parametrize(
    ("client", "reviewer"),
    [
        (None, REVIEWER),
        (CLIENT, None),
        ("", ""),
        ("short", REVIEWER),
        (CLIENT, "s" * (MIN_TOKEN_LENGTH - 1)),
        (CLIENT, CLIENT),  # equal tokens would merge the roles
    ],
)
def test_bad_configuration_fails_closed(client: str | None, reviewer: str | None) -> None:
    assert not tokens_configured(client, reviewer)
    assert authenticate(f"Bearer {CLIENT}", client, reviewer) is None
    assert authenticate("Bearer ", client, reviewer) is None


def test_good_configuration_is_accepted() -> None:
    assert tokens_configured(CLIENT, REVIEWER)
