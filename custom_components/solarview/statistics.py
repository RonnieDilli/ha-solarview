from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PARAM_ENERGY_TOTAL

try:
    from homeassistant.components.recorder.models import StatisticMeanType

    _META_MEAN_KWARGS: dict[str, Any] = {"mean_type": StatisticMeanType.NONE}
except ImportError:
    _META_MEAN_KWARGS = {"has_mean": False}


def statistic_id_for_inverter(inverter_id: int) -> str:
    return f"{DOMAIN}:inversor_{inverter_id}_energy"


def _aggregate_hourly(points: list[dict[str, Any]]) -> dict[datetime, float]:
    """Agrega pontos de 5 min do parâmetro 13 pelo maior valor válido em cada hora fechada UTC."""
    hourly: dict[datetime, float] = {}
    for p in points:
        val = p.get("valor")
        ts_raw = p.get("atualizadoEm")
        if val is None or val <= 0 or not ts_raw:
            continue
        ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        hour_start = ts.replace(minute=0, second=0, microsecond=0)
        fval = float(val)
        if hour_start not in hourly or fval > hourly[hour_start]:
            hourly[hour_start] = fval
    return dict(sorted(hourly.items()))


async def _get_anchor_before(
    hass: HomeAssistant, stat_id: str, before_dt: datetime
) -> tuple[float | None, float, float]:
    """Busca o último registro gravado antes de before_dt para reconciliar sem quebrar a soma."""
    lookback_start = before_dt - timedelta(days=30)
    period_stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        lookback_start,
        before_dt,
        {stat_id},
        "hour",
        None,
        {"state", "sum"},
    )
    rows = period_stats.get(stat_id) or []
    prior_rows = [r for r in rows if float(r["start"]) < before_dt.timestamp()]
    if prior_rows:
        row = prior_rows[-1]
        state = float(row["state"]) if row.get("state") is not None else None
        total_sum = float(row["sum"]) if row.get("sum") is not None else 0.0
        return state, total_sum, float(row["start"])

    last_stats = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, stat_id, True, {"state", "sum"}
    )
    if stat_id in last_stats and last_stats[stat_id]:
        row = last_stats[stat_id][0]
        state = float(row["state"]) if row.get("state") is not None else None
        total_sum = float(row["sum"]) if row.get("sum") is not None else 0.0
        return state, total_sum, float(row["start"])

    return None, 0.0, 0.0


async def async_import_param13_points(
    hass: HomeAssistant,
    inverter_id: int,
    unit_name: str,
    points: list[dict[str, Any]],
    *,
    is_full_backfill: bool = False,
) -> int:
    """Injeta pontos do parâmetro 13 como estatística externa horária para o Energy Dashboard."""
    hourly = _aggregate_hourly(points)
    if not hourly:
        return 0

    stat_id = statistic_id_for_inverter(inverter_id)
    hours = sorted(hourly)

    last_state: float | None = None
    last_sum: float = 0.0
    anchor_ts: float = 0.0

    if not is_full_backfill:
        last_state, last_sum, anchor_ts = await _get_anchor_before(
            hass, stat_id, hours[0]
        )

    if last_state is None:
        last_state = hourly[hours[0]]
        last_sum = 0.0

    stats: list[StatisticData] = []
    prev_h: datetime | None = None

    for h in hours:
        if not is_full_backfill and anchor_ts and h.timestamp() < anchor_ts:
            continue

        val = max(hourly[h], last_state)
        delta = val - last_state

        if prev_h is not None and delta > 0:
            gap_hours = int((h - prev_h).total_seconds() // 3600)
            if 1 < gap_hours <= 12:
                step = delta / gap_hours
                for k in range(1, gap_hours):
                    interp_h = prev_h + timedelta(hours=k)
                    interp_state = last_state + step * k
                    interp_sum = last_sum + step * k
                    stats.append(
                        StatisticData(
                            start=interp_h,
                            state=round(interp_state, 3),
                            sum=round(interp_sum, 3),
                        )
                    )

        last_sum += delta
        last_state = val
        prev_h = h

        stats.append(
            StatisticData(
                start=h,
                state=round(last_state, 3),
                sum=round(last_sum, 3),
            )
        )

    if not stats:
        return 0

    metadata = StatisticMetaData(
        has_sum=True,
        name=f"SolarView {unit_name} (Inversor {inverter_id})",
        source=DOMAIN,
        statistic_id=stat_id,
        unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        **_META_MEAN_KWARGS,
    )
    async_add_external_statistics(hass, metadata, stats)
    return len(stats)


def load_param13_from_local_jsons(folder: Path, inverter_id: int) -> list[dict[str, Any]]:
    """Lê todos os JSONs de inversor de uma pasta local em ordem cronológica."""
    all_points: list[dict[str, Any]] = []
    inv_key = str(inverter_id)
    for path in sorted(folder.glob("*.json")):
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            continue
        inv_block = data.get(inv_key)
        if isinstance(inv_block, dict):
            points = inv_block.get(PARAM_ENERGY_TOTAL, [])
            if isinstance(points, list):
                all_points.extend(points)
    return all_points
