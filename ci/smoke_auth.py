"""Exercise a disposable application via its HTTP entry point, without inference."""
import json
import secrets
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8080/api"


def request(path, *, body=None, token=None, status=200):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    try:
        response = urlopen(Request(BASE + path, data=data, headers=headers), timeout=15)
    except HTTPError as exc:
        response = exc
    with response:
        if response.status != status:
            raise RuntimeError(f"{path}: expected HTTP {status}, got {response.status}")
        return json.load(response)


def main():
    credentials = {
        "email": f"smoke-{secrets.token_hex(8)}@example.test",
        "password": secrets.token_hex(24),
    }
    request("/health")
    request("/auth/register", body=credentials)
    token = request("/auth/login", body=credentials)["token"]
    user = request("/auth/me", token=token)
    if user["email"] != credentials["email"]:
        raise RuntimeError("Login returned the wrong user")
    request("/auth/login", body={**credentials, "password": "invalid-password"}, status=401)
    request("/auth/me", status=401)
    print("Health, registration, login and authorization passed.")


if __name__ == "__main__":
    main()
