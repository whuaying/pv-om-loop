"""Provenance and confidence are simulation annotations, never a driving permit."""

from __future__ import annotations

import hashlib

from shapely.geometry import LineString, Point, Polygon, box

from .site import ROOT, Roads, ag, digest


KINDS = {
    "enterprise_confirmed": "核验后导入（当前为空）",
    "remote_sensing": "遥感栅格",
    "extracted": "算法提取",
    "inferred": "人工推测",
    "synthetic": "合成输入",
}


def record(ident, kind, source, date, resolution, confidence, **attrs):
    if kind not in KINDS:
        raise ValueError("unknown source type")
    return dict(
        id=ident,
        source_kind=kind,
        source=source,
        source_time=date,
        resolution_m=resolution,
        verification="unverified" if kind != "remote_sensing" else "reference_only",
        confidence=confidence,
        confidence_basis="assumption_not_probability",
        **attrs,
    )


def confidence(site):
    cfg = site.cfg["map"]
    c = cfg["confidence"]
    roads = {k: c.get(r["road_class"]) for k, r in site.roads.items()}
    pads = {k: c["depot" if p["node"] == site.home else "candidate"] for k, p in site.pads.items()}
    for k, v in cfg["overrides"].get(site.key, {}).items():
        if k not in roads and k not in pads:
            raise ValueError(f"unknown confidence ID {k}")
        (roads if k in roads else pads)[k] = v
    if any(x is not None and not 0 <= x <= 1 for x in [*roads.values(), *pads.values()]):
        raise ValueError("confidence must be null or in [0,1]")
    return {"road": roads, "pad": pads}


