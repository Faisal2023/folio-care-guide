import os, socket, struct, time, calendar
from fastapi import Request, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from accounts import authenticate, permit, session, authdb, audit, digest
from store import actor, db

prod = os.getenv("FOLIO_MODE", "local") == "production"
origin = os.getenv("FOLIO_ORIGIN", "")
scanner = os.getenv("CLAMD_HOST")
if prod and (not origin.startswith("https://") or not scanner):
    raise RuntimeError("Configure HTTPS origin and ClamAV")
cookie = "__Host-folio" if prod else "folio_local"


def scanner_version():
    with socket.create_connection((scanner, 3310), timeout=5) as s:
        s.sendall(b"zVERSION\0")
        version = s.recv(1024).rstrip(b"\0").decode("ascii")
        timestamp = calendar.timegm(
            time.strptime(version.split("/")[-1], "%a %b %d %H:%M:%S %Y")
        )
        if not -86400 <= time.time() - timestamp <= 7 * 86400:
            raise ValueError("Stale signatures")
        return version


def scan(file):
    if not scanner:
        return
    try:
        scanner_version()
        with socket.create_connection((scanner, 3310), timeout=180) as s:
            s.sendall(b"zINSTREAM\0")
            while chunk := file.read(65536):
                s.sendall(struct.pack("!I", len(chunk)) + chunk)
            s.sendall(bytes(4))
            reply = s.makefile("rb").read(1024)
            if b"FOUND" in reply:
                raise HTTPException(422, "File rejected by scanner")
            if reply != b"stream: OK\0":
                raise HTTPException(503, "Scan incomplete")
    except (OSError, ValueError):
        raise HTTPException(503, "Scanner unavailable")
    finally:
        file.seek(0)


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$")
    password: str = Field(min_length=1, max_length=128)


def install(app):
    from urllib.parse import urlsplit

    allowed = (
        [urlsplit(origin).hostname, "localhost"]
        if prod
        else ["localhost", "127.0.0.1", "testserver", "[::1]"]
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request fields"}, 422)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path

        def error(code, msg):
            return JSONResponse(
                {"detail": msg}, code, headers={"Cache-Control": "no-store"}
            )

        if path.startswith("/api"):
            if request.method not in ("GET", "HEAD"):
                if request.headers.get("x-folio-request") != "1" or request.headers.get(
                    "origin", origin or str(request.base_url).rstrip("/")
                ) != (origin or str(request.base_url).rstrip("/")):
                    return error(
                        403, "Invalid request origin or missing X-Folio-Request"
                    )
                length = request.headers.get("content-length", "")
                if not length.isdigit():
                    return error(411, "Length required")
                maximum = (
                    201 * 1024**2
                    if path == "/api/documents"
                    else (2048 if path == "/api/login" else 12 * 1024**2)
                )
                if int(length) > maximum:
                    return error(413, "Request too large")
            if path != "/api/login":
                who = await run_in_threadpool(
                    session,
                    request.cookies.get(cookie),
                    request.headers.get("x-background") != "1",
                )
                if not who:
                    return error(401, "Sign in required")
                user = who["name"]
                if not await run_in_threadpool(permit, "api:" + user, 600):
                    return error(429, "Request limit reached")
                if path == "/api/audit" and who["role"] != "admin":
                    return error(403, "Administrator only")
                if who["role"] == "viewer" and (
                    (request.method != "GET" and path != "/api/logout")
                    or path.endswith("/original")
                ):
                    return error(403, "Read-only account")
                request.state.user = who
                actor.set(user)
            else:
                ip = (
                    request.headers.get("x-real-ip", "gateway")
                    if prod
                    else (request.client.host if request.client else "unknown")
                )
                if not await run_in_threadpool(permit, "signin:" + ip, 25):
                    return error(429, "Try again later")
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    @app.post("/api/login")
    def login(body: Credentials, response: Response):
        if not permit("account:" + body.username, 8, 300):
            raise HTTPException(429, "Try again later")
        try:
            result = authenticate(body.username, body.password)
        except BlockingIOError:
            raise HTTPException(429, "Login busy")
        if not result:
            raise HTTPException(401, "Invalid username or password")
        token, role = result
        response.set_cookie(
            cookie,
            token,
            max_age=28800,
            httponly=True,
            secure=prod,
            samesite="strict",
            path="/",
        )
        return dict(name=body.username, role=role)

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        with authdb() as c:
            c.execute(
                "delete from sessions where token=?", (digest(request.cookies[cookie]),)
            )
            audit(c, request.state.user["name"], "logout")
        response.delete_cookie(
            cookie, path="/", secure=prod, httponly=True, samesite="strict"
        )
        return {"ok": True}

    @app.get("/api/me")
    def me(request: Request):
        return request.state.user

    @app.get("/api/audit")
    def history(request: Request):
        if request.state.user["role"] != "admin":
            raise HTTPException(403)
        with authdb() as c:
            security = [
                dict(r)
                for r in c.execute("select * from audit order by id desc limit 500")
            ]
        with db() as c:
            documents = [
                dict(r)
                for r in c.execute(
                    "select doc,created,action,actor from events order by id desc limit 500"
                )
            ]
        return dict(security=security, documents=documents)
