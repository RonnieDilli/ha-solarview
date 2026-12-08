from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SolarViewConfigEntry
from .const import DOMAIN
from .coordinator import SolarViewCoordinator


@dataclass(frozen=True, kw_only=True)
class SolarViewSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], float | str | None]


SENSORS: tuple[SolarViewSensorDescription, ...] = (
    SolarViewSensorDescription(
        key="ac_power_w",
        translation_key="ac_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("ac_power_w"),
    ),
    SolarViewSensorDescription(
        key="dc_power_w",
        translation_key="dc_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("dc_power_w"),
    ),
    SolarViewSensorDescription(
        key="efficiency_pct",
        translation_key="inverter_efficiency",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:solar-power-variant",
        suggested_display_precision=1,
        value_fn=lambda d: d.get("efficiency_pct"),
    ),
    SolarViewSensorDescription(
        key="inverter_temp_c",
        translation_key="inverter_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        value_fn=lambda d: d.get("inverter_temp_c"),
    ),
    SolarViewSensorDescription(
        key="total_energy_kwh",
        translation_key="total_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda d: d.get("total_energy_kwh"),
    ),
    SolarViewSensorDescription(
        key="today_energy_kwh",
        translation_key="today_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda d: d.get("today_energy_kwh"),
    ),
    SolarViewSensorDescription(
        key="today_expected_kwh",
        translation_key="today_expected_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda d: d.get("today_expected_kwh"),
    ),
    SolarViewSensorDescription(
        key="today_performance_pct",
        translation_key="today_performance",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:gauge",
        suggested_display_precision=1,
        value_fn=lambda d: d.get("today_performance_pct"),
    ),
    SolarViewSensorDescription(
        key="today_specific_yield",
        translation_key="today_specific_yield",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="kWh/kWp",
        icon="mdi:solar-panel-large",
        suggested_display_precision=2,
        value_fn=lambda d: d.get("today_specific_yield"),
    ),
    SolarViewSensorDescription(
        key="monthly_expected_kwh",
        translation_key="monthly_expected_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
        value_fn=lambda d: d.get("monthly_expected_kwh"),
    ),
    SolarViewSensorDescription(
        key="plant_status",
        translation_key="plant_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:transmission-tower",
        value_fn=lambda d: d.get("plant_status"),
    ),
    SolarViewSensorDescription(
        key="savings_brl",
        translation_key="total_savings",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="BRL",
        suggested_display_precision=2,
        value_fn=lambda d: d.get("savings_brl"),
    ),
    SolarViewSensorDescription(
        key="co2_tons",
        translation_key="co2_avoided",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement="t",
        icon="mdi:molecule-co2",
        suggested_display_precision=2,
        value_fn=lambda d: d.get("co2_tons"),
    ),
    SolarViewSensorDescription(
        key="trees",
        translation_key="equivalent_trees",
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement="árvores",
        icon="mdi:tree",
        suggested_display_precision=1,
        value_fn=lambda d: d.get("trees"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SolarViewConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(SolarViewSensor(coordinator, desc) for desc in SENSORS)


class SolarViewSensor(CoordinatorEntity[SolarViewCoordinator], SensorEntity):
    """Representa um sensor da usina SolarView."""

    _attr_has_entity_name = True
    entity_description: SolarViewSensorDescription

    def __init__(
        self,
        coordinator: SolarViewCoordinator,
        description: SolarViewSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.unit_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(coordinator.unit_id))},
            name=f"SolarView {coordinator.unit_name}",
            manufacturer="SolarView",
            model=f"UC {coordinator.unit_id}",
        )

    @property
    def native_value(self) -> float | str | None:
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if not data:
            return None
        key = self.entity_description.key
        if key == "total_energy_kwh":
            return {
                "last_sync": data.get("last_sync"),
                "system_size_kwp": data.get("system_size_kwp"),
                "utility": data.get("utility"),
            }
        if key == "monthly_expected_kwh":
            return data.get("project_data")
        if key == "plant_status":
            return {
                "last_update": data.get("plant_last_update"),
                "status_since": data.get("plant_status_since"),
            }
        return None
