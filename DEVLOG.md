# Development Log (DEVLOG)

บันทึกความคืบหน้าและสิ่งที่ทำในโปรเจกต์ทุกครั้ง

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
- **ตรวจสอบสิทธิ์ GitHub Repository:**
  - ทดสอบเชื่อมต่อไปยัง `https://github.com/TSC-0868/Project_capstone.git` พบว่า Remote ตอบกลับ `HTTP 404` (คาดว่าเป็น Private Repo และยังไม่ได้ Sign-in Git Credential ในเครื่องนี้ รวมถึงยังไม่ได้ติดตั้ง `gh` CLI และยังไม่ได้ตั้งค่า `git config user.name / user.email`)
- **ตั้งค่า Local Workspace:**
  - สร้างไฟล์ `README.md`, `ARCHITECTURE.md`, และ `DEVLOG.md` เพื่อวางโครงโปรเจกต์ Road GeoBIM MCP
  - เตรียม Local Git repository พร้อมผูก Remote `origin` ไปยัง `https://github.com/TSC-0868/Project_capstone.git`
- **สิ่งที่รอการตัดสินใจจากผู้ใช้ (Next Steps):**
  1. ยืนยันการ Login GitHub / ตั้งค่า `git user.name` & `user.email` เพื่อ Push โค้ดขึ้น Remote
  2. เลือกรูปแบบไฟล์แบบถนนตั้งต้น (`.dxf`, `.geojson`/`.shp`, `LandXML`, หรือ `PDF`)
  3. เลือก Target Output (Option A: Python สร้าง `.ifc`/`.glb` ขึ้น Web หรือ Option B: ต่อ Revit/Blender โดยตรง)
