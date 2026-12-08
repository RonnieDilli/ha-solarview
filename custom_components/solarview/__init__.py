from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
from typing import Any, TypeAlias

from aiohttp import web
import voluptuous as vol

from homeassistant.components import persistent_notification, webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change

from .api import BRT, SolarViewApiError, SolarViewAuthError, SolarViewClient
from .const import (
    CONF_CREATED_DATE,
    CONF_HISTORY_START_DATE,
    CONF_INSTALL_DATE,
    CONF_INVERTER_IDS,
    CONF_TOKEN,
    CONF_UNIT_ID,
    CONF_UNIT_NAME,
    CONF_WEBHOOK_ID,
    DEFAULT_BACKFILL_DIR,
    DEFAULT_CHUNK_DAYS,
    DOMAIN,
    PARAM_ENERGY_TOTAL,
)
from .coordinator import SolarViewCoordinator
from .statistics import async_import_param13_points, load_param13_from_local_jsons

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]

SERVICE_IMPORT_HISTORY = "import_history"
SERVICE_RECONCILE_NOW = "reconcile_now"

IMPORT_SCHEMA = vol.Schema(
    {
        vol.Optional("source", default="auto"): vol.In(["auto", "local", "api"]),
        vol.Optional("folder", default=DEFAULT_BACKFILL_DIR): cv.string,
        vol.Optional("start_date"): cv.string,
        vol.Optional("chunk_days", default=DEFAULT_CHUNK_DAYS): vol.All(
            vol.Coerce(int), vol.Range(min=7, max=365)
        ),
        vol.Optional("unit_id"): cv.positive_int,
    }
)

RECONCILE_SCHEMA = vol.Schema({vol.Optional("unit_id"): cv.positive_int})

SolarViewConfigEntry: TypeAlias = ConfigEntry[SolarViewCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SolarViewConfigEntry) -> bool:
    """Inicializa a integração SolarView a partir de uma ConfigEntry."""
    session = async_get_clientsession(hass)
    client = SolarViewClient(session, entry.data[CONF_TOKEN])
    coordinator = SolarViewCoordinator(hass, entry, client)

    webhook_id: str = entry.data[CONF_WEBHOOK_ID]
    _register_token_webhook(hass, entry.entry_id, webhook_id)

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _daily_reconcile(_now: datetime) -> None:
        _LOGGER.debug("Executando reconciliação diária SolarView para UC %s", coordinator.unit_id)
        await coordinator.async_reconcile_recent_days()

    entry.async_on_unload(
        async_track_time_change(hass, _daily_reconcile, hour=1, minute=10, second=0)
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SolarViewConfigEntry) -> bool:
    """Descarrega a integração."""
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    remaining = [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id != entry.entry_id
    ]
    if not remaining:
        hass.services.async_remove(DOMAIN, SERVICE_IMPORT_HISTORY)
        hass.services.async_remove(DOMAIN, SERVICE_RECONCILE_NOW)

    return unload_ok


async def _async_options_updated(hass: HomeAssistant, entry: SolarViewConfigEntry) -> None:
    """Recarrega a integração ao salvar novas opções."""
    await hass.config_entries.async_reload(entry.entry_id)


def _register_token_webhook(hass: HomeAssistant, entry_id: str, webhook_id: str) -> None:
    """Registra endpoint de webhook para renovação do ckTkU em 1 clique via Bookmarklet."""
    try:
        webhook.async_unregister(hass, webhook_id)
    except Exception:
        pass

    async def _handle_webhook(
        hass: HomeAssistant, _wh_id: str, request: web.Request
    ) -> web.Response:
        raw_body = await request.text()
        try:
            payload = json.loads(raw_body)
            new_token = str(payload.get("token", "")).strip()
        except (ValueError, AttributeError):
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        if not new_token:
            return web.json_response({"ok": False, "error": "missing_token"}, status=400)

        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            return web.json_response({"ok": False, "error": "entry_not_found"}, status=404)

        test_client = SolarViewClient(async_get_clientsession(hass), new_token)
        try:
            await test_client.get_units()
        except SolarViewAuthError:
            return web.json_response({"ok": False, "error": "invalid_token"}, status=401)
        except SolarViewApiError as err:
            return web.json_response({"ok": False, "error": str(err)}, status=502)

        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOKEN: new_token}
        )
        hass.async_create_task(hass.config_entries.async_reload(entry_id))

        persistent_notification.async_create(
            hass,
            f"Token da usina **{entry.data.get(CONF_UNIT_NAME)}** atualizado via Webhook com sucesso.",
            title="SolarView — Token renovado",
            notification_id=f"{DOMAIN}_token_{entry_id}",
        )
        return web.json_response({"ok": True})

    webhook.async_register(
        hass,
        DOMAIN,
        "SolarView Token Refresh",
        webhook_id,
        _handle_webhook,
        allowed_methods=["POST"],
        local_only=False,
    )


