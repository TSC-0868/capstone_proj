"""
analyze_road_plan.py
ขั้นที่ 1 ของระบบ Road GeoBIM MCP (Human-in-the-Loop):
"ศึกษาและวิเคราะห์แบบถนนก่อนปั้นโมเดล 3D"
- อ่านข้อมูลถนนจาก qgis_workspace/cmu_geobim.gpkg (พิกัด EPSG:32647)
- จัดกลุ่มตามสายถนนที่มีชื่อ (Road Corridors)
- ตรวจสอบข้อมูลที่ขาดหายไป (เช่น width, lanes, surface)
- คำนวณสเปกหน้าตัดถนน 3D มาตรฐานที่แนะนำ (Recommended Cross-Section) + ประมาณการปริมาณวัสดุ (Pre-BOQ)
- บันทึกรายงาน output/road_plan_analysis.json และ .csv เพื่อใช้ขออนุมัติจากผู้ใช้ก่อนสั่งปั้นโมเดล 3D
"""

import json
import sys
from pathlib import Path
import pandas as pd
import geopandas as gpd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

GPKG_PATH = Path("qgis_workspace/cmu_geobim.gpkg")
OUTPUT_DIR = Path("output")

# ค่ามาตรฐานวิศวกรรมทางสำหรับแนะนำกรณีข้อมูล OSM ไม่มีระบุ
DEFAULT_LANE_WIDTH_M = 3.50       # ความกว้างช่องจราจรมาตรฐาน (เมตร/เลน)
DEFAULT_LANES_BY_HW = {
    "primary": 4,
    "secondary": 2,
    "tertiary": 2,
    "unclassified": 2,
    "residential": 2,
    "service": 2,
}
DEFAULT_ASPHALT_THICKNESS_M = 0.15  # ความหนาชั้นผิวทางแอสฟัลต์ (เมตร)
DEFAULT_BASE_THICKNESS_M = 0.25     # ความหนาชั้นพื้นทางหินคลุก (เมตร)
DEFAULT_SIDEWALK_WIDTH_M = 1.50     # ความกว้างทางเท้าแต่ละฝั่ง (เมตร)
DEFAULT_CURB_HEIGHT_M = 0.18        # ความสูงทางเท้า/ขอบคันหิน (เมตร)


def parse_first_number(val) -> float | None:
    """แปลงค่าตัวเลขจาก string ของ OSM เช่น '2', '3.5 m' ให้เป็น float"""
    if val is None or pd.isna(val):
        return None
    s = str(val).split(",")[0].strip().lower().replace("m", "").strip()
    try:
        num = float(s)
        return num if num > 0 else None
    except ValueError:
        return None


