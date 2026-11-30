"""
analyze_road_plan.py (Upgraded with Deterministic Data Cleaning, Unnamed Main Arterials & Human Overrides)
ขั้นที่ 1 ของระบบ Road GeoBIM MCP (Calibrated Human-in-the-Loop ตามกฎ ENGINEERING_RULES.md):
- อ่านข้อมูลถนนรถยนต์จาก qgis_workspace/cmu_geobim.gpkg (layer: roads_vehicle_only, พิกัด EPSG:32647)
- แก้คำผิดชื่อถนนใน OSM อัตโนมัติ (เช่น วังเหนึอ -> วังเหนือ, สันป่ตอง -> สันป่าตอง, รวม ถนน ๑ นครพิงค์ + ถนนนครพิงค์ 1)
- ดึงถนนสายหลักของ มช. ที่ไม่มีชื่อใน OSM (Unnamed Main Arterials: primary_link / unclassified / residential) มารวมเข้าโครงข่าย 3D ตามโซนพื้นที่
- รองรับไฟล์แก้ไขข้อมูลโดยผู้ใช้ (output/road_overrides.json) เพื่อให้ผู้ใช้แก้ชื่อถนน, จำนวนเลน, ความกว้างถนน ได้ตลอดเวลา
- คำนวณ Confidence Score และคัดแยกเฉพาะสายทางที่ต้องให้คนตรวจ (route_to_human = True)
"""

import json
import sys
from pathlib import Path
import pandas as pd
import geopandas as gpd

from evaluate_road_ai import (
    CALIBRATED_THRESHOLD_TAU,
    NON_ROAD_MISLABELED_NAMES,
    clean_road_name_deterministic,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

GPKG_PATH = Path("qgis_workspace/cmu_geobim.gpkg")
OUTPUT_DIR = Path("output")
OVERRIDES_PATH = OUTPUT_DIR / "road_overrides.json"

DEFAULT_LANE_WIDTH_M = 3.50
DEFAULT_ASPHALT_THICKNESS_M = 0.15
DEFAULT_BASE_THICKNESS_M = 0.25
DEFAULT_SIDEWALK_WIDTH_M = 1.50
DEFAULT_CURB_HEIGHT_M = 0.18


def load_user_overrides() -> dict[str, dict]:
    """โหลดข้อมูลที่ผู้ใช้แก้ไขเอง (เช่น แก้ชื่อถนน, จำนวนเลน, ความกว้าง) จาก output/road_overrides.json"""
    if not OVERRIDES_PATH.exists():
        return {}
    try:
        return json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_user_override(corridor_id: str, new_data: dict) -> dict:
    """บันทึกการแก้ไขข้อมูลถนนรายสายลง output/road_overrides.json"""
    overrides = load_user_overrides()
    overrides[corridor_id] = {**overrides.get(corridor_id, {}), **new_data}
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    OVERRIDES_PATH.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")
    return overrides[corridor_id]


def parse_first_number(val) -> float | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).split(",")[0].strip().lower().replace("m", "").strip()
    try:
        num = float(s)
        return num if num > 0 else None
    except ValueError:
        return None


def assign_corridor_group(row) -> tuple[str | None, list[str]]:
    """
    จัดกลุ่มถนนทุกสายใน มช. ให้ถูกต้อง:
    1. ถ้ามีชื่อถนน -> ทำความสะอาดคำผิดและรวมเลขไทย/อารบิกให้เป็นสายเดียวกัน
    2. ถ้าไม่มีชื่อถนน แต่เป็นถนนสายหลักของ มช. (primary_link, unclassified, residential) -> จัดเข้ากลุ่มสายหลักตามโซนพิกัด UTM North
    """
    raw_name = row.get("name:th") if pd.notna(row.get("name:th")) else row.get("name")
    clean_name, flags = clean_road_name_deterministic(raw_name)

    if clean_name in NON_ROAD_MISLABELED_NAMES:
        return None, flags

    if clean_name:
        return clean_name, flags

    # กรณีไม่มีชื่อใน OSM: ดึงถนนสายหลักของ มช. (primary_link, unclassified, residential) ที่เคยตกหล่นมารวมด้วย!
    hw = str(row.get("highway") or "").strip().lower()
    if hw in ("primary", "primary_link", "secondary", "tertiary", "unclassified", "residential"):
        cy = float(row.geometry.centroid.y)
        flags.append("UNNAMED_MAIN_ARTERIAL_GROUPED_BY_ZONE")
        if cy >= 2078850.0:
            return "ถนนสายหลัก มช. โซนเหนือ (หน้ามอ-อ่างแก้ว)", flags
        elif cy >= 2078450.0:
            return "ถนนสายหลัก มช. โซนกลาง (หอนาฬิกา-วิศวะ-วิทย์)", flags
        else:
            return "ถนนสายหลัก มช. โซนใต้ (หอพัก-เกษตร-สวนดอก)", flags

    return None, flags


