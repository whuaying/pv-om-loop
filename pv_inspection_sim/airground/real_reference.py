"""Six-array air-ground pilot derived from a non-authoritative Kubuqi map."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import cv2
import numpy as np
import rasterio
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform, unary_union

from .scenario import build_scenario, _road_graph, project_to_graph


def build_kubuqi_reference(data_dir, *, config=None):
    root = Path(data_dir)
    source = root / "processed" / "kubuqi_satellite.tif"
    boundary = root / "raw" / "station_boundary.geojson"
    dem_path = root / "raw" / "dem.tif"
    c = {"array_rows": 2, "array_cols": 3, "capacity_mw": 20,
         "vehicle_count": 2, "fixed_multirotor_count": 4}
    c.update(config or {})
    with rasterio.open(source) as image, rasterio.open(dem_path) as dem:
        if image.crs is None or dem.crs != image.crs or image.bounds != dem.bounds:
            raise ValueError("reference image and DEM CRS/grid must match")
        with boundary.open("r", encoding="utf-8") as f:
            feature=json.load(f)["features"][0]
        geom=shape(feature["geometry"])
        to_utm=Transformer.from_crs(4326,image.crs,always_xy=True).transform
        projected=transform(to_utm,geom)
        # Place six 300 m cells inside the central southern part of the
        # satellite-derived contour, away from its sloped eastern edge.
        x0,y0=int(c.pop("x0",429)),int(c.pop("y0",577))
        pixel_polys=[]
        for r in range(2):
            for col in range(3):
                x=x0+col*30
                y=y0+r*30
                corners=[image.transform*(x,y), image.transform*(x+30,y),
                         image.transform*(x+30,y+30), image.transform*(x,y+30)]
                cell=shape({"type":"Polygon","coordinates":[corners+[corners[0]]]})
                fraction=cell.intersection(projected).area/cell.area
                if fraction < .92:
                    raise ValueError(f"array A{r*3+col+1:02d} only {fraction:.1%} inside reference contour")
                pixel_polys.append([[x,y],[x+30,y],[x+30,y+30],[x,y+30],[x,y]])
        base=build_scenario(c)
        base["scenario_id"]="KUBUQI-REFERENCE-6ARRAY"
        base["data_source"]="sentinel2_reference_six_array_synthetic"
        lon,lat=Transformer.from_crs(image.crs,4326,always_xy=True).transform(image.bounds.left+x0*10,
                                                                                image.bounds.top-y0*10)
        base["coordinate_system"]={"type":"local_ENU_m","origin":{
            "origin_lon_deg":lon,"origin_lat_deg":lat,"origin_height_m":float(dem.read(1)[y0//3,x0//3]),
            "local_origin_utm_m":[image.bounds.left+x0*10,image.bounds.top-y0*10],
            "vertical_datum":str(dem.tags().get("VERTICAL_DATUM","EGM2008")),
            "crs":image.crs.to_string(),"boundary_status":"satellite-derived estimated outer contour, pending enterprise verification"}}
        # Local coordinates match the reference planner's south-positive y convention.
        for i,asset in enumerate(base["assets"]):
            r,col=divmod(i,3)
            x=x0+col*30
            y=y0+r*30
            points=[[x,y],[x+30,y],[x+30,y+30],[x,y+30],[x,y]]
            asset["polygon_xy_m"]=[[(px-x0)*10,(py-y0)*10] for px,py in points]
            asset["center_xy_m"]=[(x+15-x0)*10,(y+15-y0)*10]
            asset["strings"]=[f"{asset['asset_id']}-S{s:02d}" for s in range(1,13)]
            asset["capacity_kw"]=float(c["capacity_mw"])*1000/6
        # DEM's 30 m grid cannot be reindexed with 10 m Sentinel pixel offsets.
        # Reproject directly onto the planner's 30 m ENU grid.
        from rasterio.warp import reproject, Resampling
        x_min=(x0*10//30)*30
        y_min=(y0*10//30)*30
        x_max=((x0+90)*10+29)//30*30
        y_max=((y0+60)*10+29)//30*30
        cols=(x_max-x_min)//30+1
        rows=(y_max-y_min)//30+1
        dst=np.empty((rows,cols),np.float32)
        dst_transform=rasterio.Affine(30,0,image.bounds.left+x_min,0,-30,image.bounds.top-y_min)
        reproject(rasterio.band(dem,1),dst,src_transform=dem.transform,src_crs=dem.crs,
                  src_nodata=dem.nodata,dst_transform=dst_transform,dst_crs=dem.crs,
                  dst_nodata=np.nan,resampling=Resampling.bilinear)
        ground=dst
        terrain_extent=[x_min,y_min,x_max,y_max]
        base["terrain"]={"resolution_m":30.0,"origin_xy_m":[0,0],
            "rows":rows,"cols":cols,"elevation_m":ground.astype(float).tolist(),
            "source":"Copernicus DEM GLO-30 DSM, 30 m, historical 2011–2015",
            "terrain_type":"reference_dsm"}
        base["assumptions"].update(inspection_altitude_m=35.0, minimum_ground_clearance_m=12.0,
            obstacle_clearance_m=5.0, capacity_mw=c["capacity_mw"],
            strip_alignment="centered", high_precision_waypoints=True)
        # Lay out road centre lines on visibly open satellite corridors and
        # put stops on each road adjoining a 300 m candidate cell.
        roads=[]
        for i,yy in enumerate((558,587,617,647)):
            roads.append({"road_id":f"KBQ-H{i+1}","type":"candidate_visual_corridor",
                "polyline_xy_m":[[(430-x0)*10,(yy-y0)*10],[(520-x0)*10,(yy-y0)*10]],"blocked":False,
                "data_source":"manual interpretation of 10 m imagery; accessibility unverified"})
        for i,xx in enumerate((447,477,507)):
            roads.append({"road_id":f"KBQ-V{i+1}","type":"candidate_visual_corridor",
                "polyline_xy_m":[[(xx-x0)*10,(558-y0)*10],[(xx-x0)*10,(647-y0)*10]],"blocked":False,
                "data_source":"manual interpretation of 10 m imagery; accessibility unverified"})
        graph,nodes=_road_graph(roads)
        road_edges={r["road_id"]:[list(pair) for pair in zip(r["graph_nodes"],r["graph_nodes"][1:])] for r in roads}
        stops=[]
        for i,asset in enumerate(base["assets"]):
            row,col=divmod(i,3)
            road_y=(558,587,617)[row]
            center=asset["center_xy_m"][0]
            node,pos=project_to_graph(graph,nodes,[center, (road_y-y0)*10],road_edges)
            stops.append({"stop_id":f"KBQ-STOP-{asset['asset_id']}","asset_id":asset["asset_id"],"node":node,
                "position_m":[pos[0],pos[1],float(ground[min(rows-1,int(pos[1]//30)),min(cols-1,int(pos[0]//30))])],
                "surface":"unknown","accessible":True,"cable_point_xy_m":[center,asset["polygon_xy_m"][0][1]-3],
                "combiner_point_xy_m":asset["combiner_xy_m"],"walk_speed_mps":1.2,
                "data_source":"candidate position; verify against enterprise as-built drawing"})
        depot_node,depot_xy=project_to_graph(graph,nodes,[ (440-x0)*10,(558-y0)*10],road_edges)
        base["roads"],base["road_graph"],base["road_edges"],base["stops"]=roads,{"nodes":nodes},road_edges,stops
        base["depot"]={"node":depot_node,"position_m":[*depot_xy,float(ground[int(depot_xy[1]//30),int(depot_xy[0]//30)])]}
        base["fixed_base"]["position_m"]=[(480-x0)*10,(558-y0)*10,float(ground[0,2])]
        base["terrain_provenance"]={"image":str(source),"crs":image.crs.to_string(),
            "resolution_m":10,"acquired_utc":"2026-11-28T03:46:50.891Z","pixel_window":[x0,y0,x0+90,y0+60],
            "dem_pixel_aligned_enu_extent_m":terrain_extent,"terrain_grid_m":30,
            "asset_source":"synthetic 300 m grid in satellite-derived contour, not detected module rows",
            "official_boundary":False,"enterprise_boundary_status":"pending verification",
            "roads":"manual satellite-image interpretation, field access unverified",
            "stops":"candidate road-graph projections"}
        return base