def analyze_corridors() -> list[dict]:
    """อ่านเลเยอร์ถนนที่มีชื่อจาก GeoPackage และวิเคราะห์สเปกเพื่อเตรียมขออนุมัติสร้าง 3D"""
    if not GPKG_PATH.exists():
        print(f"[ERROR] ไม่พบไฟล์ {GPKG_PATH} กรุณารัน qgis_workspace/build_qgis_workspace.py ก่อน")
        sys.exit(1)

    gdf = gpd.read_file(GPKG_PATH, layer="roads_named_main")
    if gdf.empty:
        print("[ERROR] ไม่พบข้อมูลในเลเยอร์ roads_named_main")
        sys.exit(1)

    # ใช้ชื่อภาษาไทยเป็นหลัก ถ้าไม่มีให้ใช้ name
    gdf["corridor_name"] = gdf["name:th"].fillna(gdf["name"]).astype(str).str.strip()

    # ตัดเส้นสั้นๆ ที่เป็นแค่ป้ายทางเข้าออก/ทางเดินเท้า
    ignore_names = {"ทางเข้าออก", "ทางเดินเท้า", "Tad Chompoo Walk and Run"}
    gdf = gdf[~gdf["corridor_name"].isin(ignore_names)].copy()

    corridors = []
    for name, group in gdf.groupby("corridor_name"):
        seg_count = len(group)
        total_length_m = round(float(group["length_m"].sum()), 2)
        osmids = [str(x) for x in group["osmid"].tolist()]
        hw_types = sorted(list(set(group["highway"].dropna().astype(str).tolist())))
        primary_hw = hw_types[0] if hw_types else "unclassified"

        # ตรวจสอบค่า lanes จาก OSM
        parsed_lanes = [parse_first_number(v) for v in group["lanes"].tolist()]
        valid_lanes = [int(v) for v in parsed_lanes if v is not None]
        osm_lanes = max(valid_lanes) if valid_lanes else None

        # ตรวจสอบค่า width จาก OSM
        parsed_widths = [parse_first_number(v) for v in group["width"].tolist()]
        valid_widths = [v for v in parsed_widths if v is not None]
        osm_width_m = round(sum(valid_widths) / len(valid_widths), 2) if valid_widths else None

        # ตรวจสอบค่า surface จาก OSM
        surfaces = sorted(list(set(group["surface"].dropna().astype(str).tolist())))
        osm_surface = ", ".join(surfaces) if surfaces else None

        # ระบุรายการข้อมูลที่ขาดใน OSM (Missing Fields)
        missing_fields = []
        if osm_lanes is None:
            missing_fields.append("lanes")
        if osm_width_m is None:
            missing_fields.append("width")
        if osm_surface is None:
            missing_fields.append("surface")

        # คำนวณสเปกแนะนำสำหรับปั้นโมเดล 3D GeoBIM
        rec_lanes = osm_lanes if osm_lanes is not None else DEFAULT_LANES_BY_HW.get(primary_hw, 2)
        rec_carriageway_width_m = (
            osm_width_m if osm_width_m is not None else round(rec_lanes * DEFAULT_LANE_WIDTH_M, 2)
        )
        rec_sidewalk_width_m = DEFAULT_SIDEWALK_WIDTH_M
        rec_total_row_width_m = round(rec_carriageway_width_m + (2 * rec_sidewalk_width_m), 2)
        rec_surface = osm_surface if osm_surface is not None else "asphalt"

        # คำนวณปริมาณงานและวัสดุเบื้องต้น (Pre-Modeling BOQ Estimation)
        carriageway_area_sqm = round(total_length_m * rec_carriageway_width_m, 2)
        asphalt_vol_cum = round(carriageway_area_sqm * DEFAULT_ASPHALT_THICKNESS_M, 2)
        base_vol_cum = round(carriageway_area_sqm * DEFAULT_BASE_THICKNESS_M, 2)
        sidewalk_area_sqm = round(total_length_m * (2 * rec_sidewalk_width_m), 2)
        sidewalk_concrete_vol_cum = round(sidewalk_area_sqm * DEFAULT_CURB_HEIGHT_M, 2)

        corridors.append(
            {
                "corridor_name": name,
                "segment_count": seg_count,
                "osmids": osmids,
                "highway_types": ", ".join(hw_types),
                "total_length_m": total_length_m,
                "osm_lanes": osm_lanes,
                "osm_width_m": osm_width_m,
                "osm_surface": osm_surface,
                "missing_in_osm": ", ".join(missing_fields) if missing_fields else "ครบถ้วน",
                "recommended_spec": {
                    "lanes": rec_lanes,
                    "lane_width_m": DEFAULT_LANE_WIDTH_M,
                    "carriageway_width_m": rec_carriageway_width_m,
                    "sidewalk_width_each_side_m": rec_sidewalk_width_m,
                    "total_right_of_way_width_m": rec_total_row_width_m,
                    "asphalt_thickness_m": DEFAULT_ASPHALT_THICKNESS_M,
                    "base_thickness_m": DEFAULT_BASE_THICKNESS_M,
                    "curb_height_m": DEFAULT_CURB_HEIGHT_M,
                    "surface_material": rec_surface,
                },
                "estimated_boq": {
                    "carriageway_area_sqm": carriageway_area_sqm,
                    "asphalt_volume_cum": asphalt_vol_cum,
                    "subbase_volume_cum": base_vol_cum,
                    "sidewalk_area_sqm": sidewalk_area_sqm,
                    "sidewalk_concrete_volume_cum": sidewalk_concrete_vol_cum,
                },
            }
        )

    # เรียงลำดับจากถนนที่ยาวที่สุดลงมา
    corridors.sort(key=lambda x: x["total_length_m"], reverse=True)
    for idx, item in enumerate(corridors, start=1):
        item["corridor_id"] = f"CMU-RD-{idx:02d}"

    return corridors