def _async_register_services(hass: HomeAssistant) -> None:
    """Registra as Actions solarview.import_history e solarview.reconcile_now."""
    if hass.services.has_service(DOMAIN, SERVICE_IMPORT_HISTORY):
        return

    def _target_entries(unit_id: int | None) -> list[SolarViewConfigEntry]:
        entries: list[SolarViewConfigEntry] = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if getattr(e, "runtime_data", None) is not None
        ]
        if unit_id is not None:
            entries = [e for e in entries if int(e.data[CONF_UNIT_ID]) == unit_id]
        return entries

    async def _resolve_start_date(
        entry: SolarViewConfigEntry, start_date_str: str | None
    ) -> datetime:
        """Prioridade: Action -> Opções -> consumerUnitInstallDate -> DataCriacao -> /unitList."""
        raw = (
            start_date_str
            or entry.options.get(CONF_HISTORY_START_DATE)
            or entry.data.get(CONF_INSTALL_DATE)
            or entry.data.get(CONF_CREATED_DATE)
        )

        if not raw:
            units = await entry.runtime_data.client.get_units()
            unit = next(
                (u for u in units if int(u["consumerUnitId"]) == int(entry.data[CONF_UNIT_ID])),
                {},
            )
            raw = str(unit.get("consumerUnitInstallDate") or unit.get("DataCriacao") or "")

        date_str = raw[:10] if raw and len(raw) >= 10 else "2021-01-01"
        return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=BRT)

    async def _handle_reconcile(call: ServiceCall) -> None:
        for entry in _target_entries(call.data.get("unit_id")):
            await entry.runtime_data.async_reconcile_recent_days()

    async def _handle_import_history(call: ServiceCall) -> None:
        source: str = call.data["source"]
        folder_rel: str = call.data["folder"]
        start_date_str: str | None = call.data.get("start_date")
        chunk_days: int = call.data["chunk_days"]
        entries = _target_entries(call.data.get("unit_id"))

        if not entries:
            _LOGGER.warning("Nenhuma entrada SolarView ativa encontrada para importação.")
            return

        summary_lines: list[str] = []

        for entry in entries:
            coordinator = entry.runtime_data
            unit_name = coordinator.unit_name
            folder_path = Path(hass.config.path(folder_rel))

            for inv_id in coordinator.inverter_ids:
                points: list[dict[str, Any]] = []
                used_mode = source

                if source in ("auto", "local") and folder_path.exists():
                    if any(folder_path.glob("*.json")):
                        points = await hass.async_add_executor_job(
                            load_param13_from_local_jsons, folder_path, inv_id
                        )
                        if points:
                            used_mode = "local"

                if source == "local" and not points:
                    summary_lines.append(
                        f"- **{unit_name} (Inversor {inv_id})**: nenhum JSON válido encontrado em `{folder_path}`."
                    )
                    continue

                if not points:
                    used_mode = "api"
                    cursor = await _resolve_start_date(entry, start_date_str)
                    end_limit = datetime.now(BRT)
                    _LOGGER.info(
                        "Iniciando carga histórica via API para inversor %s desde %s em lotes de %d dias",
                        inv_id,
                        cursor.strftime("%Y-%m-%d"),
                        chunk_days,
                    )

                    while cursor < end_limit:
                        chunk_end = min(cursor + timedelta(days=chunk_days), end_limit)
                        resp = await coordinator.client.get_inverter_data(
                            [inv_id], cursor, chunk_end, params=[int(PARAM_ENERGY_TOTAL)]
                        )
                        chunk_pts = resp.get(str(inv_id), {}).get(PARAM_ENERGY_TOTAL, [])
                        points.extend(chunk_pts)
                        cursor = chunk_end + timedelta(seconds=1)
                        await asyncio.sleep(0.5)

                imported = await async_import_param13_points(
                    hass, inv_id, unit_name, points, is_full_backfill=True
                )
                summary_lines.append(
                    f"- **{unit_name} (Inversor {inv_id})** [{used_mode}]: "
                    f"{imported} horas importadas ({len(points)} pontos lidos)."
                )

        persistent_notification.async_create(
            hass,
            "\n".join(summary_lines),
            title="SolarView — Importação histórica concluída",
            notification_id=f"{DOMAIN}_backfill_result",
        )

    hass.services.async_register(
        DOMAIN, SERVICE_IMPORT_HISTORY, _handle_import_history, schema=IMPORT_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_RECONCILE_NOW, _handle_reconcile, schema=RECONCILE_SCHEMA
    )
