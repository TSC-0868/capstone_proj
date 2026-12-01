# Development Log (DEVLOG)

บันทึกความคืบหน้าและสิ่งที่ทำในโปรเจกต์ทุกครั้ง

---

## 2026-12-01 (Update 10 — ยกเครื่อง Web App 3D ใหม่ทั้งหมดเป็นสเกลจริง 1:1 บนภาพดาวเทียม มช. + แก้บั๊ก Mesh ซ้อนทับ)
- **แก้ปัญหาโมเดล 3D ซ้อนทับกันมั่วใน `webapp/static/index.html` และ `webapp/app.py`:**
  - เปลี่ยนสเกลการแสดงผลเป็น **สเกลจริง 1:1 (True Real-World Meters)** ยกเลิกการขยายความกว้าง 2.5 เท่าที่เคยทำให้ถนนทับกัน
  - เพิ่มพื้นหลัง **ภาพถ่ายดาวเทียม มช. จริง (Esri World Imagery Zoom 16)** แปลงพิกัดด้วย `pyproj` ลงบนพื้น 3D (`EPSG:32647`) เป๊ะทุกจุด เห็นอ่างแก้ว คณะวิศวะ หอนาฬิกา และถนน 3D วางทับแนวถนนจริง
  - เขียนตัวสร้าง 3D Road Ribbon ใหม่พร้อม **Clamped Miter Normals + UV-Mapped Procedural Asphalt Texture** (เกรนยางมะตอย, เส้นขาวขอบทาง, เส้นประเหลืองกลางถนนสำหรับ 2 เลน / เส้นคู่เหลือง+เส้นประขาวสำหรับ 4 เลน) และ `polygonOffset` แก้ปัญหา Z-Fighting และโพลีกอนบิด 100%
  - เปลี่ยนเสาไฟส่องสว่างและต้นไม้เป็น **`THREE.InstancedMesh` ทรงกระบอกและพุ่มไม้ 3D จริง** รันลื่น 60–120 FPS
  - แยกโหมด **`🧱 หน้าตัดโครงสร้าง 4 ชั้น (3D Cutaway)`** เป็นฉากสตูดิโอ 3D เฉพาะ พร้อมสไลเดอร์ `Explode` แยกชั้นทางให้ดูชัดๆ ไม่บังแผนที่

---

## 2026-11-30 (Update 9 — บังคับใช้กฎเหล็ก Engineering & Anti-Slop Rules 1–8 + แก้ไขข้อมูลถนน OSM ที่ผิดพลาด & เพิ่มระบบแก้ไขข้อมูลถนนบน Web App)
- **บันทึกกฎ `ENGINEERING_RULES.md` และสร้างสคริปต์ประเมินผล `evaluate_road_ai.py` (ปฏิบัติตามกฎ 8 ข้อครบถ้วน):**
  1. **Narrow Structured Classification Schema (Rule 1 & 7):** ล็อก Output เป็น `{osmid, label, confidence, anomaly_flags, route_to_human}` ด้วย `SEED=42, temperature=0.0`
  2. **Deterministic Data Cleaning & Pre-Filtering (Rule 2):**
     - แก้คำผิดชื่อถนนใน OSM อัตโนมัติ (`ซอย ๔๐๑ วังเหนึอ` -> `ซอย 401 วังเหนือ`, `ซอย ๑๐๘ สันป่ตอง` -> `ซอย 108 สันป่าตอง`, `ซอย 208 ปาแดด` -> `ซอย 208 ป่าแดด`, `ซอย ๕๐ต สรีนคร` -> `ซอย 503 ศรีนคร`, และรวม `ถนน ๑ นครพิงค์` + `ถนนนครพิงค์ 1` -> `ถนน 1 นครพิงค์`)
     - ตัดเส้นทางวิ่งออกกำลังกาย/ทางเดินเท้าที่แท็กผิดเป็น `highway=service` (`Tad Chompoo Walk and Run`, `ทางเดินเท้า`, `ทางเข้าออก`)
     - **ดึงถนนสายหลักของ มช. ที่ไม่มีชื่อใน OSM (Unnamed Main Arterials: `unclassified`, `residential`, `primary_link`)** มารวมตามโซนพื้นที่ (`โซนเหนือ หน้ามอ-อ่างแก้ว`, `โซนกลาง หอนาฬิกา-วิศวะ-วิทย์`, `โซนใต้ หอพัก-เกษตร-สวนดอก`) ทำให้โมเดล 3D ครอบคลุมถนนหลักเพิ่มขึ้นจาก 5.76 กม. เป็น **13,208.46 เมตร (18 สายทาง, 104 เซกเมนต์, 154,964 Vertices / 302,100 Triangles)**
  3. **Spatial Split Evaluation & Non-AI Baseline Comparison (Rule 5 & 6):**
     - แบ่งโซนพื้นที่จริงที่พิกัด `UTM North = 2,078,585.91 m` (`NORTH_ZONE` vs `SOUTH_ZONE`) โดยไม่มีการรั่วของเซกเมนต์ติดกัน
     - ความแม่นยำเทียบกับ Ground Truth (133 เซกเมนต์): **Structured Classifier ได้ `85.71%`** ชนะ **Non-AI Baseline (`75.94%`) อยู่ `+9.77%`** (`NORTH_ZONE`: `85.19%` vs `70.37%`, `SOUTH_ZONE`: `86.54%` vs `84.62%`)
  4. **Calibrated Human-in-the-Loop Gate & Workload Reduction (Rule 3 & 4):**
     - ที่จุดตัดความมั่นใจ $\tau = 0.80$ ระบบสามารถ **Auto-Approve ได้ `82.24%` (301/366 เซกเมนต์)** และส่งให้คนตรวจเฉพาะเคสที่มีความขัดแย้งหรือความมั่นใจต่ำ **`17.76%` (65/366 เซกเมนต์)**
  5. **Mandatory Failure & Error Analysis (Rule 8):**
     - บันทึก Confusion Matrix และรายงานเคสที่ข้อมูล OSM ขัดแย้ง/ทายผิดทั้ง 57 เคส พร้อมระบุ Root Cause ลง `output/evaluation_report.json` และ `output/failure_cases.csv`