def save_and_print_report(corridors: list[dict]):
    """บันทึกรายงาน JSON/CSV และแสดงตารางสรุปเพื่อถามยืนยันจากผู้ใช้ (Human-in-the-Loop)"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    json_path = OUTPUT_DIR / "road_plan_analysis.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(corridors, f, ensure_ascii=False, indent=2)

    flat_rows = []
    for c in corridors:
        spec = c["recommended_spec"]
        boq = c["estimated_boq"]
        flat_rows.append(
            {
                "corridor_id": c["corridor_id"],
                "corridor_name": c["corridor_name"],
                "segments": c["segment_count"],
                "length_m": c["total_length_m"],
                "highway": c["highway_types"],
                "osm_lanes": c["osm_lanes"] if c["osm_lanes"] is not None else "MISSING",
                "osm_width_m": c["osm_width_m"] if c["osm_width_m"] is not None else "MISSING",
                "missing_in_osm": c["missing_in_osm"],
                "rec_lanes": spec["lanes"],
                "rec_road_width_m": spec["carriageway_width_m"],
                "rec_sidewalk_m": f"2 x {spec['sidewalk_width_each_side_m']}",
                "rec_total_width_m": spec["total_right_of_way_width_m"],
                "est_asphalt_sqm": boq["carriageway_area_sqm"],
                "est_asphalt_cum": boq["asphalt_volume_cum"],
                "est_sidewalk_cum": boq["sidewalk_concrete_volume_cum"],
            }
        )

    df = pd.DataFrame(flat_rows)
    csv_path = OUTPUT_DIR / "road_plan_analysis.csv"
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    print("=" * 85)
    print("📋 รายงานการศึกษาแบบถนน มช. ก่อนปั้นโมเดล 3D (MCP Pre-Modeling Analysis Report)")
    print("=" * 85)
    print(f"แหล่งข้อมูลพิกัด : {GPKG_PATH} (CRS: EPSG:32647 - WGS84 / UTM Zone 47N)")
    print(f"จำนวนสายถนนหลัก : {len(corridors)} สาย (รวม {df['segments'].sum()} เซกเมนต์, ยาวรวม {df['length_m'].sum():,.2f} เมตร)\n")

    display_cols = [
        "corridor_id",
        "corridor_name",
        "segments",
        "length_m",
        "osm_lanes",
        "osm_width_m",
        "rec_lanes",
        "rec_road_width_m",
        "rec_total_width_m",
        "est_asphalt_cum",
    ]
    print(df[display_cols].to_string(index=False))
    print("\n" + "-" * 85)
    print(f"[+] บันทึกรายงาน JSON : {json_path}")
    print(f"[+] บันทึกตาราง CSV   : {csv_path}")
    print("-" * 85)
    print("⚠️ สถานะ: [WAITING FOR HUMAN APPROVAL] — ห้ามสร้างโมเดล 3D จนกว่าผู้ใช้จะยืนยันสเปก")
    print("=" * 85)


if __name__ == "__main__":
    corridors_data = analyze_corridors()
    save_and_print_report(corridors_data)
