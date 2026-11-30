"""Cloudflare Worker entry point.

This is the only module that imports the Cloudflare `workers` runtime.
Agents, schemas and rules live in the `priorauth` package and are plain
Python, so tests can run them on a normal machine without the Workers runtime.
"""

import json
from urllib.parse import urlparse

from workers import Response, WorkerEntrypoint


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        path = urlparse(request.url).path
        if path == "/health":
            return Response(
                json.dumps({"ok": True}),
                headers={"content-type": "application/json"},
            )
        return Response("not found", status=404)
