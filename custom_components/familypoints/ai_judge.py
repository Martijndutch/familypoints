"""Optionele AI-beoordeling van taakfoto's."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Mapping

from aiohttp import ClientError
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import AI_MODE_CONVERSATION, AI_MODE_OLLAMA
from .models import AIJudgement

OUTPUT_CONTRACT = (
    'Geef uitsluitend geldig JSON terug: {"status":"goedgekeurd|twijfelgeval|'
    'afgekeurd","zekerheid":0.0-1.0,"toelichting":"korte uitleg"}.'
)


async def async_judge_photo(
    hass: HomeAssistant,
    coordinator: Any,
    instance_id: str,
    photo_url: str,
) -> AIJudgement | None:
    """Beoordeel een bestaande taakfoto volgens de actieve provider."""
    instance = coordinator.data.task_instances[instance_id]
    template = coordinator.data.task_templates.get(instance.template_id)
    criteria = (
        template.ai_criteria
        if template and template.ai_criteria
        else instance.beschrijving
    )
    settings = _settings(coordinator)
    mode = str(settings.get("ai_mode", settings.get("ai_judge_mode", "uit")))
    prompt = (
        f"Taak: {instance.titel}. Criteria: {criteria}. "
        "Beoordeel of het zichtbare bewijs aantoont dat de taak volledig is "
        "uitgevoerd. "
        f"{OUTPUT_CONTRACT}"
    )
    if mode == AI_MODE_OLLAMA:
        raw = await _ollama(hass, settings, prompt, photo_url)
    elif mode == AI_MODE_CONVERSATION:
        raw = await _home_assistant_agent(hass, settings, prompt, photo_url)
    else:
        return None
    return _parse_judgement(raw)


def _settings(coordinator: Any) -> Mapping[str, Any]:
    settings = getattr(coordinator, "settings", None)
    if isinstance(settings, Mapping):
        return settings
    for source in (
        getattr(coordinator, "options", None),
        getattr(coordinator, "config_entry", None),
    ):
        if source is None:
            continue
        if isinstance(source, Mapping) and source:
            return source
        options = getattr(source, "options", None)
        if isinstance(options, Mapping) and options:
            return options
        data = getattr(source, "data", None)
        if isinstance(data, Mapping):
            return data
    return {}


async def _ollama(
    hass: HomeAssistant,
    settings: Mapping[str, Any],
    prompt: str,
    photo_url: str,
) -> str:
    base_url = str(
        settings.get("ai_url", settings.get("ollama_url", "http://127.0.0.1:11434"))
    ).rstrip("/")
    model = str(
        settings.get("ai_model", settings.get("ollama_model", "llama3.2-vision"))
    )
    timeout = float(settings.get("ollama_timeout", 60))
    image = await _read_photo(hass, photo_url)
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "messages": [{"role": "user", "content": prompt, "images": [image]}],
    }
    try:
        async with async_get_clientsession(hass).post(
            f"{base_url}/api/chat", json=payload, timeout=timeout
        ) as response:
            response.raise_for_status()
            result = await response.json(content_type=None)
    except (ClientError, TimeoutError) as err:
        raise ValueError("Ollama is niet bereikbaar of gaf geen antwoord") from err
    message = result.get("message", {}) if isinstance(result, dict) else {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("Ongeldig Ollama-antwoord")
    return content


async def _read_photo(hass: HomeAssistant, photo_url: str) -> str:
    prefix = "/local/familypoints/uploads/"
    if not photo_url.startswith(prefix):
        raise ValueError("Alleen FamilyPoints-uploadfoto's zijn toegestaan")
    filename = Path(photo_url.removeprefix(prefix)).name
    if filename != photo_url.removeprefix(prefix) or filename.startswith("."):
        raise ValueError("Onveilig fotopad")
    path = (
        Path(hass.config.config_dir)
        / "www"
        / "familypoints"
        / "uploads"
        / filename
    )
    try:
        data = await hass.async_add_executor_job(path.read_bytes)
    except OSError as err:
        raise ValueError("Fotobestand kon niet worden gelezen") from err
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("Fotobestand is te groot")
    return base64.b64encode(data).decode("ascii")


async def _home_assistant_agent(
    hass: HomeAssistant,
    settings: Mapping[str, Any],
    prompt: str,
    photo_url: str,
) -> str:
    agent_id = str(
        settings.get(
            "ai_agent",
            settings.get(
                "conversation_agent_id",
                settings.get(
                    "conversation_agent",
                    settings.get(
                        "ai_task_entity_id",
                        settings.get("ai_agent_id", ""),
                    ),
                ),
            ),
        )
    ).strip()
    if not agent_id:
        raise ValueError("Geen Home Assistant-conversation-agent geconfigureerd")
    if agent_id.startswith("ai_task.") and hass.services.has_service(
        "ai_task", "generate_data"
    ):
        response = await hass.services.async_call(
            "ai_task",
            "generate_data",
            {
                "task_name": "familypoints_judge",
                "instructions": f"{prompt}\nBronfoto: {photo_url}",
            },
            target={"entity_id": agent_id},
            blocking=True,
            return_response=True,
        )
        if isinstance(response, Mapping):
            value = response.get("data", response)
            if isinstance(value, Mapping):
                return json.dumps(dict(value), ensure_ascii=False)
            if isinstance(value, str):
                return value
        raise ValueError("Ongeldig antwoord van AI Task")

    from homeassistant.components.conversation import async_converse

    try:
        result = await async_converse(
            hass,
            f"{prompt}\nBronfoto: {photo_url}",
            conversation_id=None,
            context=Context(),
            language="nl",
            agent_id=agent_id,
        )
        speech = result.response.speech["plain"]["speech"]
    except (KeyError, AttributeError, TypeError) as err:
        raise ValueError("Ongeldig antwoord van conversation-agent") from err
    if not isinstance(speech, str):
        raise ValueError("Conversation-agent gaf geen tekst terug")
    return speech


def _parse_judgement(raw: str) -> AIJudgement:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as err:
        raise ValueError("AI-antwoord is geen strikt JSON-object") from err
    if not isinstance(value, dict) or set(value) != {
        "status",
        "zekerheid",
        "toelichting",
    }:
        raise ValueError("AI-JSON heeft niet exact de vereiste velden")
    status = value["status"]
    confidence = value["zekerheid"]
    explanation = value["toelichting"]
    if status not in {"goedgekeurd", "twijfelgeval", "afgekeurd"}:
        raise ValueError("Ongeldige AI-status")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, int | float)
        or not 0 <= confidence <= 1
    ):
        raise ValueError("Ongeldige AI-zekerheid")
    if not isinstance(explanation, str) or not explanation.strip():
        raise ValueError("Ontbrekende AI-toelichting")
    return AIJudgement(status, float(confidence), explanation.strip())
