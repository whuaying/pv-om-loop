"""P0.1 unified spatial asset registry.

The registry is deliberately small and configuration driven. It records provenance
and refuses to imply enterprise electrical mappings for synthetic assets.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

PROVENANCE = {
    "engineering_archive",
    "remote_sensing_estimated",
    "synthetic_business_demo",
    "enterprise_verified",
}


@dataclass(frozen=True)
class SpatialAsset:
    asset_id: str
    asset_type: str
    provenance: str
    coordinate_frame: str
    geometry_xy_m: list[list[float]]
    station_id: str
    source_ref: str | None = None
    verification_status: str = "unverified"
    electrical_mapping: dict[str, str] | None = None

    def __post_init__(self):
        if not self.asset_id or not self.station_id:
            raise ValueError("asset_id and station_id are required")
        if self.provenance not in PROVENANCE:
            raise ValueError(f"unsupported provenance: {self.provenance}")
        if self.coordinate_frame not in {"ENU-m", "EPSG:32648"}:
            raise ValueError("coordinate_frame must be ENU-m or EPSG:32648")
        if self.electrical_mapping and self.provenance != "enterprise_verified":
            raise ValueError("electrical mappings require enterprise_verified provenance")
        if self.electrical_mapping and self.verification_status != "verified":
            raise ValueError("electrical mappings require verified status")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SpatialAssetRegistry:
    """Index assets by stable ID while preserving source and verification state."""

    def __init__(self, *, station_id: str, crs: str = "EPSG:32648", enu_origin_utm_m=None):
        self.station_id = station_id
        self.crs = crs
        self.enu_origin_utm_m = list(enu_origin_utm_m) if enu_origin_utm_m else None
        self._assets: dict[str, SpatialAsset] = {}

    def register(self, asset: SpatialAsset) -> SpatialAsset:
        if asset.station_id != self.station_id:
            raise ValueError("asset station_id does not match registry")
        if asset.asset_id in self._assets:
            raise ValueError(f"duplicate asset_id: {asset.asset_id}")
        self._assets[asset.asset_id] = asset
        return asset

    def replace_from_enterprise_ledger(self, asset_id: str, mapping: dict[str, str], *, verified: bool):
        if not verified:
            raise ValueError("enterprise ledger replacement requires verified=True")
        old = self._assets[asset_id]
        self._assets[asset_id] = SpatialAsset(
            **{**old.to_dict(), "provenance": "enterprise_verified",
               "verification_status": "verified", "electrical_mapping": dict(mapping)}
        )
        return self._assets[asset_id]

    def get(self, asset_id: str) -> SpatialAsset:
        return self._assets[asset_id]

    def assets(self) -> list[SpatialAsset]:
        return list(self._assets.values())

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": "012.1", "station_id": self.station_id,
                "crs": self.crs, "enu_origin_utm_m": self.enu_origin_utm_m,
                "assets": [a.to_dict() for a in self.assets()]}


def utm_to_enu(utm_xy_m, origin_utm_xy_m):
    """Translate EPSG:32648 metre coordinates to a declared local ENU origin."""
    return [float(utm_xy_m[0]) - float(origin_utm_xy_m[0]),
            float(utm_xy_m[1]) - float(origin_utm_xy_m[1])]


def enu_to_utm(enu_xy_m, origin_utm_xy_m):
    return [float(enu_xy_m[0]) + float(origin_utm_xy_m[0]),
            float(enu_xy_m[1]) + float(origin_utm_xy_m[1])]
