from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .const import API_V2_BASE, API_V3_BASE, CORE_PARAMS

BRT = ZoneInfo("America/Sao_Paulo")


class SolarViewAuthError(Exception):
    """Token expirado ou inválido."""


class SolarViewApiError(Exception):
    """Erro genérico de comunicação com a SolarView."""


class SolarViewClient:
    def __init__(self, session: aiohttp.ClientSession, token: str) -> None:
        self._session = session
        self.token = token.strip()

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": "https://my.solarview.com.br",
            "Referer": "https://my.solarview.com.br/",
            "Solarview-Tokenuniversal": self.token,
        }

    async def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        try:
            async with self._session.request(
                method,
                url,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=45),
                **kwargs,
            ) as resp:
                if resp.status in (401, 403):
                    raise SolarViewAuthError(f"HTTP {resp.status} — token inválido ou expirado")
                if resp.status >= 400:
                    text = await resp.text()
                    raise SolarViewApiError(f"HTTP {resp.status}: {text[:200]}")
                data = await resp.json(content_type=None)
                if isinstance(data, dict) and data.get("error") is True:
                    msg = str(data.get("message", "Erro de autenticação"))
                    if "token" in msg.lower() or "auth" in msg.lower():
                        raise SolarViewAuthError(msg)
                    raise SolarViewApiError(msg)
                return data
        except aiohttp.ClientError as err:
            raise SolarViewApiError(f"Falha de rede: {err}") from err

    async def get_units(self) -> list[dict[str, Any]]:
        """Lista todas as UCs acessíveis pelo token (usado na descoberta inicial)."""
        resp = await self._request("POST", f"{API_V2_BASE}/unitList", data="")
        return resp.get("data", []) if isinstance(resp, dict) else []

    async def get_unit_info(self, unit_id: int) -> dict[str, Any]:
        """Busca metadados consolidados, metas mensais e status da UC (API v3)."""
        return await self._request("GET", f"{API_V3_BASE}/consumerUnit/{unit_id}/info")

    async def discover_inverters(self, unit_id: int) -> list[int]:
        """Descobre os IDs dos inversores usando analise-carga nos últimos 2 dias."""
        now_brt = datetime.now(BRT)
        start_brt = (now_brt - timedelta(days=2)).replace(hour=0, minute=0, second=0)
        payload = {
            "unidadeId": int(unit_id),
            "dataInicio": start_brt.strftime("%Y-%m-%d %H:%M:%S"),
            "dataFim": now_brt.strftime("%Y-%m-%d %H:%M:%S"),
        }
        resp = await self._request(
            "POST", f"{API_V3_BASE}/ai/analisar/analise-carga", json=payload
        )
        ids = {
            int(ds["equipamentoId"])
            for ds in resp.get("datasetsMonitorados", [])
            if ds.get("equipamentoTipo") == "inversor" and ds.get("equipamentoId")
        }
        return sorted(ids)

    async def get_inverter_data(
        self,
        inverter_ids: list[int],
        start_brt: datetime,
        end_brt: datetime,
        params: list[int] | None = None,
    ) -> dict[str, Any]:
        """Busca séries temporais do(s) inversor(es). Datas devem estar em BRT."""
        payload = {
            "inversor": inverter_ids,
            "parametro": params or CORE_PARAMS,
            "dataInicio": start_brt.strftime("%Y-%m-%d %H:%M:%S"),
            "dataFim": end_brt.strftime("%Y-%m-%d %H:%M:%S"),
        }
        return await self._request(
            "POST",
            f"{API_V3_BASE}/ai/analisar/recuperar-dados-inversor-unidade",
            json=payload,
        )

    async def get_daily_energy(
        self, unit_id: int, start_date: datetime, end_date: datetime
    ) -> dict[str, Any]:
        """Busca geração diária, esperada, performance e clima."""
        s = start_date.strftime("%Y%m%d")
        e = end_date.strftime("%Y%m%d")
        url = (
            f"{API_V3_BASE}/consumerUnit/{unit_id}/energy/"
            f"timeseries,{s},{e},day?include=expectedEnergy,weather"
        )
        return await self._request("GET", url)