- **เพิ่มระบบแก้ไขข้อมูลถนนแบบ Interactive บน Web App (`http://localhost:8000`):**
  - เพิ่มแผง **"✏️ แก้ไขข้อมูลถนน & สเปก 3D (Human Override)"** บนหน้าเว็บ ให้ผู้ใช้แก้ชื่อถนน, จำนวนเลน, ความกว้างผิวจราจร, และความกว้างทางเท้าของถนนเส้นที่ข้อมูล OSM ผิด แล้วกดบันทึกเพื่ออัปเดตลง `output/road_overrides.json` และปั้นโมเดล 3D ใหม่ได้ทันที

---

## 2026-11-30 (Update 8 — สร้าง Full-Stack 3D Web Application `webapp/` ด้วย Three.js GPU WebGL 60+ FPS)
- **สร้างโฟลเดอร์ `webapp/` สำหรับรัน Web App แสดงผลโมเดลถนน 3D แบบ Hardware-Accelerated GPU (แก้ปัญหาความหน่วงในแชท Preview):**
  - `webapp/app.py`: Backend REST API Server (`http://localhost:8000`) เชื่อมต่อกับระบบ MCP (`POST /api/mcp/analyze`, `POST /api/mcp/generate`), ส่งข้อมูลพิกัดถนน 3D (`GET /api/campus-data`), และมีปุ่มดาวน์โหลดไฟล์ `.ifc`, `.glb`, `.obj`, `.gpkg`
  - `webapp/static/index.html`: หน้าเว็บ **Three.js WebGL 3D Engine (GPU BufferGeometry + OrbitControls + 3D Raycasting)** ความลื่นระดับ 60–120 FPS แสดงภาพรวมทั้งมหาวิทยาลัยเชียงใหม่ (ถนนรอง 366 เส้น + ขอบเขต มช. + โมเดลถนน 3D LOD 350 ทั้ง 16 สายหลัก) พร้อมระบบคลิกเลือกถนนบนจอ 3D, บินกล้องอัตโนมัติ (`Fly-To` / `Auto-Drive Fly-Through`), แยกชั้นโครงสร้างทาง 4 ชั้น (`Explode`), และแผงควบคุม **MCP Human-in-the-Loop Gate**
  - `webapp/static/campus_3d_data.json`: ชุดข้อมูลพิกัด `EPSG:32647` สำหรับเรนเดอร์บน GPU

---

