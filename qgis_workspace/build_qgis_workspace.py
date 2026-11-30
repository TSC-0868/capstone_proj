"""
build_qgis_workspace.py
สร้างชุดไฟล์สำหรับนำเข้าโปรแกรม QGIS ในโฟลเดอร์ qgis_workspace/:
1. cmu_geobim.gpkg (GeoPackage พิกัด EPSG:32647 รวม 4 เลเยอร์)
2. cmu_roads_qgis.qgz และ .qgs (โปรเจกต์ QGIS พร้อมตั้งค่าสี Categorized, Label ชื่อถนน และแผนที่ดาวเทียม)
3. styles/*.qml (ไฟล์สไตล์เลเยอร์สำหรับโหลดใส่ QGIS แยกต่างหาก)
"""

import os
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = Path(__file__).resolve().parent
STYLES_DIR = WORKSPACE_DIR / "styles"
OUTPUT_DIR = ROOT_DIR / "output"
GPKG_PATH = WORKSPACE_DIR / "cmu_geobim.gpkg"
QGZ_PATH = WORKSPACE_DIR / "cmu_roads_qgis.qgz"
QGS_PATH = WORKSPACE_DIR / "cmu_roads_qgis.qgs"


def build_geopackage():
    """ขั้นที่ 1: รวมไฟล์ GeoJSON ลงฐานข้อมูล GeoPackage (cmu_geobim.gpkg) ในพิกัด EPSG:32647"""
    import geopandas as gpd

    print("[1/2] กำลังสร้างฐานข้อมูล GeoPackage (cmu_geobim.gpkg) ในระบบพิกัด EPSG:32647 ...")
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    STYLES_DIR.mkdir(parents=True, exist_ok=True)

    boundary_path = OUTPUT_DIR / "campus_boundary.geojson"
    roads_32647_path = OUTPUT_DIR / "roads_all_32647.geojson"

    if not boundary_path.exists() or not roads_32647_path.exists():
        raise FileNotFoundError("ไม่พบไฟล์ใน output/ กรุณารัน fetch_cmu_roads.py ก่อน")

    boundary_gdf = gpd.read_file(boundary_path).to_crs(epsg=32647)
    roads_all_gdf = gpd.read_file(roads_32647_path).to_crs(epsg=32647)

    # คัดเฉพาะถนนรถยนต์ (vehicle_main + vehicle_local)
    roads_vehicle_gdf = roads_all_gdf[
        roads_all_gdf["road_class"].isin(["vehicle_main", "vehicle_local"])
    ].copy()

    # คัดเฉพาะถนนรถยนต์ที่มีชื่อถนนชัดเจน (สำหรับใช้คัดเลือกปั้นโมเดล 3D)
    has_name_mask = roads_vehicle_gdf["name"].notna() | roads_vehicle_gdf["name:th"].notna()
    roads_named_gdf = roads_vehicle_gdf[has_name_mask].copy()

    if GPKG_PATH.exists():
        GPKG_PATH.unlink()

    boundary_gdf.to_file(GPKG_PATH, layer="campus_boundary", driver="GPKG")
    roads_all_gdf.to_file(GPKG_PATH, layer="roads_all", driver="GPKG")
    roads_vehicle_gdf.to_file(GPKG_PATH, layer="roads_vehicle_only", driver="GPKG")
    roads_named_gdf.to_file(GPKG_PATH, layer="roads_named_main", driver="GPKG")

    print(f"  [+] บันทึก GeoPackage สำเร็จ: {GPKG_PATH}")
    print(f"      - campus_boundary    : {len(boundary_gdf)} ฟีเจอร์")
    print(f"      - roads_named_main   : {len(roads_named_gdf)} เซกเมนต์ (ถนนรถยนต์ที่มีชื่อ)")
    print(f"      - roads_vehicle_only : {len(roads_vehicle_gdf)} เซกเมนต์ (ถนนรถยนต์ทั้งหมด)")
    print(f"      - roads_all          : {len(roads_all_gdf)} เซกเมนต์ (ทุกประเภท)")


