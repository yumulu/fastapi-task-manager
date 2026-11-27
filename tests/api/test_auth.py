from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.schemas.token import Token
from app.schemas.user import UserRead

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
ME_URL = "/api/v1/users/me"

EMAIL = "alice@example.com"
PASSWORD = "password123"


def register(client: TestClient, email: str = EMAIL, password: str = PASSWORD):
    return client.post(REGISTER_URL, json={"email": email, "password": password})


def login(client: TestClient, email: str = EMAIL, password: str = PASSWORD):
    return client.post(LOGIN_URL, data={"username": email, "password": password})


def auth_headers(client: TestClient) -> dict[str, str]:
    register(client)
    token = login(client).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# --- register ---------------------------------------------------------------


def test_register_returns_created_user_without_password(client: TestClient) -> None:
    response = register(client)

    assert response.status_code == 201
    user = UserRead.model_validate(response.json())
    assert user.email == EMAIL
    assert user.role.value == "user"
    assert "password" not in response.json()


def test_register_normalizes_email(client: TestClient) -> None:
    response = register(client, email="  Alice@Example.COM  ")

    assert response.status_code == 201
    assert response.json()["email"] == EMAIL
    # The canonical form is what login has to accept.
    assert login(client, email=EMAIL).status_code == 200


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    register(client)

    response = register(client, email="ALICE@example.com")

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "CONFLICT"
    assert body["details"] == {"field": "email"}


def test_register_rejects_short_password(client: TestClient) -> None:
    response = client.post(REGISTER_URL, json={"email": EMAIL, "password": "short"})

    assert response.status_code == 422
    assert response.json()["details"][0]["field"] == "body.password"


def test_register_rejects_invalid_email(client: TestClient) -> None:
    response = client.post(REGISTER_URL, json={"email": "not-an-email", "password": PASSWORD})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_register_cannot_choose_role(client: TestClient) -> None:
    # ``role`` is not part of the schema, so it is ignored rather than honoured.
    response = client.post(
        REGISTER_URL,
        json={"email": EMAIL, "password": PASSWORD, "role": "admin"},
    )

    assert response.status_code == 201
    assert response.json()["role"] == "user"


# --- login ------------------------------------------------------------------


def test_login_returns_bearer_token(client: TestClient) -> None:
    register(client)

    response = login(client)

    assert response.status_code == 200
    token = Token.model_validate(response.json())
    assert token.token_type == "bearer"
    assert token.access_token
    assert token.expires_in > 0


def test_login_rejects_wrong_password(client: TestClient) -> None:
    register(client)

    response = login(client, password="wrong-password")

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_does_not_reveal_whether_email_exists(client: TestClient) -> None:
    register(client)
    wrong_password = login(client, password="wrong-password").json()
    unknown_email = login(client, email="nobody@example.com").json()

    assert wrong_password == unknown_email


def test_login_requires_form_body(client: TestClient) -> None:
    # JSON is rejected: the OAuth2 password flow expects a form.
    response = client.post(LOGIN_URL, json={"username": EMAIL, "password": PASSWORD})

    assert response.status_code == 422


# --- current user -----------------------------------------------------------


def test_me_requires_authentication(client: TestClient) -> None:
    response = client.get(ME_URL)

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_returns_current_user(client: TestClient) -> None:
    headers = auth_headers(client)

    response = client.get(ME_URL, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == EMAIL
    assert body["role"] == "user"
    assert "password" not in body


def test_me_rejects_malformed_token(client: TestClient) -> None:
    response = client.get(ME_URL, headers={"Authorization": "Bearer not-a-jwt"})

    assert response.status_code == 401


def test_me_rejects_token_with_non_numeric_subject(client: TestClient) -> None:
    # ``decode_access_token`` only checks that ``sub`` exists, so a correctly
    # signed token can still carry a subject that is not a user id. That must
    # be a clean 401, not an int() crash surfacing as 500.
    token, _ = create_access_token("not-a-user-id")

    response = client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    # Clients need the scheme to know how to retry.
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_rejects_expired_token(client: TestClient) -> None:
    user_id = register(client).json()["id"]
    expired, _ = create_access_token(user_id, expires_delta=timedelta(seconds=-1))

    response = client.get(ME_URL, headers={"Authorization": f"Bearer {expired}"})

    assert response.status_code == 401


def test_me_rejects_token_for_deleted_user(client: TestClient) -> None:
    token, _ = create_access_token(9999)

    response = client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


@pytest.mark.parametrize("header", ["", "Bearer", "Basic abc", "bearer "])
def test_me_rejects_broken_authorization_header(
    client: TestClient, header: str
) -> None:
    response = client.get(ME_URL, headers={"Authorization": header})

    assert response.status_code == 401