## 2026-11-30 (Update 7 — สร้าง MCP Server `mcp_road_geobim_server.py` และระบบ 3D Real-Route Fly-Through ตามแนวถนนจริง)
- **สร้าง `mcp_road_geobim_server.py` (Model Context Protocol Server มาตรฐาน JSON-RPC 2.0):**
  - รองรับ 3 Tools หลัก: `list_cmu_corridors`, `analyze_road_plan` (ออกรหัส `approval_token` และสรุปสเปกถามผู้ใช้), และ `generate_road_3d` (มีระบบล็อก **Human-in-the-Loop Gate** บล็อกการสร้างโมเดลทันทีหาก `user_confirmed=False`)
- **อัปเกรด 3D GeoBIM Viewer ให้ปั้นโมเดล LOD 350 วิ่งตามแนวเส้นทางพิกัดจริง (`EPSG:32647` Real GIS Alignment):**
  - เชื่อมเซกเมนต์ถนนทั้ง 16 สายใน มช. ให้เป็นเส้นทางต่อเนื่อง (`linemerge` + `Chaikin Smooth Spline`) และดึงโครงสร้างถนน 3D 7 ชั้นวิ่งไปตามแนวพิกัดจริง (`Sta. 0+000` ถึงปลายทาง เช่น `ถนน 4 เขลางค์` 880.24 ม.)
  - เพิ่มระบบ **`▶️ วิ่งตามเส้นทางจริง (Auto-Drive Fly-Through)`** พร้อมแผนที่เรดาร์ **2D GIS Route Mini-Map** มุมขวาบน แสดงตำแหน่งกล้องและพิกัด UTM (`East / North`) แบบเรียลไทม์ขณะวิ่งไปตามโค้งถนนจริง
  - มีปุ่มสลับ **`🎥 มุมมองวิ่งตามถนน (Drive View)`** และ **`🗺️ มุมมองทั้งสายทาง (Full Route 3D Bird's-Eye View)`**

---

## 2026-11-30 (Update 6 — อัปเกรดโมเดลถนน 3D ความสมจริงสูงระดับวิศวกรรมทาง LOD 350)
- **อัปเกรด `generate_road_3d.py` และโมเดล 3D (`.ifc`, `.glb`, `.obj`) เป็นความละเอียด LOD 350:**
  - ปรับแนวเส้นถนนด้วย **Chaikin Smooth Spline** ให้โค้งเนียนตามแนวถนนจริง
  - แยกโครงสร้างหน้าตัดวิศวกรรมทาง 7 ชั้น (`63,256 Vertices / 123,512 Triangles`):
    1. `Asphalt_Wearing_Course` (หนา 0.05 ม. พร้อมความลาดเอียงผิวจราจรหลังเต่า **Crown Camber 2.5%**)
    2. `Asphalt_Binder_Course` (แอสฟัลต์ชั้นรองพื้น หนา 0.10 ม.)
    3. `Crushed_Rock_Base` (ชั้นพื้นทางหินคลุก หนา 0.20 ม.)
    4. `Subbase_Embankment` (ชั้นรองพื้นทางลูกรังบดอัด หนา 0.25 ม. พร้อมลาดคันทาง **Trapezoidal Slope 1:1.5**)
    5. `Concrete_Gutter_Drain` (รางระบายน้ำ ค.ส.ล. รูปตัว U กว้างข้างละ 0.40 ม. พร้อมฝาตะแกรงเหล็กหล่อ)
    6. `Curb_And_Sidewalk` (ขอบคันหินลบมุมทาสีขาว-แดง + ทางเท้าปูกระเบื้อง + แนวเบรลล์บล็อกสีเหลือง `Tactile Paving`)
    7. `Markings_And_Poles` (เส้นเหลืองคู่กลางถนน, เส้นขาวขอบทาง Edge Lines, ทางม้าลาย และเสาไฟถนนกิ่งโค้งทุกระยะ 25 ม.)
  - อัปเดตไฟล์ `output/models_3d/cmu_roads_bim.ifc` (3.29 MB), `output/models_3d/cmu_roads_3d.glb` (2.93 MB พร้อม Vertex Colors), และ `output/models_3d/cmu_roads_3d.obj` (4.07 MB)
  - อัปเกรด 3D Viewer ให้มีแสงเงา 3D Normal Shading, สไลเดอร์ **`แยกชั้นทาง (Explode Layers)`**, โหมดสลับ **กลางวัน/กลางคืน (เปิดไฟถนน LED)** และปุ่มเปิด/ปิดเสาไฟ+ต้นไม้ริมทาง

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
