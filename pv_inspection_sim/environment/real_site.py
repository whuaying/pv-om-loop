"""Build an auditable planner scene from the supplied Kubuqi reference rasters."""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.features import rasterize, shapes
from rasterio.warp import transform_geom
from shapely import transform as shapely_transform_coords
from shapely.geometry import box, mapping, shape
from pyproj import Transformer

from ..core import _validate_scenario, generate_scenario


def _shapely_xy(geom, fn):
    """Apply a vectorised (x, y) -> (x, y) coordinate function to a 2D geometry."""
    return shapely_transform_coords(geom, lambda coords: np.column_stack(fn(coords[:, 0], coords[:, 1])))


def _read_boundary(path, target_crs):
    doc=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    features=doc.get("features",[])
    if not features: raise ValueError("boundary GeoJSON has no features")
    declared=doc.get("crs",{}).get("properties",{}).get("name") if isinstance(doc.get("crs"),dict) else None
    source_crs=declared or "EPSG:4326"
    geometries=[]
    for feature in features:
        geom=feature.get("geometry")
        if not geom: continue
        projected=transform_geom(source_crs,target_crs,geom,precision=3)
        poly=shape(projected)
        if not poly.is_valid: poly=poly.buffer(0)
        if not poly.is_empty: geometries.append(poly)
    from shapely.ops import unary_union
    boundary=unary_union(geometries)
    if boundary.is_empty or boundary.area<=0: raise ValueError("boundary geometry is empty")
    return boundary,doc,source_crs


def _manual_units(path,target_crs,local_origin):
    doc=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    features=doc.get("features",[])
    if not features: raise ValueError("manual correction GeoJSON has no features")
    source_crs=doc.get("crs",{}).get("properties",{}).get("name") if isinstance(doc.get("crs"),dict) else None
    source_crs=source_crs or doc.get("coordinate_reference_system") or "EPSG:4326"
    units=[]
    for i,feature in enumerate(features):
        projected=transform_geom(source_crs,target_crs,feature["geometry"],precision=3)
        poly=shape(projected)
        if not poly.is_valid: poly=poly.buffer(0)
        if poly.geom_type=="MultiPolygon": polys=list(poly.geoms)
        else: polys=[poly]
        for j,p in enumerate(polys):
            if p.is_empty or p.area<1: continue
            local=_shapely_xy(p,lambda x,y:(x-local_origin[0],local_origin[1]-y))
            units.append({"geometry":local,"source":"manual_correction_geojson",
                          "unit_id":str(feature.get("properties",{}).get("asset_id",feature.get("id",f"MANUAL-{i+1:03d}")))+
                                   (f"-{j+1:02d}" if len(polys)>1 else ""),
                          "properties":feature.get("properties",{})})
    return units,source_crs


