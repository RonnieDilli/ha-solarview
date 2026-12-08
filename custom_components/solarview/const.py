from __future__ import annotations

DOMAIN = "solarview"

API_V2_BASE = "https://api-v2.solarview.com.br"
API_V3_BASE = "https://api.solarview.com.br/v3"

CONF_TOKEN = "token"
CONF_UNIT_ID = "consumer_unit_id"
CONF_UNIT_NAME = "consumer_unit_name"
CONF_INVERTER_IDS = "inverter_ids"
CONF_INSTALL_DATE = "install_date"
CONF_CREATED_DATE = "created_date"
CONF_HISTORY_START_DATE = "history_start_date"
CONF_WEBHOOK_ID = "webhook_id"
CONF_SCAN_INTERVAL = "scan_interval_minutes"
CONF_DAYTIME_ONLY = "daytime_only"

DEFAULT_SCAN_INTERVAL = 30
DEFAULT_DAYTIME_ONLY = True
DEFAULT_CHUNK_DAYS = 90
DEFAULT_BACKFILL_DIR = "solarview_import"
SOLAR_ELEVATION_THRESHOLD = -2.0
RECONCILE_DAYS = 3

PARAM_AC_POWER = "10"
PARAM_ENERGY_TOTAL = "13"
PARAM_DC_POWER = "17"
PARAM_INVERTER_TEMP = "24"

CORE_PARAMS = [10, 13, 17, 24]

MONTH_KEYS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