def hypothetical_zone(site):
    spec = site.cfg["map"]
    road = spec["synthetic_exclusion_on"][site.key]
    edges = site.s["road_edges"][road]
    a, b = edges[len(edges) // 2]
    x, y = [(i + j) / 2 for i, j in zip(site.nodes[a][:2], site.nodes[b][:2])]
    r = spec["exclusion_half_m"]
    return box(x - r, y - r, x + r, y + r)


class Policy:
    """Disabling uncertainty costs cannot reopen exclusions, unknown roads or stops."""

    def __init__(self, site, scale=0.0, *, zone=False, verified_only=False, unknown=()):
        spec = site.cfg["map"]
        if scale < 0 or spec["pad_penalty_s"] < 0 or not 0 <= spec["lower_than"] <= 1:
            raise ValueError("invalid risk policy")
        self.scale = scale if site.cfg["switches"]["confidence"] else 0.0
        self.cost = spec["pad_penalty_s"]
        self.threshold = spec["lower_than"]
        self.trust = confidence(site)
        self.verified_only = verified_only
        self.banned = set(unknown) | set(spec["forbidden_roads"].get(site.key, []))
        self.banned.update(spec["forbidden_pads"].get(site.key, []))
        if self.banned - site.roads.keys() - site.pads.keys():
            raise ValueError("unknown restriction ID")
        self.zones = [hypothetical_zone(site)] if zone else []
        if site.s.get("pond_polygon_xy_m"):
            self.zones.append(Polygon(site.s["pond_polygon_xy_m"]))
        self.zones.extend(Polygon(coords) for coords in spec.get("excluded_xy_m", {}).get(site.key, []))
        if any(not g.is_valid or g.is_empty for g in self.zones):
            raise ValueError("invalid ground exclusion")

    def allowed(self, kind, ident):
        # Neither reference site has an enterprise survey. The strict set is empty by construction.
        return (
            not self.verified_only and ident not in self.banned and self.trust[kind].get(ident) not in (None, 0)
        )

    def excluded(self, a, b=None):
        if not self.zones:
            return False
        shape = Point(a[:2]) if b is None else LineString([a[:2], b[:2]])
        return any(zone.intersects(shape) for zone in self.zones)

    def road_penalty(self, ident, length):
        return self.scale * length * (1 - self.trust["road"][ident])

    def pad_penalty(self, ident):
        return self.cost * self.scale * (1 - self.trust["pad"][ident])

    def low(self, rid):
        return self.trust["road"][rid] < self.threshold


def risk_runs(engine):
    from .dispatch import summary

    site = engine.site
    weights = site.cfg["map"]["penalty_s_per_m"]
    road_id = site.cfg["map"]["synthetic_exclusion_on"][site.key]
    for tag, weight, options in [
        *(("soft", x, {}) for x in weights),
        ("unknown", weights[-1], {"unknown": [road_id]}),
        ("synthetic_zone", weights[-1], {"zone": True}),
        ("verified_only", weights[-1], {"verified_only": True}),
    ]:
        policy = Policy(site, weight, **options)
        graph = Roads(site, policy=policy)
        for strategy in ("nearest", "joint") if tag == "soft" else ("nearest",):
            p = engine.plan(strategy, roads=graph)
            meta = {
                "experiment": 20,
                "case": tag,
                "penalty_s_m": policy.scale,
                "permitted_edges": len(graph.lookup) // 2,
                "eligible_pads": sum(graph.pad_ok(pad) for pad in site.pads.values()),
                "unverified_boundary": True,
            }
            yield {**meta, **summary(p)}, {**meta, "plan": p}


def raster_refs(site):
    south = site.key == "008"
    paths = (
        ["kubuqi_south/kubuqi_south_satellite.tif", "kubuqi_south/kubuqi_south_dem_30m.tif"]
        if south
        else ["processed/kubuqi_satellite.tif", "raw/dem.tif"]
    )
    source = site.s["site_config"]["data_provenance"]
    for ident, path, field, resolution, time in zip(
        ("ortho", "dsm"),
        paths,
        ("imagery_source", "dem_source"),
        (10, 30),
        ("2026-11-28", "2010–2018" if south else "2011–2015"),
    ):
        f = ROOT / "data" / path
        yield record(
            ident,
            "remote_sensing",
            source[field],
            time,
            resolution,
            None,
            path=f.relative_to(ROOT.parent).as_posix(),
            sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
        )


def layers(site):
    s = site.s
    trust = confidence(site)
    date = "2026-11-28"
    ref = site.source.relative_to(ROOT.parent).as_posix()
    ortho, dsm = raster_refs(site)
    objects = []
    for rid, r in site.roads.items():
        fake = r.get("road_origin", "").startswith("simulated")
        objects.append(
            record(
                rid,
                "synthetic" if fake else "inferred",
                r.get("road_origin", r.get("data_source", "layout corridor")),
                None if fake else date,
                None if fake else 10,
                trust["road"][rid],
                object="road",
                road_class=r["road_class"],
                edges=s["road_edges"][rid],
                polyline_xy_m=r["polyline_xy_m"],
            )
        )
    for pid, p in site.pads.items():
        objects.append(
            record(
                pid,
                "inferred",
                p.get("data_source", ref),
                date,
                10,
                trust["pad"][pid],
                object="stop",
                node=p["node"],
                position_m=p["position_m"],
                parking_deg=ag._stop_slope_deg(s, p),
                slope_source="dsm",
            )
        )
    obstacles = []
    if s.get("pond_polygon_xy_m"):
        obstacles.append(
            record(
                "pond",
                "inferred",
                "kubuqi_south.py / ortho",
                date,
                10,
                None,
                object="water",
                polygon_xy_m=s["pond_polygon_xy_m"],
                scope="ground",
            )
        )
    obstacles.append(
        record(
            "test_exclusion",
            "synthetic",
            "EXP-20 test polygon",
            None,
            None,
            None,
            object="exclusion",
            polygon_xy_m=list(hypothetical_zone(site).exterior.coords),
            scope="EXP20.synthetic_zone only",
        )
    )
    for n, coords in enumerate(site.cfg["map"].get("excluded_xy_m", {}).get(site.key, [])):
        obstacles.append(
            record(
                f"configured-{n}",
                "inferred",
                "config.json",
                None,
                None,
                None,
                object="exclusion",
                polygon_xy_m=coords,
                scope="ground",
            )
        )
    assets = []
    for a in s["assets"]:
        assets.append(
            record(
                a["asset_id"],
                "extracted",
                "ortho + site partition",
                date,
                10,
                None,
                object="array",
                polygon_xy_m=a["polygon_xy_m"],
                holes=a.get("interior_rings_xy_m", []),
                mappings=[
                    {
                        "inverter_id": None,
                        "string_id": t,
                        "component_id": None,
                        "cluster_id": a["string_to_cluster"].get(t),
                        "component_utm_xy_m": None,
                        "source_kind": "synthetic",
                        "verification": "unmapped",
                    }
                    for t in a["strings"]
                ],
            )
        )
    return {
        "site": site.key,
        "catalog": KINDS,
        "boundary": "unverified_boundary",
        "enterprise_confirmed_count": 0,
        "source_config": ref,
        "simulation_only": True,
        "Geometry": {
            "coordinates": s["coordinate_system"],
            "imagery": ortho,
            "rings_xy_m": s.get("station_boundaries_xy_m", [s["station_boundary_xy_m"]]),
            "holes": s.get("station_boundary_holes_xy_m", []),
            "obstacles": obstacles,
            "air_obstacles": s["obstacles"],
            "air_exclusions": s["no_fly_zones"],
        },
        "Terrain": {
            "raster": dsm,
            "grid": {
                k: s["terrain"][k]
                for k in ("rows", "cols", "resolution_m", "origin_xy_m", "row_order", "vertical_datum")
            },
            "grid_hash": digest(s["terrain"]["elevation_m"]),
            "pre_construction": True,
        },
        "Traversability": {
            "objects": objects,
            "nodes": site.nodes,
            "constraints": site.limits,
            "field_approved": False,
            "map_policy": site.cfg["map"],
        },
        "Environment": record(
            "weather",
            "synthetic",
            "config.json",
            None,
            None,
            None,
            normal=site.cfg["weather"],
            stress=site.cfg["stress"],
        ),
        "Asset": assets,
        "Mission": {
            "source_kind": "synthetic",
            "tasks": site.tasks,
            "excluded_ground": site.ground,
            "l3_pool": site.screen["pending_l3_pool"],
            "screening": site.screen["stats"],
            "contract": digest(site.tasks),
            "deferred": site.deferred,
        },
    }
