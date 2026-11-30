# Development Log (DEVLOG)

บันทึกความคืบหน้าและสิ่งที่ทำในโปรเจกต์ทุกครั้ง

---

## 2026-11-30 (Update 5 — สร้างโมเดล 3D Open GeoBIM `.ifc` + `.glb` + `.obj` และ Web 3D Viewer)
- **พัฒนาและรัน `generate_road_3d.py` (หลังจากผู้ใช้ยืนยันสเปก Human-in-the-Loop):**
  - สร้างโมเดลถนน 3 มิติจากพิกัดจริง `EPSG:32647` (จุดอ้างอิง UTM Origin: `East = 495,052.19 m, North = 2,078,662.61 m`) สำหรับสายถนนหลักใน มช. ทั้ง **16 สาย (36 เซกเมนต์, ยาวรวม 5,761.33 เมตร)**
  - แยกโครงสร้างชั้นทาง 3D เป็น 4 ส่วน: ชั้นผิวทางแอสฟัลต์ (`Asphalt_Carriageway`), ชั้นพื้นทางหินคลุก (`Subbase_Course`), ทางเท้าและขอบคันหินซ้าย-ขวา (`Sidewalk_Curb`), และเส้นแบ่งช่องจราจร (`Lane_Marking`) รวม **6,440 Vertices / 12,160 Triangles**
  - ส่งออกไฟล์ลงโฟลเดอร์ `output/models_3d/`:
    - `output/models_3d/cmu_roads_bim.ifc` (344.7 KB) — ไฟล์ BIM มาตรฐาน IFC4 พร้อม `IfcTriangulatedFaceSet` และ Property Set `Pset_CMU_RoadGeoBIM` (ฝังพิกัด CRS, สเปกหน้าตัด และปริมาณวัสดุ BOQ รายสายทาง)
    - `output/models_3d/cmu_roads_3d.glb` (218.7 KB) — ไฟล์ 3D มาตรฐาน glTF 2.0 Binary
    - `output/models_3d/cmu_roads_3d.obj` (372.6 KB) — ไฟล์ 3D มาตรฐาน Wavefront OBJ
    - `output/models_3d/viewer_3d.html` — หน้าเว็บ Interactive 3D GeoBIM Viewer หมุนดูโมเดล 3D ได้ 360° ทั้งมุมมองโครงข่ายทั้ง มช. และมุมมองเจาะโครงสร้างชั้นทาง พร้อมถอดปริมาณวัสดุ BOQ

---

## 2026-11-30 (Update 4 — สร้างโมดูลวิเคราะห์แบบถนนก่อนปั้น 3D `analyze_road_plan.py`)
- **พัฒนา `analyze_road_plan.py` (Human-in-the-Loop Pre-Modeling Inspector):**
  - ดึงเลเยอร์ `roads_named_main` จาก `qgis_workspace/cmu_geobim.gpkg` (พิกัด `EPSG:32647`) มาจัดกลุ่มตามชื่อสายถนน (Road Corridors) ได้ทั้งหมด **16 สาย (36 เซกเมนต์, ยาวรวม 5,761.33 เมตร)**
  - ตรวจพบว่าทั้ง 16 สายขาดค่าความกว้างผิวจราจร (`width = MISSING`) และบางสายขาดจำนวนเลน (`lanes = MISSING`)
  - คำนวณสเปกหน้าตัดถนน 3D มาตรฐานที่แนะนำ (ความกว้างช่องจราจร 3.50 ม./เลน, ความหนาชั้นผิวทางแอสฟัลต์ 0.15 ม., ชั้นพื้นทางหินคลุก 0.25 ม., ทางเท้าซ้าย-ขวากว้างข้างละ 1.50 ม. สูง 0.18 ม.) พร้อมถอดปริมาณวัสดุเบื้องต้น (Pre-BOQ)
  - ส่งออกรายงาน `output/road_plan_analysis.json` และ `output/road_plan_analysis.csv` เพื่อรอการยืนยันจากผู้ใช้ก่อนสั่งปั้นโมเดล 3D (`.ifc` / `.glb`)

---