def build_real_site(data_dir,output_dir,*,manual_units_path=None,cell_size_m=300,
                    darkness_value=120,min_candidate_fraction=.30,min_component_px=8,
                    uav_count=8,inspection_altitude_m=35):
    data=Path(data_dir);out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    image_path=data/"processed"/"kubuqi_satellite.tif"
    dem_path=data/"raw"/"dem.tif"
    boundary_path=data/"raw"/"station_boundary.geojson"
    with rasterio.open(image_path) as img_ds, rasterio.open(dem_path) as dem_ds:
        if img_ds.crs is None or dem_ds.crs is None: raise ValueError("image and DEM must have declared CRS")
        if img_ds.crs!=dem_ds.crs: raise ValueError("image and DEM CRS differ; reproject the DEM explicitly")
        if tuple(img_ds.bounds)!=tuple(dem_ds.bounds): raise ValueError("image and DEM bounds differ")
        if img_ds.transform.c!=dem_ds.transform.c or img_ds.transform.f!=dem_ds.transform.f:
            raise ValueError("image and DEM origins differ")
        image=np.moveaxis(img_ds.read([1,2,3]),0,-1)
        image_profile={"width":img_ds.width,"height":img_ds.height,"count":img_ds.count,
            "crs":img_ds.crs.to_string(),"transform":list(img_ds.transform),"bounds":list(img_ds.bounds),
            "resolution_m":list(img_ds.res),"nodata":img_ds.nodata,"dtype":list(img_ds.dtypes),"tags":img_ds.tags()}
        dem_values=dem_ds.read(1,masked=True)
        dem_profile={"width":dem_ds.width,"height":dem_ds.height,"count":dem_ds.count,
            "crs":dem_ds.crs.to_string(),"transform":list(dem_ds.transform),"bounds":list(dem_ds.bounds),
            "resolution_m":list(dem_ds.res),"nodata":dem_ds.nodata,"dtype":list(dem_ds.dtypes),"tags":dem_ds.tags(),
            "valid_fraction":float((~dem_values.mask).mean())}
        dem_grid=dem_values.filled(np.nan).astype(np.float64)
        boundary,boundary_doc,boundary_source_crs=_read_boundary(boundary_path,img_ds.crs)
        boundary_mask=rasterize([(mapping(boundary),1)],out_shape=(img_ds.height,img_ds.width),
                                transform=img_ds.transform,all_touched=True).astype(bool)
        hsv=cv2.cvtColor(image,cv2.COLOR_RGB2HSV)
        candidate=((hsv[:,:,2]<int(darkness_value)) & boundary_mask).astype(np.uint8)*255
        # Open the 10 m mask to split narrow bridges, close only small gaps, and
        # keep holes as inspection exclusions in the candidate geometry.
        open_kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))
        candidate=cv2.morphologyEx(candidate,cv2.MORPH_OPEN,open_kernel)
        candidate=cv2.morphologyEx(candidate,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)))
        candidate[~boundary_mask]=0
        nlabels,labels,stats,_=cv2.connectedComponentsWithStats(candidate,8)
        clean=np.zeros_like(candidate)
        for idx in range(1,nlabels):
            if stats[idx,cv2.CC_STAT_AREA]>=int(min_component_px): clean[labels==idx]=255
        candidate=clean
        # Planner grid coordinates are DEM pixel-center coordinates. The raster
        # edge extent is 8100 m; the first-to-last 30 m node span is 8070 m.
        local_origin=(dem_ds.transform.c+dem_ds.res[0]/2,dem_ds.bounds.bottom+dem_ds.res[1]/2)
        units=[]
        manual_crs=None
        if manual_units_path:
            units,manual_crs=_manual_units(manual_units_path,img_ds.crs,local_origin)
        if not units:
            local_boundary=_shapely_xy(boundary,lambda x,y:(x-local_origin[0],y-local_origin[1]))
            height,width=candidate.shape
            local_candidate_transform=rasterio.Affine(img_ds.res[0],0,0,0,-img_ds.res[1],0)
            # Planner cells are clipped to the estimated boundary. A cell is
            # retained only when enough of its 10 m pixels are dark candidates.
            nx=max(1,math.ceil(local_boundary.bounds[2]/cell_size_m))
            ny=max(1,math.ceil(local_boundary.bounds[3]/cell_size_m))
            for row in range(ny):
                for col in range(nx):
                    cell=box(col*cell_size_m,row*cell_size_m,min((col+1)*cell_size_m,local_boundary.bounds[2]),
                             min((row+1)*cell_size_m,local_boundary.bounds[3]))
                    clipped=cell.intersection(local_boundary)
                    if clipped.is_empty or clipped.area<cell_size_m*cell_size_m*.12: continue
                    # Image row zero is north; convert ENU y cell to image rows.
                    west=local_origin[0]+col*cell_size_m
                    east=local_origin[0]+(col+1)*cell_size_m
                    south=local_origin[1]+row*cell_size_m
                    north=local_origin[1]+(row+1)*cell_size_m
                    x0=max(0,int(math.floor((west-img_ds.bounds.left)/img_ds.res[0])))
                    x1=min(width,int(math.ceil((east-img_ds.bounds.left)/img_ds.res[0])))
                    y0=max(0,int(math.floor((img_ds.bounds.top-north)/img_ds.res[1])))
                    y1=min(height,int(math.ceil((img_ds.bounds.top-south)/img_ds.res[1])))
                    window=boundary_mask[y0:y1,x0:x1]
                    if window.size==0: continue
                    dark_fraction=float((candidate[y0:y1,x0:x1]>0).sum()/max(1,window.sum()))
                    if dark_fraction<min_candidate_fraction: continue
                    geom=clipped
                    if geom.geom_type=="MultiPolygon": geom=max(geom.geoms,key=lambda p:p.area)
                    units.append({"geometry":geom,"source":"satellite_candidate_grid_cell",
                                  "unit_id":f"PV-CAND-R{row+1:02d}-C{col+1:02d}",
                                  "properties":{"candidate_fraction":dark_fraction,"grid_cell_m":cell_size_m}})
        if not units: raise ValueError("segmentation produced no candidate planning cells; supply manual GeoJSON or relax thresholds")
        # DEM nodes are the source 30 m pixel centers; local planner coordinates
        # start at the south-west pixel center and span 8070 m per axis.
        dem_res=float(dem_ds.res[0]); grid_cols=dem_ds.width;grid_rows=dem_ds.height
        terrain=np.where(np.isfinite(dem_grid),dem_grid,0.0)
        if not np.isfinite(dem_grid).all():
            valid=np.isfinite(dem_grid)
            from scipy.ndimage import distance_transform_edt
            nearest=distance_transform_edt(~valid,return_distances=False,return_indices=True)
            terrain[~valid]=terrain[tuple(nearest[:,~valid])]
        # ENU y increases north, so flip the north-up source into south-to-north rows.
        elevation_origin=float(np.flipud(terrain)[0,0])
        elevation=np.flipud(terrain).tolist()
        width_m=(grid_cols-1)*dem_res;height_m=(grid_rows-1)*dem_res
        # No surveyed launch point exists. Model a clearly hypothetical staging
        # point 100 m south of the estimated boundary, adjacent to its southern
        # access edge, while keeping it inside the DEM coverage.
        south_y=float(boundary.bounds[1]-100.0)
        staging_x=float((boundary.bounds[0]+boundary.bounds[2])/2)
        base_x=min(max(staging_x-local_origin[0],dem_res),width_m-dem_res)
        base_y=min(max(south_y-local_origin[1],dem_res),height_m-dem_res)
        scenario=generate_scenario({"seed":20261128,"scenario_id":"KUBUQI-S2A-20261128-REALREF",
            "terrain_type":"flat","width_m":width_m,"height_m":height_m,"resolution_m":dem_res,
            "array_rows":1,"array_cols":1,"asset_width_m":min(100,width_m/4),"asset_height_m":min(60,height_m/4),
            "capacity_mw":0,"uav_count":uav_count,"base_count":1,"base_capacity":uav_count,
            "base_unavailable":False,"fault_count":0,"obstacles":False,
            "inspection_altitude_m":inspection_altitude_m,"camera_fov_deg":70,"side_overlap":.25,
            "battery_wh":5000,"reserve_wh":750,"minimum_ground_clearance_m":15,"obstacle_clearance_m":5})
        scenario["terrain"]={"resolution_m":dem_res,"rows":grid_rows,"cols":grid_cols,
            "origin_xy_m":[0,0],"elevation_m":elevation,"terrain_type":"copernicus_dem_glo30",
            "source":"Copernicus DEM GLO-30 DSM","crs":dem_profile["crs"],"vertical_datum":dem_profile["tags"].get("VERTICAL_DATUM","unknown")}
        origin_lon,origin_lat=Transformer.from_crs(img_ds.crs,"EPSG:4326",always_xy=True).transform(local_origin[0],local_origin[1])
        scenario["coordinate_system"]={"type":"local_ENU_m","origin":{"origin_lon_deg":float(origin_lon),
            "origin_lat_deg":float(origin_lat),
            "origin_height_m":elevation_origin,"vertical_datum":dem_profile["tags"].get("VERTICAL_DATUM","EGM2008")},
            "horizontal_crs":"EPSG:32648","local_origin_utm_m":list(local_origin),"y_axis":"north"}
        scenario["bases"][0].update({"position_m":[base_x,base_y,float(_sample_dem(elevation,dem_res,base_x,base_y))],"base_id":"KUBUQI-BASE-01","capacity":uav_count,"turnaround_s":300,
            "data_source":"simulation_assumption","placement":"hypothetical staging point 100 m south of satellite-estimated boundary; no surveyed launch pad or road access supplied"})
        for i,uav in enumerate(scenario["uavs"],1): uav["uav_id"]=f"KUBUQI-UAV-{i:02d}";uav["base_id"]="KUBUQI-BASE-01"
        assets=[];tasks=[];array_features=[]
        for idx,unit in enumerate(units,1):
            geom=unit["geometry"]
            if geom.geom_type=="MultiPolygon": geom=max(geom.geoms,key=lambda p:p.area)
            if geom.geom_type!="Polygon" or geom.area<1: continue
            outer=[[float(x),float(y)] for x,y in list(geom.exterior.coords)]
            aid=unit["unit_id"]
            assets.append({"asset_id":aid,"polygon_xy_m":outer,"capacity_kw":0,"asset_ids":[],
                "data_source":unit["source"],"candidate_status":"unverified_satellite_candidate",
                "interior_rings_xy_m":[[[float(x),float(y)] for x,y in ring.coords] for ring in geom.interiors]})
            tasks.append({"task_id":f"TASK-{aid}","asset_ids":[aid],"type":"candidate_region_inspection",
                "priority":50,"release_time_s":0,"deadline_s":86400,"sensor":"rgb","service_s":0,
                "completion_condition":"coverage_proxy","data_source":unit["source"]})
            # Keep local ENU geometry in the planner scene and export this
            # feature in projected EPSG:32648 coordinates for GIS clients.
            utm_geom=_shapely_xy(geom,lambda x,y:(x+local_origin[0],y+local_origin[1]))
            array_features.append({"type":"Feature","id":aid,"properties":{"asset_id":aid,
                "candidate_status":"unverified_satellite_candidate","source":unit["source"],**unit["properties"]},
                "geometry":mapping(utm_geom)})
        scenario["assets"]=assets;scenario["tasks"]=tasks
        for asset in assets:
            for hole_index,hole in enumerate(asset.get("interior_rings_xy_m",[]),1):
                if len(hole)>=4:
                    scenario["no_fly_zones"].append({"zone_id":f"{asset['asset_id']}-HOLE-{hole_index:02d}",
                        "type":"polygon","polygon_xy_m":hole,"data_source":"candidate_geometry_interior_hole"})
        scenario["data_source"]="sentinel2_candidate_geometry_with_copernicus_dem"
        scenario["station_id"]="KUBUQI-ESTIMATED-BOUNDARY"
        scenario["environment_id"]="KUBUQI-ENV-20261128-01"
        scenario["assumptions"].update({"source_boundary_status":"satellite-derived estimate; not surveyed or official",
            "candidate_units":"300 m planning cells intersecting dark-mask candidate coverage; not verified electrical arrays",
            "modeled_operating_area":"satellite-estimated boundary; inspection task cells are clipped to this geometry; transit/return paths may cross outside it",
            "raster_edge_extent_m":[float(img_ds.width*img_ds.res[0]),float(img_ds.height*img_ds.res[1])],
            "planner_node_span_m":[width_m,height_m],
            "base_location_status":"hypothetical simulated staging point; no on-site base coordinates provided",
            "image_resolution_m":float(img_ds.res[0]),"dem_resolution_m":dem_res,
            "equipment_parameters":"simulated: 8 UAV, 5 kWh battery, 35 m AGL, RGB, 15 m ground clearance",
            "manual_units_path":str(manual_units_path) if manual_units_path else None,
            "candidate_mask_method":f"HSV value < {darkness_value}; 7 px elliptical opening; 3 px closing; min component {min_component_px}px"})
        scenario["reference_metadata"]={"image":image_profile,"dem":dem_profile,
            "boundary_source_crs":boundary_source_crs,"boundary_properties":boundary_doc["features"][0].get("properties",{}),
            "manual_units_crs":manual_crs,"local_origin_utm_m":list(local_origin),
            "boundary_area_m2":float(boundary.area),"candidate_unit_count":len(assets),
            "candidate_region_area_m2":float(sum(_poly_area(a["polygon_xy_m"]) for a in assets)),
            "staging_point_utm_m":[float(local_origin[0]+base_x),float(local_origin[1]+base_y)],
            "staging_point_relative_to_boundary":"hypothetical; 100 m south of estimated boundary extent, inside DEM coverage",
            "vertical_datum":"EGM2008","data_limitations":["estimated boundary is not an official cadastral survey",
            "candidate regions are not verified electrical arrays","10 m imagery cannot resolve individual modules",
            "DEM is a 2011-2015 DSM and does not represent current structures or construction changes"]}
        _validate_scenario(scenario)
    # Export mask, overlay, polygons and complete scene.
    overlay=image.copy()
    overlay[candidate>0]=(0.35*overlay[candidate>0]+0.65*np.array([0,220,255])).astype(np.uint8)
    contours,hierarchy=cv2.findContours(candidate,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(overlay,contours,-1,(255,0,255),1)
    with rasterio.open(out/"boundary_mask.tif","w",driver="GTiff",height=boundary_mask.shape[0],width=boundary_mask.shape[1],count=1,dtype="uint8",crs=image_profile["crs"],transform=rasterio.Affine(*image_profile["transform"][:6])) as ds: ds.write((boundary_mask*255).astype(np.uint8),1)
    with rasterio.open(out/"candidate_mask.tif","w",driver="GTiff",height=candidate.shape[0],width=candidate.shape[1],count=1,dtype="uint8",crs=image_profile["crs"],transform=rasterio.Affine(*image_profile["transform"][:6])) as ds: ds.write(candidate,1)
    from PIL import Image
    Image.fromarray(overlay).save(out/"segmentation_overlay.png")
    Image.fromarray((boundary_mask*255).astype(np.uint8)).save(out/"boundary_mask.png")
    geojson={"type":"FeatureCollection","name":"satellite-derived candidate planning units",
        "crs":{"type":"name","properties":{"name":image_profile["crs"]}},"features":array_features}
    (out/"array_polygons.geojson").write_text(json.dumps(geojson,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (out/"environment.json").write_text(json.dumps(scenario,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (out/"terrain_metadata.json").write_text(json.dumps({"terrain":scenario["terrain"],"crs":"EPSG:32648","vertical_datum":"EGM2008",
        "source":"Copernicus DEM GLO-30 DSM","source_resolution_m":30,"local_enu_origin_utm_m":list(local_origin),
        "sample_orientation":"north-up source flipped into planner rows; node (0,0) is south-west pixel center; local ENU x=east,y=north","nodata_source":dem_profile["nodata"],
        "nodata_valid_fraction":dem_profile["valid_fraction"]},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    report={"data_source":"Sentinel-2 L2A RGB + Copernicus DEM GLO-30 DSM + satellite-derived estimated boundary",
        "candidate_unit_count":len(scenario["assets"]),"candidate_pixels":int((candidate>0).sum()),
        "boundary_pixels":int(boundary_mask.sum()),"candidate_fraction_within_boundary":float((candidate>0).sum()/max(1,boundary_mask.sum())),
        "cell_size_m":cell_size_m,"darkness_value_threshold":darkness_value,"minimum_candidate_fraction_per_cell":min_candidate_fraction,
        "manual_units_path":str(manual_units_path) if manual_units_path else None,"dem_valid_fraction":dem_profile["valid_fraction"],
        "warnings":scenario["reference_metadata"]["data_limitations"]}
    (out/"segmentation_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return scenario,report


def _sample_dem(grid,res,x,y):
    from ..core import Planner
    return Planner.__new__(Planner).elevation(x,y) if False else _bilinear(grid,x/res,y/res)


def _bilinear(grid,col,row):
    rows,cols=len(grid),len(grid[0]);col=min(max(0,col),cols-1);row=min(max(0,row),rows-1)
    c0,r0=int(col),int(row);c1,r1=min(c0+1,cols-1),min(r0+1,rows-1);fx,fy=col-c0,row-r0
    return (grid[r0][c0]*(1-fx)*(1-fy)+grid[r0][c1]*fx*(1-fy)+grid[r1][c0]*(1-fx)*fy+grid[r1][c1]*fx*fy)


def _poly_area(ring):
    return abs(sum(ring[i][0]*ring[(i+1)%len(ring)][1]-ring[(i+1)%len(ring)][0]*ring[i][1] for i in range(len(ring))))/2
