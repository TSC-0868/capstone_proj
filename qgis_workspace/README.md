# QGIS Workspace — โครงข่ายถนนมหาวิทยาลัยเชียงใหม่ (GeoBIM)

โฟลเดอร์นี้รวบรวมไฟล์สำหรับเปิดและทำงานต่อในโปรแกรม **QGIS** โดยตรง (ใช้ระบบพิกัดมาตรฐาน **`EPSG:32647` — WGS 84 / UTM zone 47N** หน่วยเป็นเมตร พร้อมสำหรับงานวิเคราะห์เชิงพื้นที่และปั้นโมเดล 3D/BIM)

## ไฟล์ในโฟลเดอร์นี้

1. **`cmu_roads_qgis.qgz` (และ `cmu_roads_qgis.qgs`)**
   - ไฟล์โปรเจกต์ QGIS พร้อมใช้งาน **ดับเบิลคลิกเปิดใน QGIS ได้ทันที**
   - ตั้งค่าสีเส้นถนนแยกตามประเภท (`road_class`), เปิดป้ายชื่อถนน (`name`), และใส่แผนที่พื้นหลังภาพดาวเทียม **Esri World Imagery** + **OpenStreetMap** ไว้ให้เรียบร้อย
   - ใช้ Relative Path (`./cmu_geobim.gpkg`) สามารถ Clone จาก Git ไปเปิดเครื่องไหนก็ได้โดยที่เลเยอร์ไม่หลุด

2. **`cmu_geobim.gpkg` (GeoPackage Database - EPSG:32647)**
   - ประกอบด้วย 4 เลเยอร์ในไฟล์เดียว (สามารถลากไฟล์ `.gpkg` นี้วางใน QGIS ได้เลย):
     - `campus_boundary` — ขอบเขตมหาวิทยาลัยเชียงใหม่ (1 Polygon)
     - `roads_named_main` — ถนนรถยนต์สายหลักที่มีชื่อถนนชัดเจน (42 เซกเมนต์)
     - `roads_vehicle_only` — ถนนรถยนต์ทั้งหมด `vehicle_main` + `vehicle_local` (366 เซกเมนต์)
     - `roads_all` — โครงข่ายถนนและทางเดินทั้งหมดใน มช. (520 เซกเมนต์)

3. **`styles/*.qml`**
   - ไฟล์ตั้งค่าสีและป้ายชื่อของ QGIS (`roads_by_class.qml`, `roads_named_main.qml`, `campus_boundary.qml`) กรณีต้องการโหลดสไตล์ไปใช้กับเลเยอร์อื่น (`Layer Properties -> Symbology -> Style -> Load Style`)

4. **`build_qgis_workspace.py`**
   - สคริปต์สร้าง `cmu_geobim.gpkg` และใช้ PyQGIS สร้าง `cmu_roads_qgis.qgz` อัตโนมัติ