## 2026-11-30 (Update 3 — สร้างโฟลเดอร์ `qgis_workspace/` สำหรับนำเข้า QGIS)
- **สร้างชุดไฟล์พร้อมใช้งานสำหรับ QGIS 3.44 (`qgis_workspace/`):**
  - `qgis_workspace/cmu_geobim.gpkg`: ฐานข้อมูล GeoPackage ระบบพิกัด `EPSG:32647` (WGS 84 / UTM Zone 47N) ประกอบด้วย 4 เลเยอร์ (`campus_boundary` 1 ฟีเจอร์, `roads_named_main` 42 เซกเมนต์, `roads_vehicle_only` 366 เซกเมนต์, `roads_all` 520 เซกเมนต์)
  - `qgis_workspace/cmu_roads_qgis.qgz` และ `.qgs`: สร้างไฟล์โปรเจกต์ QGIS อัตโนมัติด้วย PyQGIS โดยใช้ Relative Path (`./cmu_geobim.gpkg`), ตั้งสี Categorized ตาม `road_class`, เปิดป้ายชื่อถนน (`name:th` / `name`) และเชื่อมแผนที่พื้นหลังภาพดาวเทียม **Esri World Imagery** + **OpenStreetMap**
  - `qgis_workspace/styles/*.qml`: ส่งออกไฟล์สไตล์ QGIS (`campus_boundary.qml`, `roads_by_class.qml`, `roads_named_main.qml`) สำหรับโหลดใส่เลเยอร์แยก
  - `qgis_workspace/build_qgis_workspace.py` และ `qgis_workspace/README.md`

---

## 2026-11-30 (Update 2 — ดึงข้อมูลถนน มช. จาก OpenStreetMap)
- **สร้างสคริปต์ดึงข้อมูลตั้งต้น (`fetch_cmu_roads.py` และ `requirements.txt`):**
  - ใช้ `osmnx.geocode_to_gdf("Chiang Mai University, Chiang Mai, Thailand")` ดึง Polygon ขอบเขต มช. วิทยาเขตหลัก (Centroid: `18.80008, 98.95335`) พร้อม Fallback Bounding Box
  - ดึงโครงข่ายถนน (`highway=*`) ทั้งหมดในขอบเขต มช. โดยไม่ตัดชนิดใดทิ้ง และคัดเฉพาะ LineString/MultiLineString ได้รวม **520 เซกเมนต์** ระยะทางรวม **58,803.38 เมตร (58.803 กม.)**
  - จัดกลุ่ม `road_class` (`vehicle_main`, `vehicle_local`, `non_motor`, `other`), คำนวณความยาวจริงในระบบพิกัด `EPSG:32647` (WGS84 / UTM Zone 47N) และส่งออกไฟล์ลง `output/`:
    - `output/campus_boundary.geojson` (และ `campus_boundary.geojson`)
    - `output/roads_all_4326.geojson`
    - `output/roads_all_32647.geojson`
    - `output/roads_vehicle_only_4326.geojson` (รวม 366 เซกเมนต์, 37.248 กม.)
    - `output/roads_summary.csv`
    - `output/data_quality.csv`
    - `output/map_check.html` (แผนที่ Interactive สลับภาพดาวเทียม Esri World Imagery / OSM ได้ พร้อมคลิกดู Attribute รายเส้น)

---

## 2026-11-30 (Update 1 — ตั้งค่าโปรเจกต์เริ่มต้น)
- **เชื่อมต่อ GitHub Repository สำเร็จ:**
  - ผูก Remote `origin` เข้ากับ `https://github.com/TSC-0868/capstone_proj.git` และยืนยันตัวตนผ่าน Git Credential Manager เรียบร้อย (สามารถ Auto-commit & Push ความคืบหน้าขึ้น GitHub ได้ทุกครั้ง)
- **ตั้งค่า Local Workspace:**
  - สร้างไฟล์ `README.md`, `ARCHITECTURE.md`, และ `DEVLOG.md` เพื่อวางโครงโปรเจกต์ Road GeoBIM MCP
- **สิ่งที่รอการตัดสินใจจากผู้ใช้ (Next Steps):**
  1. ยืนยันการ Login GitHub / ตั้งค่า `git user.name` & `user.email` เพื่อ Push โค้ดขึ้น Remote
  2. เลือกรูปแบบไฟล์แบบถนนตั้งต้น (`.dxf`, `.geojson`/`.shp`, `LandXML`, หรือ `PDF`)
  3. เลือก Target Output (Option A: Python สร้าง `.ifc`/`.glb` ขึ้น Web หรือ Option B: ต่อ Revit/Blender โดยตรง)
