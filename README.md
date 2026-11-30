# Road GeoBIM MCP — Capstone Project (`capstone_proj`)

ระบบผู้ช่วยสร้างโมเดลถนน 3 มิติ (Road BIM/3D Modeling) ผ่าน **Model Context Protocol (MCP)** เพื่อลดเวลาในการขึ้นโมเดลจากแบบถนน โดยมีกลไก **Human-in-the-Loop** (ศึกษาแบบ -> สรุปสเปก -> ขออนุญาตผู้ใช้ก่อนสร้างโมเดลจริงทุกครั้ง)

## เป้าหมายหลัก (Core Objectives)
1. **ลดเวลาปั้นโมเดลถนน:** อ่านข้อมูลแนวเส้นทาง (Alignment), ค่าระดับ (Profile), และหน้าตัดถนน (Cross-section) อัตโนมัติ
2. **ศึกษาแบบก่อนทำเสมอ (Analyze Before Build):** MCP Tool จะทำการ Parse & Validate แบบก่อน แล้วสรุปสิ่งที่พบพร้อมถามยืนยันจากผู้ใช้ก่อนสั่ง Generate โมเดล
3. **เชื่อมโยงพิกัดจริง (GeoBIM):** โมเดล 3D ที่สร้างต้องอ้างอิงพิกัดทางภูมิศาสตร์ (CRS: `EPSG:4326` / `EPSG:32647`) ได้ถูกต้อง พร้อมนำขึ้นแสดงผลบน Web GIS / 3D Viewer

## สถานะปัจจุบัน
- [x] ตั้งค่า Repository (`https://github.com/TSC-0868/capstone_proj.git`) และโครงสร้างเอกสาร (`README.md`, `ARCHITECTURE.md`, `DEVLOG.md`)
- [x] สร้างสคริปต์ `fetch_cmu_roads.py` ดึงข้อมูลโครงข่ายถนน มหาวิทยาลัยเชียงใหม่ (520 เซกเมนต์, 58.803 กม.) จาก OpenStreetMap พร้อมแผนที่ตรวจสอบ `output/map_check.html`
- [ ] คัดเลือกถนนสายหลักใน มช. และพัฒนา MCP Tool ตัวแรก (`analyze_road_plan`)
