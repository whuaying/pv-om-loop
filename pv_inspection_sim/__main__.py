"""CLI: python -m pv_inspection_sim generate|plan|simulate|run"""
from __future__ import annotations

import argparse
import csv as _csv
import json
import sys
from pathlib import Path

from .core import Planner, benchmark, dumps, generate_scenario, optimize_fleet, replan, simulate


def _read(path: str):
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)


def _write(data, path: str | None):
    text = dumps(data) + "\n"
    if path:
        with Path(path).open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pv_inspection_sim", description="Terrain-aware multi-UAV inspection planner")
    subs = parser.add_subparsers(dest="command", required=True)
    gen = subs.add_parser("generate", help="generate deterministic synthetic scenario JSON")
    gen.add_argument("--config", help="JSON configuration")
    gen.add_argument("--seed", type=int, help="override seed")
    gen.add_argument("--output", help="output JSON path; default stdout")
    for cmd in ("plan", "run"):
        p = subs.add_parser(cmd, help="plan missions for a scenario" if cmd == "plan" else "generate, plan, and replay")
        p.add_argument("--scenario", required=True)
        p.add_argument("--strategy", choices=("S0", "S1", "S2", "S4"), default="S2",
                       help="S0 distance A*, S1 slope-penalized A*, S2 priority ordering + greedy assignment, S4 route-aware ordering + joint-search initializer")
        p.add_argument("--output", help="output JSON path; default stdout")
    p = subs.add_parser("simulate", help="replay a plan as task-level events")
    p.add_argument("--scenario", required=True); p.add_argument("--plan", required=True); p.add_argument("--output")
    p = subs.add_parser("benchmark", help="run repeatable terrain and strategy matrix")
    p.add_argument("--config", help="JSON benchmark configuration"); p.add_argument("--output")
    p = subs.add_parser("optimize-fleet", help="compare candidate fleet counts")
    p.add_argument("--scenario", required=True); p.add_argument("--counts", default="1,2,4,6,8"); p.add_argument("--strategy", choices=("S0","S1","S2","S4"),default="S2"); p.add_argument("--output")
    p = subs.add_parser("replan", help="replan unfinished tasks after a discrete event")
    p.add_argument("--scenario", required=True); p.add_argument("--plan", required=True); p.add_argument("--event", required=True)
    p.add_argument("--strategy", choices=("S0","S1","S2","S4")); p.add_argument("--output")
    p = subs.add_parser("optimize-joint",help="run bounded S4 relocation/swap route-aware optimization")
    p.add_argument("--scenario",required=True);p.add_argument("--max-iterations",type=int,default=2);p.add_argument("--output")
    p = subs.add_parser("serve-api", help="run local standard-library planner API mock")
    p.add_argument("--host",default="127.0.0.1"); p.add_argument("--port",type=int,default=8765)
    p = subs.add_parser("reference-image", help="build image_reference_synthetic scenario from corrected pixel polygons")
    p.add_argument("--polygons",required=True,help="JSON containing image_size_px and arrays[{outer,holes?}]")
    p.add_argument("--metres-per-pixel",type=float,required=True,help="explicit illustrative scale assumption")
    p.add_argument("--output-dir",required=True); p.add_argument("--output",help="also write scenario JSON here")
    p = subs.add_parser("process-image",help="segment a caller-provided satellite image and write candidate artifacts")
    p.add_argument("--image",required=True);p.add_argument("--output-dir",required=True)
    p.add_argument("--threshold",type=int,default=90);p.add_argument("--min-area-px",type=int,default=100)
    p = subs.add_parser("airground", help="mobile-nest + electrical-screening comparison; export plans, CSV/JSON, cost drivers and replay HTML")
    p.add_argument("--output-dir",required=True)
    p.add_argument("--strategy",choices=("S0","S1","S2","S4"),default="S4")
    p.add_argument("--blocked-road",action="append",default=[])
    p.add_argument("--unavailable-uav",action="append",default=[])
    p.add_argument("--unavailable-vehicle",action="append",default=[])
    p.add_argument("--max-scan-age-days",type=float,default=5.0)
    p = subs.add_parser("prepare-kubuqi-south", help="crop Kubuqi South Sentinel-2 RGB and bilinear-reproject Copernicus DEM to packaged 30 m UTM rasters")
    p.add_argument("--satellite", required=True, help="read-only raw Sentinel-2 kubuqi_south.tif path")
    p.add_argument("--dem", required=True, help="read-only Copernicus DSM GLO-30 DEM GeoTIFF path")
    p.add_argument("--output-dir", default="pv_inspection_sim/data/kubuqi_south", help="packaged cropped data directory")
    p = subs.add_parser("airground-kubuqi", help="run mobile-nest strategy comparison on Kubuqi site profiles")
    p.add_argument("--data-dir",default="pv_inspection_sim/data")
    p.add_argument("--site-config",help="optional external JSON site/rules/cost configuration")
    p.add_argument("--output-dir",required=True)
    p.add_argument("--strategy",choices=("S0","S1","S2","S4"),default="S4")
    p = subs.add_parser("blender-scene", help="build a Blender scene and render from the Kubuqi air-ground pilot")
    p.add_argument("--data-dir",default="pv_inspection_sim/data")
    p.add_argument("--site-config",help="optional external JSON site/rules/cost configuration")
    p.add_argument("--output-dir",default="outputs/blender_kubuqi")
    p.add_argument("--strategy",choices=("S0","S1","S2","S4"),default="S4")
    p.add_argument("--blender",help="Blender executable path; auto-detect when omitted")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve-api":
            from .integration.api import serve
            serve(args.host,args.port)
            return 0
        if args.command == "prepare-kubuqi-south":
            from .airground.kubuqi_south import prepare_kubuqi_south_dataset
            meta = prepare_kubuqi_south_dataset(args.satellite, args.dem, args.output_dir)
            print(json.dumps(meta, ensure_ascii=False, indent=2))
            return 0
        if args.command == "airground-kubuqi":
            from .airground import (build_kubuqi_airground, compare_event_cases,
                                    compare_strategies, cost_drivers,
                                    replan_closed_loop, write_replay)
            out=Path(args.output_dir)
            out.mkdir(parents=True,exist_ok=True)
            scenario=build_kubuqi_airground(args.data_dir,site_config_path=args.site_config)
            comparison=compare_strategies(scenario,strategy=args.strategy)
            plans=comparison.pop("plans")
            _write(scenario,str(out/"scenario.json"))
            _write(comparison,str(out/"comparison.json"))
            for key,plan in plans.items():
                _write(plan,str(out/f"plan_{key.replace('-','_')}.json"))
            _write({key:cost_drivers(plan,scenario) for key,plan in plans.items()},
                   str(out/"cost_drivers.json"))
            rows=comparison["rows"]
            with (out/"comparison.csv").open("w",encoding="utf-8",newline="") as fh:
                writer=_csv.DictWriter(fh,fieldnames=list(rows[0].keys()))
                writer.writeheader();writer.writerows(rows)
            write_replay(str(out/"replay.html"),scenario,plans["D"],
                         title="Kubuqi reference scene: six candidate arrays, mobile-nest comparison")
            event_cases=compare_event_cases(scenario,strategy=args.strategy)
            event_cases.pop("plans",None)
            _write(event_cases,str(out/"event_cases.json"))
            first=plans["D"]["sorties"]
            if first:
                rework=replan_closed_loop(scenario,plans["D"],{
                    "type":"evidence_rejected","timestamp_s":first[0]["end_s"]+1,
                    "task_id":first[0]["task_ids"][0]})
                _write(rework,str(out/"plan_D_evidence_rework.json"))
                write_replay(str(out/"replay_evidence_rework.html"),scenario,rework,
                             title="Kubuqi reference scene: evidence rework")
            print(f"Kubuqi air-ground artifacts written to {out}")
            return 0
        if args.command == "blender-scene":
            import os as _os
            import shutil as _shutil
            import subprocess as _subprocess
            from PIL import Image as _Image
            from .airground import (build_kubuqi_airground, compare_strategies,
                                    cost_drivers, run_closed_loop, write_replay)
            from .airground.geo_enu import load_kubuqi_rasters, resample_dem_grid_enu
            from .blender.pbr_textures import (generate_pv_panel_pbr_maps,
                                               generate_terrain_pbr_maps)
            out=Path(args.output_dir).resolve()
            out.mkdir(parents=True,exist_ok=True)
            scenario=build_kubuqi_airground(args.data_dir,site_config_path=args.site_config)
            is_south=scenario.get("profile_mode")=="kubuqi_south"
            if is_south:
                # Avoid re-running full-station unscreened A/C sweeps during console/3D build;
                # run Strategy D (+ same-scope screened B summary) cleanly and fast.
                plan=run_closed_loop(scenario,launch_mode="mobile",screened=True,strategy=args.strategy)
                plan_b=run_closed_loop(scenario,launch_mode="fixed",screened=True,strategy=args.strategy)
                plans={"B":plan_b,"D":plan}
                comparison={
                    "schema_version":"1.0",
                    "scenario_id":scenario["scenario_id"],
                    "boundary_status":scenario.get("boundary_status","unverified_boundary"),
                    "strategy":args.strategy,
                    "note":"Lightweight screened D/B build summary; run pv_inspection_sim.airground.south_deliverables for full A/B/C/D + stress matrix.",
                    "D_metrics":plan["metrics"],
                    "B_metrics":plan_b["metrics"],
                }
            else:
                comparison=compare_strategies(scenario,strategy=args.strategy)
                plans=comparison.pop("plans")
                plan=plans["D"]
            _write(scenario,str(out/"scenario.json"))
            _write(comparison,str(out/"comparison.json"))
            _write(plan,str(out/"plan_D.json"))
            _write({key:cost_drivers(value,scenario) for key,value in plans.items()},
                   str(out/"cost_drivers.json"))
            write_replay(str(out/"replay.html"),scenario,plan,
                         title="Kubuqi reference scene: six candidate arrays, mobile-nest replay")
            source=Path(__file__).resolve().parent/"blender"/"create_scene.py"
            terrain=scenario["terrain"]
            datum=float(scenario["coordinate_system"]["origin"]["origin_height_m"])
            is_real=scenario.get("profile_mode")=="real_station"
            is_south=scenario.get("profile_mode")=="kubuqi_south"
            pond_mask=None
            if is_real:
                from .airground.real_station import (
                    load_real_station_rasters,
                    render_real_road_topology_png,
                )
                rasters=load_real_station_rasters(
                    args.data_dir,
                    bounds_utm=scenario["site_config"]["site"]["utm_bounds_m"],
                )
                render_real_road_topology_png(out/"m2_real_road_topology.png",rasters,scenario)
            elif is_south:
                from .airground.kubuqi_south import (
                    load_kubuqi_south_rasters,
                    render_kubuqi_south_topology_png,
                )
                rasters=load_kubuqi_south_rasters(
                    args.data_dir,
                    bounds_utm=scenario["site_config"]["site"]["utm_bounds_m"],
                    data_subdir=scenario["site_config"].get("data_subdir","kubuqi_south"),
                )
                pond_mask=rasters["pond_mask"]
                render_kubuqi_south_topology_png(out/"kubuqi_south_road_topology.png",rasters,scenario)
            else:
                rasters=load_kubuqi_rasters(args.data_dir)
            frame=rasters["frame"]
            sat_rgb=rasters["sat_rgb"]
            pv_mask=rasters["pv_mask"]
            satellite_path=out/"kubuqi_satellite_crop.png"
            _Image.fromarray(sat_rgb,"RGB").save(satellite_path)
            highres_res=float(terrain.get("highres_mesh_resolution_m",60.0 if is_south else (30.0 if is_real else 4.0)))
            _, _, z_hr = resample_dem_grid_enu(rasters["dem_full"], frame, highres_res)
            highres_terrain={
                "resolution_m":highres_res,
                "rows":int(z_hr.shape[0]),
                "cols":int(z_hr.shape[1]),
                "elevation_m":[[round(float(v),4) for v in row] for row in z_hr],
                "row_order":"south_to_north",
            }
            terrain_pbr=generate_terrain_pbr_maps(
                out, sat_rgb, pv_mask, scenario["roads"], scenario["stops"],
                width_m=frame.width_m, height_m=frame.height_m,
                tex_w=1200,
                tex_h=1312 if is_south else (1584 if is_real else 800),
                facilities=scenario.get("facilities",()),
                pond_mask=pond_mask,
            )
            panel_pbr=generate_pv_panel_pbr_maps(out)
            alarm_cids=sorted({
                a.get("cluster_id")
                for a in (plan.get("screening",{}).get("alarms",[]) + plan.get("pending_l3_pool",[]))
                if a.get("cluster_id")
            })
            pilot={
                "schema_version":"1.0",
                "profile_mode":scenario.get("profile_mode","six_array_pilot"),
                "scene_id":scenario["scenario_id"],
                "coordinate_system":scenario["coordinate_system"],
                "terrain":terrain,
                "highres_terrain":highres_terrain,
                "pv_mask_grid":[[1 if int(px)>0 else 0 for px in row] for row in pv_mask],
                "alarm_cluster_ids":alarm_cids,
                "facilities":scenario.get("facilities",[]),
                "pond_polygon_xy_m":scenario.get("pond_polygon_xy_m",[]),
                "pond_center_xy_m":scenario.get("pond_center_xy_m"),
                "station_boundary_xy_m":scenario.get("station_boundary_xy_m",[]),
                "station_boundaries_xy_m":scenario.get("station_boundaries_xy_m",[]),
                "terrain_provenance":scenario["terrain_provenance"],
                "assets":scenario["assets"],
                "roads":scenario["roads"],
                "stops":scenario["stops"],
                "depot":scenario["depot"],
                "plan":plan,
                "vertical_origin_m":datum,
                "pbr_textures":{
                    "terrain_albedo":terrain_pbr["albedo"].name,
                    "terrain_normal":terrain_pbr["normal"].name,
                    "terrain_roughness":terrain_pbr["roughness"].name,
                    "pv_panel_albedo":panel_pbr["albedo"].name,
                    "pv_panel_normal":panel_pbr["normal"].name,
                    "pv_panel_roughness":panel_pbr["roughness"].name,
                },
                "satellite_texture":{
                    "image_path":satellite_path.name,
                    "utm_bounds_m":[round(v,3) for v in frame.utm_bounds],
                    "width_source_m":frame.width_m,"height_source_m":frame.height_m,
                    "source":str(rasters["paths"]["satellite"]),"source_crs":frame.crs,
                    "resolution_m":[10.0,10.0],
                    "alignment_note":"Derived from single EPSG:32648 rasterio Affine Transform in unified East +X / North +Y / Up +Z local ENU; legacy GeoJSON retired."
                },
                "visualization_notes":[
                    "Continuous 4 m dune terrain mesh bicubic-resampled with explicit DEM pixel-center alignment and 100% +Z normals.",
                    "Terrain PBR blends Kubuqi wind-rippled desert sand and compacted gravel via the pixel-level Sentinel-2 dark-pixel mask.",
                    "South-facing 33 deg 2-row monocrystalline PV racks, combiner boxes, and 35 kV box transformers are anchored to actual DEM z(x,y).",
                    "Candidate cell boundaries remain tagged unverified_boundary; roads, stops, and trajectories are strategy D simulations."
                ]
            }
            input_path=out/"scene_input.json"
            _write(pilot,str(input_path))
            blender=args.blender
            if blender:
                blender_path=Path(blender)
                if not blender_path.is_file():
                    raise ValueError(f"Blender executable not found: {blender}")
                blender=str(blender_path)
            else:
                blender=_shutil.which("blender")
                if not blender and _os.name=="nt":
                    candidates=[Path(_os.environ.get("ProgramFiles","C:/Program Files"))/"Blender Foundation"/"Blender 5.3"/"blender.exe",
                                Path(_os.environ.get("ProgramFiles","C:/Program Files"))/"Blender Foundation"/"Blender 4.5"/"blender.exe"]
                    blender=next((str(path) for path in candidates if path.is_file()),None)
                if not blender:
                    raise ValueError("Blender was not found. Pass --blender <path-to-blender-executable>.")
            started_at=_os.path.getmtime(str(input_path))
            command=[blender,"--background","--factory-startup","--disable-autoexec",
                     "--python-exit-code","1","--python",str(source),"--",str(input_path),str(out)]
            completed=_subprocess.run(command,capture_output=True,text=True,encoding="utf-8",errors="replace")
            (out/"blender.log").write_text(completed.stdout+"\n"+completed.stderr,encoding="utf-8")
            expected=[out/"kubuqi_6array_inspection.blend",out/"kubuqi_6array_inspection.glb",
                      out/"m1_render_top.png",out/"m1_render_oblique.png",out/"m1_render_closeup.png",
                      out/"kubuqi_6array_preview.png",out/"kubuqi_3d_scene_preview.png",
                      out/"scene_manifest.json"]
            missing=[str(path.name) for path in expected if not path.is_file() or path.stat().st_size==0
                     or path.stat().st_mtime<started_at]
            if completed.returncode or missing:
                detail=f"Blender exit code {completed.returncode}"
                if missing:
                    detail+=f"; missing or empty outputs: {', '.join(missing)}"
                raise ValueError(f"Blender scene build failed ({detail}). See {out/'blender.log'}")
            from .airground.console import write_inspection_console
            write_inspection_console(out/"inspection_console.html",scenario,plan,
                                     satellite_path,out/"kubuqi_6array_preview.png",
                                     out/"kubuqi_3d_scene_preview.png",
                                     glb_path=out/"kubuqi_6array_inspection.glb")
            if not (out/"inspection_console.html").is_file():
                raise ValueError("Inspection console HTML was not created")
            manifest_path=out/"scene_manifest.json"
            manifest=_read(str(manifest_path))
            manifest["files"].extend(["inspection_console.html",satellite_path.name,
                                      "scenario.json","plan_D.json","comparison.json","replay.html"])
            manifest["console"]={
                "view":"Unified-ENU 2D bird-eye + Three.js 3D free-orbit + real-time 3D dual-spectrum (RGB / Simulated Thermal) onboard UAV camera wall",
                "camera_view":"Real-time Three.js WebGL perspective cameras bound to active UAV ENU (x,y,z,yaw) with -90/-60 pitch and RGB/SIMULATED THERMAL toggle.",
                "plan_id":plan["plan_id"],"sortie_count":len(plan.get("sorties",[])),
                "uav_camera_count":len({s.get("uav_id") for s in plan.get("sorties",[])})}
            _write(manifest,str(manifest_path))
            print(f"Blender scene, glTF, renders and inspection console written to {out}")
            return 0
        if args.command == "airground":
            from .airground import (build_scenario, compare_event_cases,
                                    compare_strategies, cost_drivers,
                                    replan_closed_loop, write_replay)
            out = Path(args.output_dir)
            out.mkdir(parents=True, exist_ok=True)
            scenario = build_scenario()
            comparison = compare_strategies(
                scenario, strategy=args.strategy,
                blocked_road_ids=tuple(args.blocked_road),
                unavailable_uavs=tuple(args.unavailable_uav),
                unavailable_vehicles=tuple(args.unavailable_vehicle),
                max_scan_age_days=args.max_scan_age_days)
            plans = comparison.pop("plans")
            _write(scenario, str(out / "scenario.json"))
            _write(comparison, str(out / "comparison.json"))
            for key, plan in plans.items():
                safe = key.replace("-", "_")
                _write(plan, str(out / f"plan_{safe}.json"))
            _write({key: cost_drivers(plan, scenario) for key, plan in plans.items()},
                   str(out / "cost_drivers.json"))
            _write({key: plan.get("events", []) for key, plan in plans.items()},
                   str(out / "events.json"))
            event_cases = compare_event_cases(scenario, strategy=args.strategy)
            event_cases.pop("plans", None)
            _write(event_cases, str(out / "event_cases.json"))
            rows = comparison["rows"]
            with (out / "comparison.csv").open("w", encoding="utf-8", newline="") as fh:
                writer = _csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            write_replay(str(out / "replay.html"), scenario, plans["D"])
            # Evidence rework: the first D sortie is rejected by review and reflown.
            if not plans["D"]["sorties"]:
                print(f"airground artifacts written to {out} (no D sortie to rework)")
                return 0
            first = plans["D"]["sorties"][0]
            rework = replan_closed_loop(scenario, plans["D"], {
                "type": "evidence_rejected", "timestamp_s": first["end_s"] + 1,
                "task_id": first["task_ids"][0]})
            _write(rework, str(out / "plan_D_evidence_rework.json"))
            write_replay(str(out / "replay_evidence_rework.html"), scenario, rework,
                         title="Air-ground replay: evidence rework (reviewer rejected first D sortie)")
            print(f"airground artifacts written to {out}")
            return 0
        output_path=getattr(args,"output",None)
        if args.command == "reference-image":
            from .environment.real_reference_environment import build_image_reference_environment,write_reference_outputs
            source=_read(args.polygons)
            scenario=build_image_reference_environment(source["arrays"],image_size_px=source["image_size_px"],
                metres_per_pixel=args.metres_per_pixel,pixel_origin=source.get("pixel_origin"),config=source.get("config"),
                station_id=source.get("station_id","KUBUQI-REFERENCE"))
            # Pillow is optional; when present, render a clearly synthetic mask/overlay from supplied vector corrections.
            try:
                from PIL import Image,ImageDraw
                w,h=map(int,source["image_size_px"]); mask=Image.new("L",(w,h),0); draw=ImageDraw.Draw(mask)
                for item in source["arrays"]:
                    draw.polygon([tuple(p) for p in item["outer"]],fill=255)
                    for hole in item.get("holes",[]): draw.polygon([tuple(p) for p in hole],fill=0)
                segmentation={"mask":__import__("numpy").array(mask),"polygons_px":source["arrays"],"image_shape":[h,w]}
            except ImportError: segmentation=None
            write_reference_outputs(scenario,segmentation,args.output_dir)
            result=scenario
        elif args.command=="process-image":
            from .environment.image_segmentation import process_satellite_image
            _,result=process_satellite_image(args.image,args.output_dir,threshold=args.threshold,min_area_px=args.min_area_px)
        elif args.command == "generate":
            config = _read(args.config) if args.config else {}
            if args.seed is not None: config["seed"] = args.seed
            result = generate_scenario(config)
        elif args.command in ("plan", "run"):
            scenario = _read(args.scenario)
            plan = Planner(scenario, args.strategy).plan()
            if args.command == "plan": result = plan
            else: result = {"scenario": scenario, "plan": plan, "simulation": simulate(scenario, plan)}
        elif args.command in ("simulate","benchmark","optimize-fleet","replan","optimize-joint"):
            if args.command == "simulate": result = simulate(_read(args.scenario), _read(args.plan))
            elif args.command == "benchmark": result = benchmark(_read(args.config) if args.config else None)
            elif args.command == "optimize-fleet": result = optimize_fleet(_read(args.scenario),[int(x) for x in args.counts.split(",")],args.strategy)
            elif args.command == "replan": result = replan(_read(args.scenario),_read(args.plan),_read(args.event),args.strategy)
            else:
                from .core import optimize_joint
                result=optimize_joint(_read(args.scenario),max_iterations=args.max_iterations)
        else:
            parser.error(f"unsupported command: {args.command}")
        _write(result, args.output)
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"pv_inspection_sim: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
