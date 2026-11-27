import logging

from fastapi.testclient import TestClient

from app.schemas.common import ErrorResponse, ValidationErrorDetail


def test_business_error_uses_shared_contract(error_client: TestClient) -> None:
    response = error_client.get("/boom/not-found")

    assert response.status_code == 404
    # Parsing the body with the Pydantic model keeps the documented contract
    # and the actual response from drifting apart.
    error = ErrorResponse.model_validate(response.json())
    assert error.code == "NOT_FOUND"
    assert error.message == "Task not found"
    assert error.details is None


def test_conflict_error_keeps_structured_details(error_client: TestClient) -> None:
    response = error_client.get("/boom/conflict")

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "CONFLICT"
    assert body["details"] == {"field": "deleted_at"}


def test_validation_error_lists_fields_without_echoing_input(
    error_client: TestClient,
) -> None:
    response = error_client.post(
        "/boom/validate", json={"email": "not-an-email", "quantity": 0}
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "Request validation failed"

    details = [ValidationErrorDetail.model_validate(item) for item in body["details"]]
    assert {detail.field for detail in details} == {"body.email", "body.quantity"}
    assert all(detail.message for detail in details)

    # The rejected values must not be reflected back to the caller.
    assert "not-an-email" not in response.text


def test_malformed_json_returns_validation_error(error_client: TestClient) -> None:
    response = error_client.post(
        "/boom/validate",
        content=b'{"email": ',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"][0]["field"].startswith("body")


def test_unknown_route_returns_shared_contract(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert body["message"]
    assert body["details"] is None


def test_method_not_allowed_keeps_allow_header(client: TestClient) -> None:
    response = client.post("/health")

    assert response.status_code == 405
    assert response.json()["code"] == "METHOD_NOT_ALLOWED"
    assert "GET" in response.headers["allow"]


def test_unexpected_exception_returns_opaque_500(error_client: TestClient) -> None:
    response = error_client.get("/boom/unhandled")

    assert response.status_code == 500
    body = response.json()
    assert body == {
        "code": "INTERNAL_ERROR",
        "message": "Internal server error",
        "details": None,
    }
    # No traceback, file path, SQL or secret may leak into the response.
    for leaked in ("hunter2", "secret.db", "Traceback", "RuntimeError"):
        assert leaked not in response.text


def test_server_side_app_error_is_logged_but_still_structured(
    error_client: TestClient, caplog
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.core.error_handlers"):
        response = error_client.get("/boom/app-5xx")

    assert response.status_code == 503
    body = ErrorResponse.model_validate(response.json())
    assert body.code == "STORAGE_UNAVAILABLE"
    assert body.details == {"retry_after": 30}

    # A 5xx AppError means a dependency broke, so it must reach the logs even
    # though the caller only receives the agreed contract.
    assert "Application error on GET /boom/app-5xx" in caplog.text
    assert "upstream storage unavailable" in caplog.text


def test_http_exception_with_structured_detail_moves_it_to_details(
    error_client: TestClient,
) -> None:
    response = error_client.get("/boom/http-detail")

    assert response.status_code == 404
    body = response.json()
    # ``message`` stays a readable string; the dict is exposed as ``details``
    # so clients never receive a JSON object where a string was promised.
    assert body["message"] == "Resource not found"
    assert body["details"] == {"reason": "gateway"}