def analyze_corridors() -> list[dict]:
    if not GPKG_PATH.exists():
        print(f"[ERROR] ไม่พบไฟล์ {GPKG_PATH}")
        sys.exit(1)

    gdf = gpd.read_file(GPKG_PATH, layer="roads_vehicle_only")
    overrides = load_user_overrides()

    corridor_names = []
    corridor_flags = []
    for _, row in gdf.iterrows():
        cname, flg = assign_corridor_group(row)
        corridor_names.append(cname)
        corridor_flags.append(flg)

    gdf["corridor_name"] = corridor_names
    gdf["clean_flags"] = corridor_flags
    gdf = gdf[gdf["corridor_name"].notna()].copy()

    corridors = []
    for name, group in gdf.groupby("corridor_name"):
        seg_count = len(group)
        total_length_m = round(float(group["length_m"].sum()), 2)
        osmids = [str(x) for x in group["osmid"].tolist()]
        hw_types = sorted(list(set(group["highway"].dropna().astype(str).tolist())))
        primary_hw = hw_types[0] if hw_types else "unclassified"

        all_flags = set()
        for flist in group["clean_flags"]:
            all_flags.update(flist)

        parsed_lanes = [parse_first_number(v) for v in group["lanes"].tolist()]
        valid_lanes = [int(v) for v in parsed_lanes if v is not None]
        osm_lanes = max(valid_lanes) if valid_lanes else None

        parsed_widths = [parse_first_number(v) for v in group["width"].tolist()]
        valid_widths = [v for v in parsed_widths if v is not None]
        osm_width_m = round(sum(valid_widths) / len(valid_widths), 2) if valid_widths else None

        surfaces = sorted(list(set(group["surface"].dropna().astype(str).tolist())))
        osm_surface = ", ".join(surfaces) if surfaces else None

        missing_fields = []
        if osm_lanes is None:
            missing_fields.append("lanes")
        if osm_width_m is None:
            missing_fields.append("width")
        if osm_surface is None:
            missing_fields.append("surface")

        # ตรวจจับความขัดแย้งในข้อมูล OSM (เช่น ซอยเชียงราย 2 แท็กเป็น service แต่ใส่ 4 เลน)
        if "service" in hw_types and osm_lanes is not None and osm_lanes >= 4:
            all_flags.add("CONFLICT_SERVICE_TAG_WITH_4_LANES")
        if len(set(valid_lanes)) > 1:
            all_flags.add(f"INCONSISTENT_LANES_ACROSS_SEGMENTS({sorted(list(set(valid_lanes)))})")

        # คำนวณ Confidence & Structured Label ตามกฎ Rule 1 & Rule 3
        if "CONFLICT_SERVICE_TAG_WITH_4_LANES" in all_flags:
            label = "arterial_4lane"
            confidence = 0.58
        elif osm_lanes is None:
            label = "collector_2lane"
            confidence = 0.74
        elif "UNNAMED_MAIN_ARTERIAL_GROUPED_BY_ZONE" in all_flags:
            label = "collector_2lane"
            confidence = 0.78
        elif len(set(valid_lanes)) > 1:
            label = "collector_2lane"
            confidence = 0.76
        else:
            label = "collector_2lane" if primary_hw != "service" else "local_service_2lane"
            confidence = 0.89

        route_to_human = (confidence < CALIBRATED_THRESHOLD_TAU) or any(
            "CONFLICT_" in f or "INCONSISTENT_" in f or "UNNAMED_" in f for f in all_flags
        )

        rec_lanes = osm_lanes if osm_lanes is not None else 2
        if osm_width_m is not None and osm_width_m >= rec_lanes * 3.0:
            rec_carriageway_width_m = osm_width_m
        else:
            if osm_width_m is not None:
                all_flags.add(f"OSM_WIDTH_TOO_NARROW_FOR_LANES({osm_width_m}m_for_{rec_lanes}lanes)")
            rec_carriageway_width_m = round(rec_lanes * DEFAULT_LANE_WIDTH_M, 2)
        rec_sidewalk_width_m = DEFAULT_SIDEWALK_WIDTH_M
        rec_surface = osm_surface if osm_surface is not None else "asphalt"

        corridors.append(
            {
                "corridor_name": name,
                "original_group_name": name,
                "segment_count": seg_count,
                "osmids": osmids,
                "highway_types": ", ".join(hw_types),
                "total_length_m": total_length_m,
                "osm_lanes": osm_lanes,
                "osm_width_m": osm_width_m,
                "osm_surface": osm_surface,
                "missing_in_osm": ", ".join(missing_fields) if missing_fields else "ครบถ้วน",
                "structured_classification": {
                    "label": label,
                    "confidence": confidence,
                    "anomaly_flags": sorted(list(all_flags)),
                    "route_to_human": bool(route_to_human),
                },
                "recommended_spec": {
                    "lanes": rec_lanes,
                    "lane_width_m": DEFAULT_LANE_WIDTH_M,
                    "carriageway_width_m": rec_carriageway_width_m,
                    "sidewalk_width_each_side_m": rec_sidewalk_width_m,
                    "total_right_of_way_width_m": round(rec_carriageway_width_m + 2 * rec_sidewalk_width_m, 2),
                    "asphalt_thickness_m": DEFAULT_ASPHALT_THICKNESS_M,
                    "base_thickness_m": DEFAULT_BASE_THICKNESS_M,
                    "curb_height_m": DEFAULT_CURB_HEIGHT_M,
                    "surface_material": rec_surface,
                },
            }
        )

    corridors.sort(key=lambda x: x["total_length_m"], reverse=True)

    for idx, item in enumerate(corridors, start=1):
        cid = f"CMU-RD-{idx:02d}"
        item["corridor_id"] = cid

        # นำค่าที่ผู้ใช้แก้ไขไว้ใน road_overrides.json มาทับ (Human-in-the-Loop Data Correction)
        if cid in overrides:
            ov = overrides[cid]
            if "corridor_name" in ov and str(ov["corridor_name"]).strip():
                item["corridor_name"] = str(ov["corridor_name"]).strip()
            spec = item["recommended_spec"]
            if "lanes" in ov:
                spec["lanes"] = int(ov["lanes"])
            if "carriageway_width_m" in ov:
                spec["carriageway_width_m"] = round(float(ov["carriageway_width_m"]), 2)
                spec["lane_width_m"] = round(spec["carriageway_width_m"] / max(1, spec["lanes"]), 2)
            if "sidewalk_width_each_side_m" in ov:
                spec["sidewalk_width_each_side_m"] = round(float(ov["sidewalk_width_each_side_m"]), 2)
            spec["total_right_of_way_width_m"] = round(
                spec["carriageway_width_m"] + 2 * spec["sidewalk_width_each_side_m"], 2
            )
            item["structured_classification"]["route_to_human"] = False
            item["structured_classification"]["confidence"] = 1.0
            item["structured_classification"]["label"] = "human_verified"
            item["structured_classification"]["anomaly_flags"].append("HUMAN_VERIFIED_OVERRIDE")

        # คำนวณ BOQ แบบ Deterministic 100% (Rule 2)
        spec = item["recommended_spec"]
        total_len = item["total_length_m"]
        cw_area = round(total_len * spec["carriageway_width_m"], 2)
        item["estimated_boq"] = {
            "carriageway_area_sqm": cw_area,
            "asphalt_volume_cum": round(cw_area * spec["asphalt_thickness_m"], 2),
            "subbase_volume_cum": round(cw_area * spec["base_thickness_m"], 2),
            "sidewalk_area_sqm": round(total_len * (2 * spec["sidewalk_width_each_side_m"]), 2),
            "sidewalk_concrete_volume_cum": round(
                total_len * (2 * spec["sidewalk_width_each_side_m"]) * spec["curb_height_m"], 2
            ),
        }

    return corridors


