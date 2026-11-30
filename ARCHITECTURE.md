# System Architecture & Data Pipeline (Draft)

> เอกสารนี้เป็นโครงร่างเบื้องต้น รอการยืนยัน Input Format และ Target Platform จากเจ้าของโปรเจกต์

## 1. Workflow หลัก (Human-in-the-Loop MCP)

```mermaid
flowchart LR
    A["1. แบบถนน (CAD / GIS / LandXML / PDF)"] --> B["2. MCP: analyze_road_plan"]
    B --> C["3. สรุปสเปก + จุดเสี่ยง ให้ผู้ใช้ตรวจสอบ"]
    C -->|ผู้ใช้กดยืนยัน| D["4. MCP: generate_road_model"]
    C -->|แก้ไขพารามิเตอร์| B
    D --> E["5. โมเดล 3D (.ifc / .glb / Revit) + พิกัด CRS"]
    E --> F["6. Web App (CesiumJS / Mapbox / Leafmap)"]
```

## 2. ทางเลือก Pipeline การสร้างโมเดล (รอเลือก)

### Option A: Python GeoBIM Pipeline (แนะนำ — คุมง่าย เสถียร ไม่ติด License)
- **Parser:** `ezdxf` (DXF), `geopandas` / `shapely` (SHP/GeoJSON), `lxml` (LandXML)
- **CRS & Spatial:** `pyproj` (แปลงพิกัด เช่น UTM Zone 47N/48N <-> WGS84)
- **3D / BIM Generator:** `ifcopenshell` (สร้าง `.ifc` พร้อม Property Sets) / `trimesh` (สร้าง `.glb` / 3D Tiles)
- **Web Viewer:** FastAPI + CesiumJS / Leafmap

### Option B: Direct BIM/3D Software Integration
- เชื่อมต่อ MCP เข้ากับ **Autodesk Revit** (ผ่าน pyRevit / Revit API) หรือ **Blender** (BlenderMCP) เพื่อสร้างโมเดลในโปรแกรมโดยตรง

## 3. กติกาการทำงานของระบบ (Safety & Approval Gate)
- ห้ามสั่ง `generate_road_model` โดยตรงหากยังไม่ผ่าน `analyze_road_plan`
- ทุกครั้งก่อนสร้างหรือแก้ไขโมเดล ต้องแสดงสรุป:
  - ความยาวแนวเส้นทาง (Alignment Length)
  - จำนวนหน้าตัด / ความกว้างเลน / ไหล่ทาง
  - ระบบพิกัด (CRS) ที่ตรวจพบ
  - และถามยืนยันจากผู้ใช้ก่อนลงมือทำจริง
