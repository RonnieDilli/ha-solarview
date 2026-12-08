from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import SolarViewApiError, SolarViewAuthError, SolarViewClient
from .const import (
    CONF_CREATED_DATE,
    CONF_DAYTIME_ONLY,
    CONF_HISTORY_START_DATE,
    CONF_INSTALL_DATE,
    CONF_INVERTER_IDS,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_UNIT_ID,
    CONF_UNIT_NAME,
    CONF_WEBHOOK_ID,
    DEFAULT_DAYTIME_ONLY,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)


def _safe_webhook_url(hass, webhook_id: str) -> str:
    try:
        return webhook.async_generate_url(hass, webhook_id)
    except Exception:
        return f"https://SEU_HOME_ASSISTANT/api/webhook/{webhook_id}"


def _parse_inverter_ids(raw: str) -> list[int]:
    ids: list[int] = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            ids.append(int(part))
    return sorted(set(ids))


class SolarViewConfigFlow(ConfigFlow, domain=DOMAIN):
    """Fluxo de configuração inicial e reautenticação da integração SolarView."""

    VERSION = 1

    def __init__(self) -> None:
        self._token: str = ""
        self._units: dict[str, dict[str, Any]] = {}
        self._selected_unit: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SolarViewOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            token = user_input[CONF_TOKEN].strip().strip('"').strip("'")
            client = SolarViewClient(async_get_clientsession(self.hass), token)
            try:
                units = await client.get_units()
            except SolarViewAuthError:
                errors["base"] = "invalid_auth"
            except SolarViewApiError:
                errors["base"] = "cannot_connect"
            else:
                if not units:
                    errors["base"] = "no_units"
                else:
                    self._token = token
                    self._units = {str(u["consumerUnitId"]): u for u in units}
                    return await self.async_step_select_unit()

        schema = vol.Schema(
            {
                vol.Required(CONF_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                )
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_select_unit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            unit_key = str(user_input[CONF_UNIT_ID])
            unit = self._units[unit_key]
            await self.async_set_unique_id(unit_key)
            self._abort_if_unique_id_configured()

            self._selected_unit = unit
            client = SolarViewClient(async_get_clientsession(self.hass), self._token)

            inverter_ids: list[int] = []
            try:
                inverter_ids = await client.discover_inverters(int(unit["consumerUnitId"]))
            except SolarViewApiError:
                inverter_ids = []

            if inverter_ids:
                return self._create_solarview_entry(unit, inverter_ids)

            return await self.async_step_inverter()

        options = [
            SelectOptionDict(
                value=uid,
                label=(
                    f"{u.get('consumerUnitName', 'Usina')} "
                    f"(ID {uid} — {u.get('consumerUnitSystemSize', '?')} kWp)"
                ),
            )
            for uid, u in self._units.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_UNIT_ID, default=options[0]["value"]): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(
            step_id="select_unit", data_schema=schema, errors=errors
        )

    async def async_step_inverter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                inverter_ids = _parse_inverter_ids(user_input[CONF_INVERTER_IDS])
                if not inverter_ids:
                    raise ValueError
            except ValueError:
                errors[CONF_INVERTER_IDS] = "invalid_inverter_ids"
            else:
                return self._create_solarview_entry(self._selected_unit, inverter_ids)

        schema = vol.Schema({vol.Required(CONF_INVERTER_IDS): TextSelector()})
        return self.async_show_form(
            step_id="inverter", data_schema=schema, errors=errors
        )

    def _create_solarview_entry(
        self, unit: dict[str, Any], inverter_ids: list[int]
    ) -> ConfigFlowResult:
        unit_id = int(unit["consumerUnitId"])
        unit_name = unit.get("consumerUnitName") or f"UC {unit_id}"

        install_raw = str(unit.get("consumerUnitInstallDate") or "")
        created_raw = str(unit.get("DataCriacao") or "")
        install_date = install_raw[:10] if len(install_raw) >= 10 else ""
        created_date = created_raw[:10] if len(created_raw) >= 10 else ""

        webhook_id = webhook.async_generate_id()

        return self.async_create_entry(
            title=f"SolarView - {unit_name}",
            data={
                CONF_TOKEN: self._token,
                CONF_UNIT_ID: unit_id,
                CONF_UNIT_NAME: unit_name,
                CONF_INVERTER_IDS: inverter_ids,
                CONF_INSTALL_DATE: install_date,
                CONF_CREATED_DATE: created_date,
                CONF_WEBHOOK_ID: webhook_id,
            },
            options={
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                CONF_DAYTIME_ONLY: DEFAULT_DAYTIME_ONLY,
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            new_token = user_input[CONF_TOKEN].strip().strip('"').strip("'")
            client = SolarViewClient(async_get_clientsession(self.hass), new_token)
            try:
                await client.get_units()
            except SolarViewAuthError:
                errors["base"] = "invalid_auth"
            except SolarViewApiError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={CONF_TOKEN: new_token},
                )

        webhook_url = _safe_webhook_url(self.hass, reauth_entry.data[CONF_WEBHOOK_ID])
        schema = vol.Schema(
            {
                vol.Required(CONF_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                )
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"webhook_url": webhook_url},
        )


class SolarViewOptionsFlow(OptionsFlow):
    """Opções de agendamento, inversores, data inicial e atualização manual do token."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self.config_entry

        if user_input is not None:
            new_data = dict(entry.data)

            new_token = (user_input.get(CONF_TOKEN) or "").strip().strip('"').strip("'")
            if new_token:
                client = SolarViewClient(async_get_clientsession(self.hass), new_token)
                try:
                    await client.get_units()
                except SolarViewAuthError:
                    errors[CONF_TOKEN] = "invalid_auth"
                except SolarViewApiError:
                    errors["base"] = "cannot_connect"
                else:
                    new_data[CONF_TOKEN] = new_token

            inv_raw = (user_input.get(CONF_INVERTER_IDS) or "").strip()
            try:
                inverter_ids = _parse_inverter_ids(inv_raw)
                if not inverter_ids:
                    raise ValueError
                new_data[CONF_INVERTER_IDS] = inverter_ids
            except ValueError:
                errors[CONF_INVERTER_IDS] = "invalid_inverter_ids"

            if not errors:
                if new_data != dict(entry.data):
                    self.hass.config_entries.async_update_entry(entry, data=new_data)

                options_data: dict[str, Any] = {
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_DAYTIME_ONLY: bool(user_input[CONF_DAYTIME_ONLY]),
                }
                custom_start = (user_input.get(CONF_HISTORY_START_DATE) or "").strip()
                if custom_start:
                    options_data[CONF_HISTORY_START_DATE] = custom_start[:10]

                return self.async_create_entry(title="", data=options_data)

        current_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        current_daytime = entry.options.get(CONF_DAYTIME_ONLY, DEFAULT_DAYTIME_ONLY)
        current_invs = ", ".join(str(i) for i in entry.data.get(CONF_INVERTER_IDS, []))
        current_start_date = (
            entry.options.get(CONF_HISTORY_START_DATE)
            or entry.data.get(CONF_INSTALL_DATE)
            or entry.data.get(CONF_CREATED_DATE)
            or None
        )
        webhook_url = _safe_webhook_url(self.hass, entry.data[CONF_WEBHOOK_ID])

        start_date_key = (
            vol.Optional(
                CONF_HISTORY_START_DATE,
                description={"suggested_value": current_start_date},
            )
            if current_start_date
            else vol.Optional(CONF_HISTORY_START_DATE)
        )

        schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_INTERVAL, default=current_interval): NumberSelector(
                    NumberSelectorConfig(
                        min=15,
                        max=180,
                        step=5,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                ),
                vol.Required(CONF_DAYTIME_ONLY, default=current_daytime): BooleanSelector(),
                vol.Required(CONF_INVERTER_IDS, default=current_invs): TextSelector(),
                start_date_key: DateSelector(),
                vol.Optional(CONF_TOKEN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            description_placeholders={"webhook_url": webhook_url},
        )