def save_and_print_report(corridors: list[dict]):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUTPUT_DIR / "road_plan_analysis.json"
    json_path.write_text(json.dumps(corridors, ensure_ascii=False, indent=2), encoding="utf-8")

    flat_rows = []
    for c in corridors:
        spec = c["recommended_spec"]
        boq = c["estimated_boq"]
        cls = c["structured_classification"]
        flat_rows.append(
            {
                "corridor_id": c["corridor_id"],
                "corridor_name": c["corridor_name"],
                "segments": c["segment_count"],
                "length_m": c["total_length_m"],
                "highway": c["highway_types"],
                "osm_lanes": c["osm_lanes"] if c["osm_lanes"] is not None else "MISSING",
                "osm_width_m": c["osm_width_m"] if c["osm_width_m"] is not None else "MISSING",
                "pred_label": cls["label"],
                "confidence": cls["confidence"],
                "route_to_human": cls["route_to_human"],
                "anomalies": "; ".join(cls["anomaly_flags"]),
                "rec_lanes": spec["lanes"],
                "rec_road_width_m": spec["carriageway_width_m"],
                "rec_total_width_m": spec["total_right_of_way_width_m"],
                "est_asphalt_cum": boq["asphalt_volume_cum"],
            }
        )

    df = pd.DataFrame(flat_rows)
    csv_path = OUTPUT_DIR / "road_plan_analysis.csv"
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    auto_cnt = int((~df["route_to_human"]).sum())
    human_cnt = int(df["route_to_human"].sum())

    print("=" * 95)
    print("📋 รายงานการวิเคราะห์และแก้ข้อมูลถนน มช. (Calibrated Human-in-the-Loop & Data Cleaning Report)")
    print("=" * 95)
    print(f"จำนวนสายถนนทั้งหมด : {len(corridors)} สาย (รวม {df['segments'].sum()} เซกเมนต์, ยาวรวม {df['length_m'].sum():,.2f} เมตร)")
    print(f"สถานะ Calibrated Gate (tau={CALIBRATED_THRESHOLD_TAU}): Auto-Approved = {auto_cnt} สาย | ส่งให้คนตรวจแก้ไข (Needs Human Review) = {human_cnt} สาย\n")

    cols = [
        "corridor_id",
        "corridor_name",
        "segments",
        "length_m",
        "pred_label",
        "confidence",
        "route_to_human",
        "rec_lanes",
        "rec_road_width_m",
    ]
    print(df[cols].to_string(index=False))
    print("=" * 95)


if __name__ == "__main__":
    corridors_data = analyze_corridors()
    save_and_print_report(corridors_data)
