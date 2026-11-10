"""Only GitHub's webhook may come in through the public tunnel.

The Cloudflare tunnel makes the whole API reachable from the internet, but only
/webhooks/github needs to be (and it checks GitHub's signature). Anything else from outside
is refused, so a stranger who finds the tunnel address can't use DevAssist, even with
sign-in turned off. Requests through Cloudflare always carry a CF-Ray header, which
Cloudflare adds and a visitor can't remove.
"""

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

PUBLIC_PATHS = frozenset({"/webhooks/github", "/health"})


def is_from_tunnel(request: Request) -> bool:
    return "cf-ray" in request.headers


class PublicGuard(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if is_from_tunnel(request) and request.url.path not in PUBLIC_PATHS:
            return JSONResponse(
                {"detail": "Only GitHub webhooks are accepted at this address"}, status_code=403
            )
        return await call_next(request)
