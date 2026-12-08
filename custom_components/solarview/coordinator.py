from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BRT, SolarViewApiError, SolarViewAuthError, SolarViewClient
from .const import (
    CONF_DAYTIME_ONLY,
    CONF_INVERTER_IDS,
    CONF_SCAN_INTERVAL,
    CONF_UNIT_ID,
    CONF_UNIT_NAME,
    DEFAULT_DAYTIME_ONLY,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MONTH_KEYS,
    PARAM_AC_POWER,
    PARAM_DC_POWER,
    PARAM_ENERGY_TOTAL,
    PARAM_INVERTER_TEMP,
    RECONCILE_DAYS,
    SOLAR_ELEVATION_THRESHOLD,
)
from .statistics import async_import_param13_points

_LOGGER = logging.getLogger(__name__)


class SolarViewCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: SolarViewClient) -> None:
        self.entry = entry
        self.client = client
        self.unit_id: int = int(entry.data[CONF_UNIT_ID])
        self.unit_name: str = entry.data[CONF_UNIT_NAME]
        self.inverter_ids: list[int] = [int(i) for i in entry.data[CONF_INVERTER_IDS]]
        self._force_reconcile = False

        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.unit_id}",
            update_interval=timedelta(minutes=interval),
        )

    def _is_daytime(self) -> bool:
        if not self.entry.options.get(CONF_DAYTIME_ONLY, DEFAULT_DAYTIME_ONLY):
            return True
        sun = self.hass.states.get("sun.sun")
        if sun is None:
            return True
        elevation = sun.attributes.get("elevation", 0)
        return float(elevation) > SOLAR_ELEVATION_THRESHOLD

    async def async_reconcile_recent_days(self) -> None:
        """Força uma sincronização de D-3 até agora (chamada pela rotina das 01:10)."""
        self._force_reconcile = True
        await self.async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        reconcile = self._force_reconcile
        self._force_reconcile = False

        if not reconcile and not self._is_daytime() and self.data:
            return {**self.data, "ac_power_w": 0.0, "dc_power_w": 0.0, "efficiency_pct": 0.0}

        now_brt = datetime.now(BRT)
        start_brt = (
            (now_brt - timedelta(days=RECONCILE_DAYS)).replace(hour=0, minute=0, second=0)
            if reconcile
            else now_brt - timedelta(hours=3)
        )

        try:
            inv_data = await self.client.get_inverter_data(self.inverter_ids, start_brt, now_brt)
            daily_resp = await self.client.get_daily_energy(
                self.unit_id, now_brt - timedelta(days=1), now_brt
            )
            unit_info = await self.client.get_unit_info(self.unit_id)
        except SolarViewAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SolarViewApiError as err:
            raise UpdateFailed(str(err)) from err

        ac_power = dc_power = temp_c = total_kwh = 0.0
        for inv_id in self.inverter_ids:
            inv_block = inv_data.get(str(inv_id), {})
            p13 = inv_block.get(PARAM_ENERGY_TOTAL, [])
            if p13:
                await async_import_param13_points(
                    self.hass, inv_id, self.unit_name, p13, is_full_backfill=False
                )
                valid_13 = [p["valor"] for p in p13 if p.get("valor") not in (None, 0)]
                if valid_13:
                    total_kwh += float(valid_13[-1])

            ac_power += self._latest_value(inv_block.get(PARAM_AC_POWER, []))
            dc_power += self._latest_value(inv_block.get(PARAM_DC_POWER, []))
            temp_c = max(temp_c, self._latest_value(inv_block.get(PARAM_INVERTER_TEMP, [])))

        if ac_power == 0 and unit_info.get("generationPowerInstantaneous"):
            ac_power = float(unit_info["generationPowerInstantaneous"]) * 1000.0

        today_str = now_brt.strftime("%Y-%m-%d")
        today_entry = next(
            (r for r in daily_resp.get("result", []) if r.get("date") == today_str), {}
        )

        cfg = unit_info.get("consumerUnitConfiguration") or {}
        system_size_kwp = float(cfg.get("systemSize") or 0)
        today_kwh = round(float(today_entry.get("generationEnergy") or 0), 2)
        specific_yield = round(today_kwh / system_size_kwp, 2) if system_size_kwp > 0 else 0.0

        project_data = unit_info.get("projectData") or {}
        month_key = MONTH_KEYS[now_brt.month - 1]
        monthly_expected_kwh = round(float(project_data.get(month_key) or 0), 1)

        plant_status_block = (unit_info.get("currentStatus") or {}).get("powerPlant") or {}
        eff = round((ac_power / dc_power) * 100, 1) if dc_power > 50 else 0.0

        return {
            "ac_power_w": round(ac_power, 1),
            "dc_power_w": round(dc_power, 1),
            "efficiency_pct": eff,
            "inverter_temp_c": round(temp_c, 1),
            "total_energy_kwh": round(total_kwh, 2)
            or float(unit_info.get("generationEnergyAcc") or 0),
            "today_energy_kwh": today_kwh,
            "today_expected_kwh": round(
                float((today_entry.get("expectedEnergy") or {}).get("value") or 0), 2
            ),
            "today_performance_pct": round(
                float(today_entry.get("performanceIndex") or 0) * 100, 1
            ),
            "today_specific_yield": specific_yield,
            "monthly_expected_kwh": monthly_expected_kwh,
            "project_data": project_data,
            "system_size_kwp": system_size_kwp,
            "utility": unit_info.get("consumerUnitUtility"),
            "plant_status": plant_status_block.get("status")
            or unit_info.get("powerPlantStatus"),
            "plant_last_update": plant_status_block.get("lastUpdate"),
            "plant_status_since": plant_status_block.get("statusSince"),
            "savings_brl": round(
                float(unit_info.get("totalGenerationEnergyFinantial") or 0), 2
            ),
            "co2_tons": round(float(unit_info.get("totalCarbon") or 0) / 1000.0, 3),
            "trees": round(float(unit_info.get("totalTrees") or 0), 1),
            "last_sync": now_brt.isoformat(),
        }

    @staticmethod
    def _latest_value(points: list[dict[str, Any]]) -> float:
        for p in reversed(points):
            if p.get("valor") is not None:
                return float(p["valor"])
        return 0.0
