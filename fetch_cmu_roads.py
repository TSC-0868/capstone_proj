"""
fetch_cmu_roads.py
ดึงข้อมูลโครงข่ายถนนภายในมหาวิทยาลัยเชียงใหม่ (วิทยาเขตหลัก สุเทพ/สวนดอก) จาก OpenStreetMap
เพื่อใช้เป็นข้อมูลตั้งต้นสำหรับโปรเจกต์ GeoBIM ถนน
"""

import sys
from pathlib import Path
import pandas as pd
import geopandas as gpd
from shapely.geometry import box
import osmnx as ox
import folium

# ป้องกันปัญหาภาษาไทยแสดงผลเพี้ยนบน Windows Terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ==========================================
# ตั้งค่าพารามิเตอร์หลัก (แก้ไขง่าย)
# ==========================================
PLACE_QUERY = "Chiang Mai University, Chiang Mai, Thailand"

# Fallback Bounding Box รอบพิกัด (18.80, 98.95) กรณี geocode ไม่เจอหรือได้ polygon ไม่ตรง
# รูปแบบ: (min_lon / west, min_lat / south, max_lon / east, max_lat / north)
FALLBACK_BBOX = (98.9420, 18.7900, 98.9650, 18.8100)

OUTPUT_DIR = Path("output")

# รายชื่อ attribute ที่ต้องเก็บตามข้อกำหนด (ห้ามเดาหรือเติมค่าเองถ้าไม่มีใน OSM)
TARGET_ATTRIBUTES = [
    "osmid",
    "name",
    "name:th",
    "name:en",
    "highway",
    "lanes",
    "width",
    "oneway",
    "surface",
    "maxspeed",
    "lit",
    "sidewalk",
    "junction",
    "bridge",
    "tunnel",
]

# การจัดกลุ่มประเภทถนน (road_class)
VEHICLE_MAIN_TYPES = {"primary", "secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link"}
VEHICLE_LOCAL_TYPES = {"residential", "unclassified", "service", "living_street"}
NON_MOTOR_TYPES = {"footway", "cycleway", "pedestrian", "path", "track", "steps", "corridor"}


def get_campus_boundary() -> gpd.GeoDataFrame:
    """1. ดึงขอบเขต มช. ด้วย geocode_to_gdf พร้อมระบบ Fallback เป็น Bounding Box"""
    print(f"[1/7] กำลังค้นหาขอบเขตพื้นที่: '{PLACE_QUERY}' ...")
    use_fallback = False
    boundary_gdf = None

    try:
        gdf = ox.geocode_to_gdf(PLACE_QUERY)
        if gdf.empty:
            print("  [!] ไม่พบผลลัพธ์จาก geocode_to_gdf -> ใช้ Fallback Bounding Box แทน")
            use_fallback = True
        else:
            geom = gdf.geometry.iloc[0]
            centroid = geom.centroid
            # ตรวจสอบว่าเป็น Polygon/MultiPolygon และอยู่ในโซนเชียงใหม่ใกล้ (18.80, 98.95)
            in_chiang_mai = (18.70 <= centroid.y <= 18.90) and (98.85 <= centroid.x <= 99.05)
            is_polygon = geom.geom_type in ("Polygon", "MultiPolygon")

            if not is_polygon or not in_chiang_mai:
                print(
                    f"  [!] ผลลัพธ์ที่ได้ไม่ใช่ Polygon ที่ตรงพื้นที่ (type={geom.geom_type}, "
                    f"centroid=({centroid.y:.4f}, {centroid.x:.4f})) -> ใช้ Fallback Bounding Box แทน"
                )
                use_fallback = True
            else:
                boundary_gdf = gdf[["geometry"]].copy()
                boundary_gdf["name"] = PLACE_QUERY
                boundary_gdf["source"] = "osm_geocode"
                boundary_gdf = boundary_gdf.to_crs(epsg=4326)
                print(
                    f"  [+] ได้ขอบเขต Polygon จาก OSM สำเร็จ "
                    f"(Centroid: {centroid.y:.5f}, {centroid.x:.5f})"
                )
    except Exception as exc:
        print(f"  [!] เกิดข้อผิดพลาดในการดึงขอบเขต ({exc}) -> ใช้ Fallback Bounding Box แทน")
        use_fallback = True

    if use_fallback or boundary_gdf is None:
        west, south, east, north = FALLBACK_BBOX
        bbox_geom = box(west, south, east, north)
        boundary_gdf = gpd.GeoDataFrame(
            [{"name": "Chiang Mai University (Fallback BBox)", "source": "fallback_bbox", "geometry": bbox_geom}],
            crs="EPSG:4326",
        )
        print(f"  [+] สร้างขอบเขตจาก FALLBACK_BBOX: {FALLBACK_BBOX}")

    # บันทึกไฟล์ campus_boundary.geojson ทั้งใน output/ และโฟลเดอร์หลัก
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    boundary_out_path = OUTPUT_DIR / "campus_boundary.geojson"
    boundary_root_path = Path("campus_boundary.geojson")
    boundary_gdf.to_file(boundary_out_path, driver="GeoJSON")
    boundary_gdf.to_file(boundary_root_path, driver="GeoJSON")
    print(f"  [+] บันทึกขอบเขตพื้นที่ไว้ที่: {boundary_out_path} และ {boundary_root_path}")
    return boundary_gdf


