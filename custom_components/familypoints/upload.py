"""Beveiligde foto-upload voor FamilyPoints."""

from __future__ import annotations

import asyncio
import inspect
import os
from datetime import datetime, timedelta
from pathlib import Path
import re
from typing import Any

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
CHUNK_BYTES = 256 * 1024
ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
SAFE_INSTANCE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class FamilyPointsUploadView(HomeAssistantView):
    """Ontvangt geauthenticeerde FamilyPoints-fotobewijzen."""

    url = "/api/familypoints/upload"
    name = "api:familypoints:upload"
    requires_auth = True

    def __init__(self, hass: HomeAssistant, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator

    async def post(self, request: web.Request) -> web.Response:
        """Valideer en sla één foto atomair op."""
        user_id = getattr(request.get("hass_user"), "id", None)
        if not user_id:
            raise Unauthorized("Home Assistant-authenticatie vereist")
        if request.content_type != "multipart/form-data":
            raise web.HTTPUnsupportedMediaType(text="multipart/form-data vereist")

        try:
            form = await request.post()
        except (ValueError, web.HTTPException) as err:
            raise web.HTTPBadRequest(text="Ongeldige multipart-invoer") from err
        instance_id = str(form.get("instance_id", "")).strip()
        upload = form.get("file")
        if not SAFE_INSTANCE_ID.fullmatch(instance_id):
            raise web.HTTPBadRequest(text="Ongeldige taak-ID")
        if upload is None or not getattr(upload, "file", None):
            raise web.HTTPBadRequest(text="Bestandsveld 'file' ontbreekt")

        instance = self.coordinator.data.task_instances.get(instance_id)
        member = self.coordinator.data.members.get(user_id)
        if (
            instance is None
            or member is None
            or not member.actief
            or (
                user_id not in instance.toegewezen_user_ids
                and getattr(member, "rol", None) != "ouder"
            )
        ):
            raise web.HTTPForbidden(text="Geen toestemming voor deze taak")

        content_type = str(getattr(upload, "content_type", "")).lower()
        if content_type not in ALLOWED_TYPES:
            raise web.HTTPUnsupportedMediaType(
                text="Alleen JPEG, PNG of WebP toegestaan"
            )
        extension = ALLOWED_TYPES[content_type]

        upload_dir = (
            Path(self.hass.config.config_dir)
            / "www"
            / "familypoints"
            / "uploads"
        )
        await asyncio.to_thread(upload_dir.mkdir, parents=True, exist_ok=True)
        timestamp = int(datetime.now().timestamp() * 1_000_000)
        filename = f"{instance_id}_{timestamp}{extension}"
        destination = upload_dir / filename
        try:
            await self.hass.async_add_executor_job(
                _save_upload, upload.file, destination, content_type
            )
        except Exception:
            destination.unlink(missing_ok=True)
            raise

        await asyncio.to_thread(_cleanup_old_uploads, upload_dir)
        return web.json_response(
            {"foto_url": f"/local/familypoints/uploads/{destination.name}"}
        )


def _cleanup_old_uploads(upload_dir: Path, days: int = 14) -> int:
    retention = timedelta(days=max(0, int(days)))
    cutoff = datetime.now().timestamp() - retention.total_seconds()
    if not upload_dir.exists():
        return 0
    removed = 0
    for path in upload_dir.iterdir():
        try:
            if (
                path.is_file()
                and not path.is_symlink()
                and path.stat().st_mtime < cutoff
                and path.suffix.lower() in {".jpg", ".png", ".webp"}
            ):
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _save_upload(source: Any, destination: Path, content_type: str) -> None:
    written = 0
    first = bytearray()
    with destination.open("xb") as output:
        while chunk := source.read(CHUNK_BYTES):
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                raise web.HTTPRequestEntityTooLarge(
                    max_size=MAX_UPLOAD_BYTES, actual_size=written
                )
            if len(first) < 12:
                first.extend(chunk[: 12 - len(first)])
                required = 3 if content_type == "image/jpeg" else 8
                if content_type == "image/webp":
                    required = 12
                if len(first) >= required:
                    _validate_magic(bytes(first), content_type)
            output.write(chunk)
        if written == 0:
            raise web.HTTPBadRequest(text="Leeg bestand")
        _validate_magic(bytes(first), content_type)
        os.fsync(output.fileno())


def _validate_magic(header: bytes, content_type: str) -> None:
    valid = (
        (content_type == "image/jpeg" and header.startswith(b"\xff\xd8\xff"))
        or (
            content_type == "image/png"
            and header.startswith(b"\x89PNG\r\n\x1a\n")
        )
        or (
            content_type == "image/webp"
            and len(header) >= 12
            and header.startswith(b"RIFF")
            and header[8:12] == b"WEBP"
        )
    )
    if not valid:
        raise web.HTTPUnsupportedMediaType(
            text="Bestandsinhoud komt niet overeen met het type"
        )


async def async_setup_upload_endpoint(hass: HomeAssistant, coordinator: Any) -> None:
    """Registreer de endpoint exact eenmaal."""
    marker = FamilyPointsUploadView.name
    registered = hass.data.setdefault("familypoints_uploads", {}).get(marker)
    if isinstance(registered, FamilyPointsUploadView):
        registered.coordinator = coordinator
        return
    view = FamilyPointsUploadView(hass, coordinator)
    result = hass.http.register_view(view)
    if inspect.isawaitable(result):
        await result
    hass.data["familypoints_uploads"][marker] = view


async def async_cleanup_uploads(coordinator: Any, days: int = 14) -> int:
    """Remove expired upload evidence using the live coordinator's HA instance."""
    upload_dir = (
        Path(coordinator.hass.config.config_dir)
        / "www"
        / "familypoints"
        / "uploads"
    )
    return await coordinator.hass.async_add_executor_job(
        _cleanup_old_uploads, upload_dir, days
    )
