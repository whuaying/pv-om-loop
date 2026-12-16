"""Optional OpenCV segmentation for user-provided georeferenced imagery."""
from __future__ import annotations


def segment_dark_pv(image_path: str, *, threshold: int = 90, min_area_px: int = 100):
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("image segmentation requires optional dependencies opencv-python and numpy") from exc
    image=cv2.imread(str(image_path),cv2.IMREAD_COLOR)
    if image is None: raise ValueError(f"could not read image: {image_path}")
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
    value=hsv[:,:,2]
    saturation=hsv[:,:,1]
    # Candidate PV panels are typically darker and more chromatic than bright
    # roads/background. This is a tunable heuristic, not a trained classifier.
    dark=(value<int(threshold)).astype("uint8")*255
    chromatic=(saturation>15).astype("uint8")*255
    mask=cv2.bitwise_and(dark,chromatic)
    kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(3,3))
    mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel)
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel)
    count,labels,stats,_=cv2.connectedComponentsWithStats(mask,8)
    clean=np.zeros_like(mask)
    for i in range(1,count):
        if stats[i,cv2.CC_STAT_AREA]>=int(min_area_px): clean[labels==i]=255
    contours,hierarchy=cv2.findContours(clean,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
    polygons=[]
    if hierarchy is not None:
        for i,contour in enumerate(contours):
            if hierarchy[0][i][3] != -1: continue
            outer=cv2.approxPolyDP(contour,epsilon=1.5,closed=True).reshape(-1,2).tolist()
            holes=[]; child=hierarchy[0][i][2]
            while child!=-1:
                holes.append(cv2.approxPolyDP(contours[child],epsilon=1.5,closed=True).reshape(-1,2).tolist())
                child=hierarchy[0][child][0]
            if len(outer)>=3: polygons.append({"outer":outer,"holes":holes})
    road_candidate=cv2.bitwise_and((value>150).astype("uint8")*255,(saturation<90).astype("uint8")*255)
    return {"mask":clean,"road_candidate_mask":road_candidate,"image":image,"polygons_px":polygons,"image_shape":list(image.shape[:2]),
            "method":"HSV dark/chromatic candidate mask + morphology + connected components + contour simplification; bright low-saturation road candidate mask",
            "warning":"Unlabeled threshold segmentation is a candidate mask, not measured PV classification accuracy."}


def process_satellite_image(image_path: str, output_dir, *, threshold=90, min_area_px=100):
    """Run candidate extraction and write auditable masks/overlay/report."""
    from pathlib import Path
    import json
    import numpy as np
    from PIL import Image
    result=segment_dark_pv(image_path,threshold=threshold,min_area_px=min_area_px)
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    overlay=result["image"].copy()
    overlay[result["mask"]>0]=(0.45*overlay[result["mask"]>0]+0.55*np.array([255,180,0])).astype("uint8")
    cv2_contours,_=__import__("cv2").findContours(result["mask"],__import__("cv2").RETR_CCOMP,__import__("cv2").CHAIN_APPROX_SIMPLE)
    __import__("cv2").drawContours(overlay,cv2_contours,-1,(0,255,255),1)
    Image.fromarray(result["mask"]).save(out/"segmentation_mask.png")
    Image.fromarray(result["road_candidate_mask"]).save(out/"road_background_candidate_mask.png")
    Image.fromarray(__import__("cv2").cvtColor(overlay,__import__("cv2").COLOR_BGR2RGB)).save(out/"segmentation_overlay.png")
    (out/"array_polygons.json").write_text(json.dumps({"data_source":"user_provided_image_candidate_segmentation",
        "coordinate_system":"image_pixel_xy_origin_top_left","polygons_px":result["polygons_px"],
        "manual_corrections_supported":True},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    report={"input_image":str(image_path),"image_shape_px":result["image_shape"],"candidate_polygon_count":len(result["polygons_px"]),
        "method":result["method"],"threshold_value":threshold,"minimum_component_area_px":min_area_px,
        "road_mask_semantics":"bright low-saturation candidate; requires manual review",
        "warning":result["warning"],"data_source":"user_provided_image_candidate_segmentation"}
    (out/"image_processing_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result,report