def normalize_value(val):
    """แปลงค่า list/tuple จาก OSM ให้เป็นข้อความคั่นด้วยคอมมา และคงค่าว่างเป็น None"""
    if isinstance(val, (list, tuple, set)):
        cleaned = [str(v).strip() for v in val if v is not None and str(v).strip() != ""]
        return ", ".join(cleaned) if cleaned else None
    if pd.isna(val):
        return None
    if isinstance(val, str) and val.strip() == "":
        return None
    return val


def classify_road(highway_val: str) -> str:
    """4. แบ่งกลุ่มถนนเป็น road_class ตามประเภท highway"""
    if not highway_val:
        return "other"
    # กรณีมีหลายค่าคั่นด้วยคอมมา ให้เช็กค่าแรกเป็นหลัก
    primary_hw = str(highway_val).split(",")[0].strip().lower()
    if primary_hw in VEHICLE_MAIN_TYPES:
        return "vehicle_main"
    if primary_hw in VEHICLE_LOCAL_TYPES:
        return "vehicle_local"
    if primary_hw in NON_MOTOR_TYPES:
        return "non_motor"
    return "other"


def fetch_roads(boundary_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """2. ดึงข้อมูลถนนทั้งหมดภายใน Polygon โดยไม่ตัดชนิดใดทิ้ง"""
    print("[2/7] กำลังดึงข้อมูลโครงข่ายถนน (highway=*) จาก OpenStreetMap ...", flush=True)
    polygon = boundary_gdf.geometry.union_all()

    # รายชื่อ Overpass API endpoints สำหรับสลับใช้งานอัตโนมัติกรณีเซิร์ฟเวอร์หลักคิวเต็ม
    overpass_endpoints = [
        "https://overpass.kumi.systems/api",
        "https://lz4.overpass-api.de/api",
        "https://z.overpass-api.de/api",
        "https://overpass-api.de/api",
    ]

    ox.settings.requests_timeout = 30
    ox.settings.overpass_rate_limit = False

    raw_gdf = None
    last_exc = None
    for endpoint in overpass_endpoints:
        try:
            ox.settings.overpass_url = endpoint
            print(f"  -> เชื่อมต่อ Overpass API ({endpoint}) ...", flush=True)
            # ดึง highway ทุกชนิดในขอบเขต แล้วค่อยคัดกรองเฉพาะเส้น (LineString / MultiLineString)
            raw_gdf = ox.features_from_polygon(polygon, tags={"highway": True})
            break
        except Exception as exc:
            print(f"  [!] ดึงจาก {endpoint} ไม่สำเร็จ ({exc}) -> ลองเซิร์ฟเวอร์ถัดไป...", flush=True)
            last_exc = exc

    if raw_gdf is None:
        print("\n[ERROR] ไม่สามารถดึงข้อมูลถนนจาก OpenStreetMap ได้")
        print("สาเหตุที่เป็นไปได้: อินเทอร์เน็ตขัดข้อง หรือเซิร์ฟเวอร์ Overpass API ไม่ตอบสนอง")
        print(f"รายละเอียดทางเทคนิค: {last_exc}")
        sys.exit(1)

    if raw_gdf.empty:
        print("[ERROR] ไม่พบข้อมูลถนนภายในขอบเขตที่กำหนด")
        sys.exit(1)

    # รีเซ็ต index เพื่อดึง osmid (รองรับทั้ง OSMnx 1.x ที่ใช้ osmid และ 2.x ที่ใช้ id)
    gdf = raw_gdf.reset_index()
    if "osmid" not in gdf.columns:
        if "id" in gdf.columns:
            gdf["osmid"] = gdf["id"]
        else:
            gdf["osmid"] = gdf.index

    # เก็บเฉพาะ Geometry ประเภทเส้น (ถนน/ทางเดิน) ไม่เอาจุด (เช่น ป้ายรถเมล์/ไฟแดง)
    line_mask = gdf.geometry.geom_type.isin(["LineString", "MultiLineString"])
    gdf = gdf[line_mask].copy()

    print(f"  [+] ดึงข้อมูลเส้นทางสำเร็จทั้งหมด {len(gdf):,} เซกเมนต์")
    return gdf


def clean_and_process_roads(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """3-5. คัดกรอง Attribute, แบ่งกลุ่ม road_class และคำนวณระยะทางใน EPSG:32647"""
    print("[3/7] กำลังจัดระเบียบ Attribute และจัดกลุ่ม road_class ...")

    # สร้างคอลัมน์ที่ไม่มีให้เป็นค่าว่าง (None) โดยห้ามเดาหรือเติมค่าเอง
    for col in TARGET_ATTRIBUTES:
        if col not in gdf.columns:
            gdf[col] = None
        else:
            gdf[col] = gdf[col].apply(normalize_value)

    # บังคับให้ osmid เป็น string/int ที่สะอาด
    gdf["osmid"] = gdf["osmid"].apply(lambda x: str(x) if x is not None else None)

    # จัดกลุ่ม road_class
    gdf["road_class"] = gdf["highway"].apply(classify_road)

    # จัดเรียงคอลัมน์เฉพาะที่ต้องการ + geometry
    keep_cols = TARGET_ATTRIBUTES + ["road_class", "geometry"]
    gdf_clean = gdf[keep_cols].copy()

    # 5. แปลงระบบพิกัด EPSG:4326 และ EPSG:32647 (UTM Zone 47N) เพื่อคำนวณความยาวเป็นเมตร
    print("[4/7] กำลังแปลงระบบพิกัด (EPSG:4326 <-> EPSG:32647) และคำนวณความยาว (length_m) ...")
    gdf_4326 = gdf_clean.to_crs(epsg=4326)
    gdf_32647 = gdf_4326.to_crs(epsg=32647)

    # คำนวณความยาวเป็นเมตรจาก UTM Zone 47N
    lengths_m = gdf_32647.geometry.length.round(2)
    gdf_32647["length_m"] = lengths_m
    gdf_4326["length_m"] = lengths_m

    # จัดลำดับคอลัมน์ให้ geometry อยู่ท้ายสุด
    ordered_cols = TARGET_ATTRIBUTES + ["road_class", "length_m", "geometry"]
    gdf_4326 = gdf_4326[ordered_cols]
    gdf_32647 = gdf_32647[ordered_cols]

    return gdf_4326, gdf_32647


def export_datasets(gdf_4326: gpd.GeoDataFrame, gdf_32647: gpd.GeoDataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """6. ส่งออกไฟล์ GeoJSON และตารางสรุป CSV ลงโฟลเดอร์ output/"""
    print("[5/7] กำลังบันทึกไฟล์ GeoJSON และ CSV ลงโฟลเดอร์ output/ ...")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 6.1 roads_all_4326.geojson
    path_all_4326 = OUTPUT_DIR / "roads_all_4326.geojson"
    gdf_4326.to_file(path_all_4326, driver="GeoJSON")

    # 6.2 roads_all_32647.geojson
    path_all_32647 = OUTPUT_DIR / "roads_all_32647.geojson"
    gdf_32647.to_file(path_all_32647, driver="GeoJSON")

    # 6.3 roads_vehicle_only_4326.geojson (เฉพาะ vehicle_main + vehicle_local)
    gdf_vehicle = gdf_4326[gdf_4326["road_class"].isin(["vehicle_main", "vehicle_local"])].copy()
    path_vehicle_4326 = OUTPUT_DIR / "roads_vehicle_only_4326.geojson"
    gdf_vehicle.to_file(path_vehicle_4326, driver="GeoJSON")

    # 6.4 roads_summary.csv (สรุปตาม road_class และ highway)
    summary_df = (
        gdf_4326.groupby(["road_class", "highway"], dropna=False)
        .agg(
            segment_count=("osmid", "count"),
            total_length_m=("length_m", "sum"),
        )
        .reset_index()
    )
    summary_df["total_length_m"] = summary_df["total_length_m"].round(2)
    summary_df["total_length_km"] = (summary_df["total_length_m"] / 1000.0).round(3)
    summary_df = summary_df.sort_values(by=["road_class", "total_length_m"], ascending=[True, False])
    path_summary_csv = OUTPUT_DIR / "roads_summary.csv"
    summary_df.to_csv(path_summary_csv, index=False, encoding="utf-8-sig")

    # 6.5 data_quality.csv (ตรวจสอบจำนวนและเปอร์เซ็นต์ข้อมูลที่ว่างต่อ attribute)
    total_rows = len(gdf_4326)
    quality_records = []
    for col in TARGET_ATTRIBUTES:
        missing_cnt = int(gdf_4326[col].isna().sum())
        present_cnt = total_rows - missing_cnt
        missing_pct = round((missing_cnt / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        present_pct = round(100.0 - missing_pct, 2) if total_rows > 0 else 0.0
        quality_records.append(
            {
                "attribute": col,
                "total_segments": total_rows,
                "present_count": present_cnt,
                "missing_count": missing_cnt,
                "present_pct": present_pct,
                "missing_pct": missing_pct,
            }
        )
    quality_df = pd.DataFrame(quality_records)
    path_quality_csv = OUTPUT_DIR / "data_quality.csv"
    quality_df.to_csv(path_quality_csv, index=False, encoding="utf-8-sig")

    print(f"  [+] บันทึก {path_all_4326}")
    print(f"  [+] บันทึก {path_all_32647}")
    print(f"  [+] บันทึก {path_vehicle_4326}")
    print(f"  [+] บันทึก {path_summary_csv}")
    print(f"  [+] บันทึก {path_quality_csv}")

    return summary_df, quality_df


def create_check_map(boundary_gdf: gpd.GeoDataFrame, gdf_4326: gpd.GeoDataFrame):
    """7. สร้างแผนที่ตรวจสอบ output/map_check.html ด้วย Folium"""
    print("[6/7] กำลังสร้างแผนที่ตรวจสอบ output/map_check.html ...")

    centroid = boundary_gdf.geometry.union_all().centroid
    m = folium.Map(location=[centroid.y, centroid.x], zoom_start=15, tiles=None)

    # พื้นหลังแผนที่ OSM และภาพดาวเทียม Esri World Imagery ให้สลับได้
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", control=True).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
        name="Esri World Imagery (Satellite)",
        overlay=False,
        control=True,
    ).add_to(m)

    # แสดงขอบเขต campus_boundary
    boundary_group = folium.FeatureGroup(name="Campus Boundary (ขอบเขต มช.)", show=True)
    folium.GeoJson(
        boundary_gdf,
        style_function=lambda _: {
            "fillColor": "#ffff00",
            "color": "#ff9500",
            "weight": 3,
            "dashArray": "6, 6",
            "fillOpacity": 0.05,
        },
        tooltip="ขอบเขตมหาวิทยาลัยเชียงใหม่",
    ).add_to(boundary_group)
    boundary_group.add_to(m)

    # ตั้งค่าสีและขนาดเส้นตาม road_class
    class_styles = {
        "vehicle_main": {"color": "#e63946", "weight": 4.5, "label": "Vehicle Main (ถนนหลัก: primary/secondary/tertiary)"},
        "vehicle_local": {"color": "#1d70b8", "weight": 3.0, "label": "Vehicle Local (ถนนภายใน: residential/service/...)"},
        "non_motor": {"color": "#2a9d8f", "weight": 2.0, "label": "Non-Motor (ทางเดิน/จักรยาน: footway/path/...)"},
        "other": {"color": "#6c757d", "weight": 2.0, "label": "Other (อื่น ๆ)"},
    }

    popup_fields = ["osmid", "name", "highway", "lanes", "width", "length_m"]
    popup_aliases = ["OSM ID:", "ชื่อถนน (name):", "ประเภท (highway):", "จำนวนเลน (lanes):", "ความกว้าง (width):", "ความยาว (เมตร):"]

    for r_class, style_cfg in class_styles.items():
        sub_gdf = gdf_4326[gdf_4326["road_class"] == r_class].copy()
        if sub_gdf.empty:
            continue

        # แทนค่า None ด้วย "-" เฉพาะในสำเนาสำหรับแสดงผลบน Popup แผนที่ให้อ่านง่าย
        for col in popup_fields:
            sub_gdf[col] = sub_gdf[col].apply(lambda v: "-" if pd.isna(v) or v is None else str(v))

        fg = folium.FeatureGroup(name=f"{style_cfg['label']} ({len(sub_gdf)})", show=True)
        folium.GeoJson(
            sub_gdf,
            style_function=lambda _, c=style_cfg["color"], w=style_cfg["weight"]: {
                "color": c,
                "weight": w,
                "opacity": 0.9,
            },
            highlight_function=lambda _: {
                "weight": 6,
                "color": "#ffbe0b",
                "opacity": 1.0,
            },
            tooltip=folium.GeoJsonTooltip(
                fields=["name", "highway", "length_m"],
                aliases=["ชื่อ:", "ประเภท:", "ความยาว (ม.):"],
                localize=True,
            ),
            popup=folium.GeoJsonPopup(
                fields=popup_fields,
                aliases=popup_aliases,
                localize=True,
                labels=True,
            ),
        ).add_to(fg)
        fg.add_to(m)

    # เพิ่ม Legend กล่องคำอธิบายสีบนหน้าแผนที่
    legend_html = """
    <div style="position: fixed; bottom: 30px; left: 30px; z-index: 9999;
                background-color: white; padding: 12px 16px; border: 2px solid #ccc;
                border-radius: 8px; font-family: sans-serif; font-size: 13px;
                box-shadow: 0 2px 8px rgba(0,0,0,0.2);">
        <b style="font-size: 14px;">Road Class (มหาวิทยาลัยเชียงใหม่)</b><br style="margin-bottom:6px;">
        <span style="display:inline-block;width:18px;height:4px;background:#e63946;vertical-align:middle;"></span>
        Vehicle Main (ถนนหลัก)<br>
        <span style="display:inline-block;width:18px;height:4px;background:#1d70b8;vertical-align:middle;"></span>
        Vehicle Local (ถนนรอง/ภายใน)<br>
        <span style="display:inline-block;width:18px;height:4px;background:#2a9d8f;vertical-align:middle;"></span>
        Non-Motor (ทางเดิน/ทางจักรยาน)<br>
        <span style="display:inline-block;width:18px;height:4px;background:#6c757d;vertical-align:middle;"></span>
        Other (อื่น ๆ)<br>
        <span style="display:inline-block;width:18px;height:2px;border-top:2px dashed #ff9500;vertical-align:middle;"></span>
        ขอบเขตพื้นที่ มช.
    </div>
    """
    m.get_root().html.add_child(folium.Element(legend_html))
    folium.LayerControl(collapsed=False).add_to(m)

    map_path = OUTPUT_DIR / "map_check.html"
    m.save(str(map_path))
    print(f"  [+] บันทึกแผนที่ตรวจสอบไว้ที่: {map_path}")


def print_final_summary(gdf_4326: gpd.GeoDataFrame, quality_df: pd.DataFrame):
    """8. ปริ้นสรุปผลท้ายสคริปต์"""
    print("\n" + "=" * 65)
    print("สรุปผลการดึงข้อมูลโครงข่ายถนน มหาวิทยาลัยเชียงใหม่ (OSM)")
    print("=" * 65)

    total_segments = len(gdf_4326)
    total_length_m = gdf_4326["length_m"].sum()
    total_length_km = total_length_m / 1000.0

    print(f"จำนวนเซกเมนต์ทั้งหมด : {total_segments:,} เซกเมนต์")
    print(f"ความยาวถนนรวมทั้งหมด : {total_length_m:,.2f} เมตร ({total_length_km:,.3f} กม.)")

    print("\n--- สรุปตามกลุ่มถนน (road_class) ---")
    class_summary = (
        gdf_4326.groupby("road_class")
        .agg(
            segment_count=("osmid", "count"),
            total_length_m=("length_m", "sum"),
        )
        .reset_index()
    )
    class_summary["total_length_km"] = (class_summary["total_length_m"] / 1000.0).round(3)
    class_summary["pct_length"] = ((class_summary["total_length_m"] / total_length_m) * 100.0).round(2)
    class_summary["total_length_m"] = class_summary["total_length_m"].round(2)
    print(class_summary.to_string(index=False))

    print("\n--- สรุปความครบถ้วนของข้อมูล (Data Quality / % ข้อมูลที่ว่าง) ---")
    highlight_cols = ["name", "lanes", "width", "surface", "oneway"]
    print("* คอลัมน์สำคัญสำหรับงาน GeoBIM:")
    print(
        quality_df[quality_df["attribute"].isin(highlight_cols)][
            ["attribute", "present_count", "missing_count", "missing_pct"]
        ].to_string(index=False)
    )

    print("\n* ทุก Attribute ทั้งหมด:")
    print(
        quality_df[["attribute", "present_count", "missing_count", "missing_pct"]].to_string(index=False)
    )
    print("=" * 65)


def main():
    boundary_gdf = get_campus_boundary()
    raw_roads_gdf = fetch_roads(boundary_gdf)
    gdf_4326, gdf_32647 = clean_and_process_roads(raw_roads_gdf)
    _, quality_df = export_datasets(gdf_4326, gdf_32647)
    create_check_map(boundary_gdf, gdf_4326)
    print_final_summary(gdf_4326, quality_df)


if __name__ == "__main__":
    main()
