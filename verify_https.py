"""Deployment smoke test using an admin account in a dedicated test workspace."""

import httpx, os, ssl

origin = os.environ["FOLIO_ORIGIN"]
with httpx.Client(
    base_url=origin + "/api/",
    verify=ssl.create_default_context(cafile=os.getenv("BENCH_CA")),
    trust_env=False,
    headers={"Origin": origin, "X-Folio-Request": "1"},
) as c:
    assert c.get("documents").status_code == 401
    response = c.post(
        "login",
        json={
            "username": os.environ["CHECK_USER"],
            "password": os.environ["CHECK_PASSWORD"],
        },
    )
    response.raise_for_status()
    cookie = response.headers["set-cookie"].lower()
    assert all(
        v in cookie for v in ["__host-folio", "secure", "httponly", "samesite=strict"]
    )
    assert "strict-transport-security" in response.headers
    assert (
        c.post("logout", headers={"Origin": "https://unrelated.invalid"}).status_code
        == 403
    )
    stats = c.get("operations").raise_for_status().json()
    assert stats["scanner"]
    print(
        "TLS, HSTS, secure cookie, CSRF and scanner readiness passed.", stats["scanner"]
    )
    # Standard harmless EICAR diagnostic string, assembled only in memory.
    diagnostic = bytes.fromhex(
        "58354f2150254041505b345c505a58353428505e2937434329377d2445494341522d5354414e444152442d414e544956495255532d544553542d46494c452124482b482a"
    )
    batch = [
        ("files", ("control.csv", b"Invoice,Total\n123,456")),
        ("files", ("diagnostic.csv", diagnostic)),
    ]
    before = c.get("documents").json()["total"]
    r = c.post("documents", files=batch)
    assert (
        r.status_code == 422 and r.json()["detail"] == "File rejected by scanner"
    ), r.status_code
    assert c.get("documents").json()["total"] == before
    print("Antivirus rejected the entire mixed batch before publication.")
    assert c.post("logout").is_success and c.get("me").status_code == 401
    print("Logout revoked access.")