def build_qgis_project():
    """ขั้นที่ 2: ใช้ PyQGIS สร้างโปรเจกต์ .qgz/.qgs พร้อมกำหนด Symbology, Label และ Basemap"""
    print("[2/2] กำลังสร้างไฟล์โปรเจกต์ QGIS (cmu_roads_qgis.qgz) ด้วย PyQGIS ...")
    from qgis.core import (
        Qgis,
        QgsApplication,
        QgsCategorizedSymbolRenderer,
        QgsCoordinateReferenceSystem,
        QgsFillSymbol,
        QgsLineSymbol,
        QgsPalLayerSettings,
        QgsProject,
        QgsProperty,
        QgsRasterLayer,
        QgsRendererCategory,
        QgsSingleSymbolRenderer,
        QgsTextBufferSettings,
        QgsTextFormat,
        QgsVectorLayer,
        QgsVectorLayerSimpleLabeling,
    )
    from qgis.PyQt.QtGui import QColor, QFont

    QgsApplication.setPrefixPath(r"C:\Program Files\QGIS 3.44.15\apps\qgis-ltr", True)
    qgs = QgsApplication([], False)
    qgs.initQgis()

    # เปลี่ยน Working Directory มาที่ qgis_workspace เพื่อให้ Relative Path อ้างอิง ./cmu_geobim.gpkg
    os.chdir(WORKSPACE_DIR)

    project = QgsProject.instance()
    project.clear()
    project.setTitle("CMU Road GeoBIM Workspace (EPSG:32647)")
    crs_32647 = QgsCoordinateReferenceSystem("EPSG:32647")
    project.setCrs(crs_32647)
    project.writeEntry("Paths", "/Absolute", False)

    root = project.layerTreeRoot()

    # 1. เพิ่มแผนที่พื้นหลัง XYZ Tiles (Esri World Imagery & OpenStreetMap)
    osm_uri = "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0"
    esri_uri = (
        "type=xyz&url=https://server.arcgisonline.com/ArcGIS/rest/services/"
        "World_Imagery/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D&zmax=19&zmin=0"
    )
    lyr_osm = QgsRasterLayer(osm_uri, "OpenStreetMap", "wms")
    lyr_esri = QgsRasterLayer(esri_uri, "Esri World Imagery (Satellite)", "wms")

    # 2. โหลดเลเยอร์จาก GeoPackage ด้วย Relative Path
    gpkg_rel = "./cmu_geobim.gpkg"
    lyr_boundary = QgsVectorLayer(f"{gpkg_rel}|layername=campus_boundary", "1. ขอบเขต มช. (campus_boundary)", "ogr")
    lyr_named = QgsVectorLayer(f"{gpkg_rel}|layername=roads_named_main", "2. ถนนหลักที่มีชื่อ (roads_named_main)", "ogr")
    lyr_vehicle = QgsVectorLayer(
        f"{gpkg_rel}|layername=roads_vehicle_only", "3. ถนนรถยนต์ทั้งหมด (roads_vehicle_only)", "ogr"
    )
    lyr_all = QgsVectorLayer(f"{gpkg_rel}|layername=roads_all", "4. โครงข่ายทั้งหมดรวมทางเดิน (roads_all)", "ogr")

    # 3. ตั้งค่าสไตล์ campus_boundary (เส้นประสีส้ม พื้นใส)
    sym_boundary = QgsFillSymbol.createSimple(
        {
            "color": "255,149,0,15",
            "outline_color": "#ff9500",
            "outline_width": "0.8",
            "outline_style": "dash",
        }
    )
    lyr_boundary.setRenderer(QgsSingleSymbolRenderer(sym_boundary))
    lyr_boundary.saveNamedStyle(str(STYLES_DIR / "campus_boundary.qml"))

    # 4. ฟังก์ชันสร้าง Categorized Renderer ตาม road_class
    def apply_road_class_style(layer, save_qml_name=None):
        categories = [
            ("vehicle_main", "#e63946", "1.1", "solid", "Vehicle Main (ถนนสายหลัก)"),
            ("vehicle_local", "#1d70b8", "0.7", "solid", "Vehicle Local (ถนนภายใน/ซอย)"),
            ("non_motor", "#2a9d8f", "0.45", "dot", "Non-Motor (ทางเดิน/ทางจักรยาน)"),
            ("other", "#f59e0b", "0.5", "dash", "Other / Busway (เส้นทางรถม่วง)"),
        ]
        qgs_cats = []
        for val, color, width, pen_style, label in categories:
            sym = QgsLineSymbol.createSimple(
                {
                    "line_color": color,
                    "line_width": width,
                    "line_style": pen_style,
                    "capstyle": "round",
                    "joinstyle": "round",
                }
            )
            qgs_cats.append(QgsRendererCategory(val, sym, label))
        renderer = QgsCategorizedSymbolRenderer("road_class", qgs_cats)
        layer.setRenderer(renderer)
        if save_qml_name:
            layer.saveNamedStyle(str(STYLES_DIR / save_qml_name))

    apply_road_class_style(lyr_all, "roads_by_class.qml")
    apply_road_class_style(lyr_vehicle)

    # 5. ตั้งค่าสไตล์ roads_named_main (เน้นเส้นถนนที่มีชื่อ + เปิด Label ชื่อถนน)
    sym_named = QgsLineSymbol.createSimple(
        {
            "line_color": "#d90429",
            "line_width": "1.1",
            "capstyle": "round",
            "joinstyle": "round",
        }
    )
    lyr_named.setRenderer(QgsSingleSymbolRenderer(sym_named))

    # ตั้งค่า Label ชื่อถนน (name) พร้อมขอบสีขาวให้อ่านง่ายบนภาพดาวเทียม
    pal_settings = QgsPalLayerSettings()
    pal_settings.fieldName = 'coalesce("name:th", "name")'
    pal_settings.isExpression = True
    pal_settings.placement = Qgis.LabelPlacement.Line

    text_format = QgsTextFormat()
    text_format.setFont(QFont("Tahoma", 9, QFont.Weight.Bold))
    text_format.setSize(9)
    text_format.setColor(QColor("#111111"))

    buffer_settings = QgsTextBufferSettings()
    buffer_settings.setEnabled(True)
    buffer_settings.setSize(1.0)
    buffer_settings.setColor(QColor("#ffffff"))
    text_format.setBuffer(buffer_settings)

    pal_settings.setFormat(text_format)
    lyr_named.setLabeling(QgsVectorLayerSimpleLabeling(pal_settings))
    lyr_named.setLabelsEnabled(True)
    lyr_named.saveNamedStyle(str(STYLES_DIR / "roads_named_main.qml"))

    # 6. จัดลำดับเลเยอร์ใน Layer Tree (จากบนลงล่าง)
    ordered_layers = [
        (lyr_named, True),
        (lyr_vehicle, True),
        (lyr_all, False),  # ปิดไว้เริ่มต้นเพื่อไม่ให้เส้นทางเดินทับถนนรถยนต์รกเกินไป
        (lyr_boundary, True),
        (lyr_esri, True),
        (lyr_osm, False),
    ]

    for lyr, visible in ordered_layers:
        if lyr.isValid():
            project.addMapLayer(lyr, False)
            node = root.addLayer(lyr)
            node.setItemVisibilityChecked(visible)
        else:
            print(f"  [!] เลเยอร์ไม่สมบูรณ์: {lyr.name()}")

    # บันทึกทั้งแบบ .qgz และ .qgs
    ok_qgz = project.write(str(QGZ_PATH))
    ok_qgs = project.write(str(QGS_PATH))
    print(f"  [+] บันทึกโปรเจกต์ QGIS (.qgz): {QGZ_PATH} (status={ok_qgz})")
    print(f"  [+] บันทึกโปรเจกต์ QGIS (.qgs): {QGS_PATH} (status={ok_qgs})")
    print(f"  [+] บันทึกไฟล์สไตล์ (.qml) ไว้ใน: {STYLES_DIR}")

    qgs.exitQgis()


if __name__ == "__main__":
    if "--pyqgis-only" in sys.argv:
        build_qgis_project()
    elif "--gpkg-only" in sys.argv:
        build_geopackage()
    else:
        build_geopackage()
        build_qgis_project()
