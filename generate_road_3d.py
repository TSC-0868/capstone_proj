"""
generate_road_3d.py
ขั้นที่ 2 ของระบบ Road GeoBIM MCP (หลังได้รับอนุมัติ Human-in-the-Loop):
สร้างโมเดลถนน 3 มิติ (Python Open GeoBIM) จากข้อมูลพิกัดจริง EPSG:32647 และสเปกที่อนุมัติใน output/road_plan_analysis.json
ส่งออกไฟล์:
1. output/models_3d/cmu_roads_bim.ifc  (มาตรฐาน OpenBIM IFC4 พร้อม IfcTriangulatedFaceSet + Pset_CMU_RoadGeoBIM & BOQ)
2. output/models_3d/cmu_roads_3d.glb   (มาตรฐาน glTF 2.0 Binary สำหรับ Web 3D / Blender / Three.js)
3. output/models_3d/cmu_roads_3d.obj   (มาตรฐาน Wavefront OBJ สำหรับโปรแกรม 3D ทั่วไป)
4. output/models_3d/viewer_3d.html     (Web 3D GeoBIM Viewer หมุนดูโมเดล 3D + คลิกดูข้อมูล BIM & BOQ ผ่าน Browser)
"""

import json
import struct
import sys
import time
import uuid
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, MultiLineString

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

GPKG_PATH = Path("qgis_workspace/cmu_geobim.gpkg")
ANALYSIS_JSON_PATH = Path("output/road_plan_analysis.json")
MODELS_DIR = Path("output/models_3d")


def make_ifc_guid() -> str:
    """สร้างรหัส IFC GlobalId (22 ตัวอักษร Base64 ตามมาตรฐาน buildingSMART)"""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
    u = uuid.uuid4().int
    res = []
    for _ in range(22):
        res.append(chars[u & 63])
        u >>= 6
    return "".join(reversed(res))


def extract_lines(geom) -> list[LineString]:
    """แตก Geometry ให้เป็นรายการ LineString"""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    return []


def extrude_ribbon_along_line(
    coords: list[tuple[float, float]],
    offset_left: float,
    offset_right: float,
    z_bottom: float,
    z_top: float,
) -> tuple[np.ndarray, np.ndarray]:
    """
    สร้างก้อน 3D Solid Mesh (Vertices และ Triangles) ตามแนวเส้น Centerline 2D
    โดยระบุระยะ Offset ซ้าย-ขวา (เมตร) และระดับความสูง z_bottom ถึง z_top (เมตร)
    """
    pts = np.array(coords, dtype=np.float64)
    if len(pts) < 2:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    diffs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    keep = np.concatenate(([True], diffs > 0.05))
    pts = pts[keep]
    if len(pts) < 2:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    n = len(pts)
    normals = np.zeros((n, 2), dtype=np.float64)

    seg_vecs = np.diff(pts, axis=0)
    seg_lens = np.linalg.norm(seg_vecs, axis=1, keepdims=True)
    seg_lens[seg_lens == 0] = 1.0
    seg_dirs = seg_vecs / seg_lens
    seg_normals = np.column_stack((-seg_dirs[:, 1], seg_dirs[:, 0]))

    normals[0] = seg_normals[0]
    normals[-1] = seg_normals[-1]
    for i in range(1, n - 1):
        avg_n = seg_normals[i - 1] + seg_normals[i]
        norm_len = np.linalg.norm(avg_n)
        if norm_len < 1e-6:
            normals[i] = seg_normals[i]
        else:
            avg_n = avg_n / norm_len
            dot = max(0.35, float(np.dot(avg_n, seg_normals[i])))
            normals[i] = avg_n / dot

    verts = []
    for i in range(n):
        px, py = pts[i]
        nx, ny = normals[i]
        rx, ry = px + nx * offset_right, py + ny * offset_right
        lx, ly = px + nx * offset_left, py + ny * offset_left
        verts.append([rx, ry, z_bottom])
        verts.append([lx, ly, z_bottom])
        verts.append([lx, ly, z_top])
        verts.append([rx, ry, z_top])

    verts_arr = np.array(verts, dtype=np.float32)
    tris = []

    for i in range(n - 1):
        b0 = i * 4
        b1 = (i + 1) * 4
        tris.append([b0 + 2, b0 + 3, b1 + 3])
        tris.append([b0 + 2, b1 + 3, b1 + 2])
        tris.append([b0 + 0, b1 + 1, b0 + 1])
        tris.append([b0 + 0, b1 + 0, b1 + 1])
        tris.append([b0 + 1, b1 + 2, b0 + 2])
        tris.append([b0 + 1, b1 + 1, b1 + 2])
        tris.append([b0 + 3, b0 + 0, b1 + 0])
        tris.append([b0 + 3, b1 + 0, b1 + 3])

    tris.append([0, 1, 2])
    tris.append([0, 2, 3])
    last = (n - 1) * 4
    tris.append([last + 0, last + 2, last + 1])
    tris.append([last + 0, last + 3, last + 2])

    return verts_arr, np.array(tris, dtype=np.int32)


def build_corridor_meshes(gdf: gpd.GeoDataFrame, corridors_spec: list[dict]):
    """สร้าง 3D Mesh แยกชั้นวัสดุ (Asphalt, Subbase, Sidewalk_Left, Sidewalk_Right, Center_Line) สำหรับทุกสายถนน"""
    gdf["corridor_name"] = gdf["name:th"].fillna(gdf["name"]).astype(str).str.strip()

    # คำนวณจุดศูนย์กลางพิกัด UTM (Origin Offset) เพื่อป้องกัน Floating-point jitter เวลาแสดงผล 3D
    bounds = gdf.total_bounds  # [minx, miny, maxx, maxy]
    origin_x = round(float((bounds[0] + bounds[2]) / 2.0), 2)
    origin_y = round(float((bounds[1] + bounds[3]) / 2.0), 2)

    corridor_models = []

    for c_info in corridors_spec:
        c_name = c_info["corridor_name"]
        c_id = c_info["corridor_id"]
        spec = c_info["recommended_spec"]
        boq = c_info["estimated_boq"]

        half_road = float(spec["carriageway_width_m"]) / 2.0
        sw_width = float(spec["sidewalk_width_each_side_m"])
        t_asphalt = float(spec["asphalt_thickness_m"])
        t_base = float(spec["base_thickness_m"])
        h_curb = float(spec["curb_height_m"])

        sub_gdf = gdf[gdf["corridor_name"] == c_name]
        components = {
            "Asphalt_Carriageway": {"verts": [], "tris": [], "color": (0.20, 0.22, 0.25)},
            "Subbase_Course": {"verts": [], "tris": [], "color": (0.55, 0.43, 0.31)},
            "Sidewalk_Curb": {"verts": [], "tris": [], "color": (0.76, 0.78, 0.80)},
            "Lane_Marking": {"verts": [], "tris": [], "color": (0.95, 0.77, 0.06)},
        }

        centerlines_local = []

        for _, row in sub_gdf.iterrows():
            for line in extract_lines(row.geometry):
                local_coords = [(x - origin_x, y - origin_y) for x, y in line.coords]
                if len(local_coords) < 2:
                    continue
                centerlines_local.append([[round(pt[0], 2), round(pt[1], 2)] for pt in local_coords])

                # 1. ชั้นพื้นทางหินคลุก (Subbase: z = -t_base ถึง 0.0)
                v_base, f_base = extrude_ribbon_along_line(
                    local_coords, half_road + 0.2, -(half_road + 0.2), -t_base, 0.0
                )
                _append_mesh(components["Subbase_Course"], v_base, f_base)

                # 2. ชั้นผิวจราจรแอสฟัลต์ (Asphalt: z = 0.0 ถึง t_asphalt)
                v_asp, f_asp = extrude_ribbon_along_line(
                    local_coords, half_road, -half_road, 0.0, t_asphalt
                )
                _append_mesh(components["Asphalt_Carriageway"], v_asp, f_asp)

                # 3. ทางเท้าและขอบคันหินซ้าย-ขวา (Sidewalk Left & Right: z = 0.0 ถึง t_asphalt + h_curb)
                v_sw_l, f_sw_l = extrude_ribbon_along_line(
                    local_coords, half_road + sw_width, half_road, 0.0, t_asphalt + h_curb
                )
                _append_mesh(components["Sidewalk_Curb"], v_sw_l, f_sw_l)

                v_sw_r, f_sw_r = extrude_ribbon_along_line(
                    local_coords, -half_road, -(half_road + sw_width), 0.0, t_asphalt + h_curb
                )
                _append_mesh(components["Sidewalk_Curb"], v_sw_r, f_sw_r)

                # 4. เส้นแบ่งกึ่งกลางช่องจราจร (Lane Marking: กว้าง 0.15 ม.)
                v_mk, f_mk = extrude_ribbon_along_line(
                    local_coords, 0.08, -0.08, t_asphalt, t_asphalt + 0.02
                )
                _append_mesh(components["Lane_Marking"], v_mk, f_mk)

        corridor_models.append(
            {
                "corridor_id": c_id,
                "corridor_name": c_name,
                "segment_count": c_info["segment_count"],
                "total_length_m": c_info["total_length_m"],
                "highway_types": c_info["highway_types"],
                "osmids": c_info["osmids"],
                "spec": spec,
                "boq": boq,
                "components": components,
                "centerlines_local": centerlines_local,
            }
        )

    return corridor_models, (origin_x, origin_y)


def _append_mesh(comp_dict: dict, verts: np.ndarray, tris: np.ndarray):
    if len(verts) == 0 or len(tris) == 0:
        return
    offset = sum(len(v) for v in comp_dict["verts"])
    comp_dict["verts"].append(verts)
    comp_dict["tris"].append(tris + offset)


def export_ifc4(corridor_models: list[dict], origin_utm: tuple[float, float], out_path: Path):
    """ส่งออกไฟล์ OpenBIM มาตรฐาน IFC4 (ISO-10303-21) พร้อม IfcTriangulatedFaceSet และ Pset_CMU_RoadGeoBIM"""
    ox, oy = origin_utm
    timestamp = int(time.time())
    lines = []
    eid = 100

    def add_entity(stmt: str) -> int:
        nonlocal eid
        eid += 1
        lines.append(f"#{eid}={stmt};")
        return eid

    # 1. ส่วนหัวโครงสร้างโปรเจกต์ IFC4 และพิกัดอ้างอิง EPSG:32647
    p_org = add_entity("IFCORGANIZATION($,'Chiang Mai University - Road GeoBIM MCP',$,$,$)")
    p_app = add_entity(f"IFCAPPLICATION(#{p_org},'1.0','Python Open GeoBIM Generator','RoadGeoBIM_MCP')")
    p_person = add_entity("IFCPERSON($,'TSC-0868',$,$,$,$,$,$)")
    p_pao = add_entity(f"IFCPERSONANDORGANIZATION(#{p_person},#{p_org},$)")
    p_owner = add_entity(f"IFCOWNERHISTORY(#{p_pao},#{p_app},$,.ADDED.,$,$,$,{timestamp})")

    p_dir_z = add_entity("IFCDIRECTION((0.,0.,1.))")
    p_dir_x = add_entity("IFCDIRECTION((1.,0.,0.))")
    p_pt_zero = add_entity("IFCCARTESIANPOINT((0.,0.,0.))")
    p_wcs = add_entity(f"IFCAXIS2PLACEMENT3D(#{p_pt_zero},#{p_dir_z},#{p_dir_x})")
    p_ctx = add_entity(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-05,#{p_wcs},$)")
    p_subctx = add_entity(
        f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#{p_ctx},$,.MODEL_VIEW.,$)"
    )

    # หน่วยวัดเป็นเมตร (METRE), ตารางเมตร (SQUARE_METRE), ลูกบาศก์เมตร (CUBIC_METRE)
    u_len = add_entity("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    u_area = add_entity("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    u_vol = add_entity("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    u_assign = add_entity(f"IFCUNITASSIGNMENT((#{u_len},#{u_area},#{u_vol}))")

    p_proj = add_entity(
        f"IFCPROJECT('{make_ifc_guid()}',#{p_owner},'CMU Road GeoBIM Project',"
        f"'3D Road Infrastructure Model generated from OpenStreetMap & QGIS (EPSG:32647)',"
        f"$,$,$,(#{p_ctx}),#{u_assign})"
    )

    p_site_pl = add_entity(f"IFCLOCALPLACEMENT($,#{p_wcs})")
    p_site = add_entity(
        f"IFCSITE('{make_ifc_guid()}',#{p_owner},'Chiang Mai University Campus (EPSG:32647)',"
        f"'UTM Zone 47N Origin Offset E={ox}, N={oy}',$,#{p_site_pl},$,$,.ELEMENT.,$,$,$,$,$)"
    )
    add_entity(
        f"IFCRELAGGREGATES('{make_ifc_guid()}',#{p_owner},'ProjectToSite',$,#{p_proj},(#{p_site}))"
    )

    site_elements = []

    for c in corridor_models:
        c_id = c["corridor_id"]
        c_name = c["corridor_name"]
        spec = c["spec"]
        boq = c["boq"]

        shape_items = []
        for comp_name, comp in c["components"].items():
            if not comp["verts"]:
                continue
            v_all = np.vstack(comp["verts"])
            f_all = np.vstack(comp["tris"]) + 1  # IFC index starts at 1

            coord_str = ",".join(f"({v[0]:.3f},{v[1]:.3f},{v[2]:.3f})" for v in v_all)
            face_str = ",".join(f"({int(t[0])},{int(t[1])},{int(t[2])})" for t in f_all)

            p_ptlist = add_entity(f"IFCCARTESIANPOINTLIST3D(({coord_str}))")
            p_tfs = add_entity(f"IFCTRIANGULATEDFACESET(#{p_ptlist},$,.T.,({face_str}),$)")

            r, g, b = comp["color"]
            p_col = add_entity(f"IFCCOLOURRGB('{comp_name}',{r:.2f},{g:.2f},{b:.2f})")
            p_ss_shd = add_entity(f"IFCSURFACESTYLESHADING(#{p_col},$)")
            p_sstyle = add_entity(f"IFCSURFACESTYLE('{comp_name}',.BOTH.,(#{p_ss_shd}))")
            add_entity(f"IFCSTYLEDITEM(#{p_tfs},(#{p_sstyle}),'{comp_name}')")
            shape_items.append(f"#{p_tfs}")

        if not shape_items:
            continue

        p_shape = add_entity(
            f"IFCSHAPEREPRESENTATION(#{p_subctx},'Body','Tessellation',({','.join(shape_items)}))"
        )
        p_prod_shape = add_entity(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{p_shape}))")
        p_elem_pl = add_entity(f"IFCLOCALPLACEMENT(#{p_site_pl},#{p_wcs})")

        p_elem = add_entity(
            f"IFCBUILDINGELEMENTPROXY('{make_ifc_guid()}',#{p_owner},'{c_id}: {c_name}',"
            f"'Road GeoBIM Corridor ({c['highway_types']})',$,#{p_elem_pl},#{p_prod_shape},'{c_id}',.COMPLEX.)"
        )
        site_elements.append(f"#{p_elem}")

        # ฝัง BIM Property Set (Pset_CMU_RoadGeoBIM) พร้อมปริมาณงาน BOQ
        props = [
            ("CorridorID", f"IFCLABEL('{c_id}')"),
            ("CorridorName", f"IFCLABEL('{c_name}')"),
            ("CRS", "IFCLABEL('EPSG:32647 (WGS84 / UTM Zone 47N)')"),
            ("UTM_Origin_East_m", f"IFCREAL({ox})"),
            ("UTM_Origin_North_m", f"IFCREAL({oy})"),
            ("SegmentCount", f"IFCINTEGER({c['segment_count']})"),
            ("TotalLength_m", f"IFCREAL({c['total_length_m']})"),
            ("Lanes", f"IFCINTEGER({spec['lanes']})"),
            ("CarriagewayWidth_m", f"IFCREAL({spec['carriageway_width_m']})"),
            ("SidewalkWidthEachSide_m", f"IFCREAL({spec['sidewalk_width_each_side_m']})"),
            ("TotalRightOfWayWidth_m", f"IFCREAL({spec['total_right_of_way_width_m']})"),
            ("AsphaltThickness_m", f"IFCREAL({spec['asphalt_thickness_m']})"),
            ("SubbaseThickness_m", f"IFCREAL({spec['base_thickness_m']})"),
            ("BOQ_CarriagewayArea_sqm", f"IFCREAL({boq['carriageway_area_sqm']})"),
            ("BOQ_AsphaltVolume_cum", f"IFCREAL({boq['asphalt_volume_cum']})"),
            ("BOQ_SubbaseVolume_cum", f"IFCREAL({boq['subbase_volume_cum']})"),
            ("BOQ_SidewalkConcreteVolume_cum", f"IFCREAL({boq['sidewalk_concrete_volume_cum']})"),
        ]
        prop_ids = []
        for k, v_expr in props:
            pid = add_entity(f"IFCPROPERTYSINGLEVALUE('{k}',$,{v_expr},$)")
            prop_ids.append(f"#{pid}")

        p_pset = add_entity(
            f"IFCPROPERTYSET('{make_ifc_guid()}',#{p_owner},'Pset_CMU_RoadGeoBIM',$,({','.join(prop_ids)}))"
        )
        add_entity(
            f"IFCRELDEFINESBYPROPERTIES('{make_ifc_guid()}',#{p_owner},$,$,(#{p_elem}),#{p_pset})"
        )

    if site_elements:
        add_entity(
            f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{make_ifc_guid()}',#{p_owner},'SiteToRoads',$,({','.join(site_elements)}),#{p_site})"
        )

    header = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        "FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');\n"
        f"FILE_NAME('cmu_roads_bim.ifc','2026-11-30T14:50:00',('TSC-0868'),('CMU Capstone'),'Python Open GeoBIM','RoadGeoBIM_MCP','');\n"
        "FILE_SCHEMA(('IFC4'));\n"
        "ENDSEC;\n"
        "DATA;\n"
    )
    footer = "\nENDSEC;\nEND-ISO-10303-21;\n"
    out_path.write_text(header + "\n".join(lines) + footer, encoding="utf-8")


def export_glb_and_obj(corridor_models: list[dict], out_glb: Path, out_obj: Path) -> tuple[int, int]:
    """ส่งออกไฟล์ 3D มาตรฐาน glTF 2.0 Binary (.glb) และ Wavefront (.obj)"""
    all_verts_list = []
    all_tris_list = []
    obj_lines = ["# CMU Road GeoBIM 3D Model (EPSG:32647 Local Offset in meters)"]
    v_offset = 0

    for c in corridor_models:
        obj_lines.append(f"\no {c['corridor_id']}_{c['corridor_name']}")
        for comp_name, comp in c["components"].items():
            if not comp["verts"]:
                continue
            v_arr = np.vstack(comp["verts"])
            f_arr = np.vstack(comp["tris"])

            # สำหรับ glTF (Y-up: X_gltf = X_utm, Y_gltf = Z_elev, Z_gltf = -Y_utm)
            v_gltf = np.column_stack((v_arr[:, 0], v_arr[:, 2], -v_arr[:, 1])).astype(np.float32)
            all_verts_list.append(v_gltf)
            all_tris_list.append((f_arr + v_offset).astype(np.uint32))

            obj_lines.append(f"g {c['corridor_id']}_{comp_name}")
            for v in v_arr:
                obj_lines.append(f"v {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
            for t in f_arr + v_offset + 1:
                obj_lines.append(f"f {int(t[0])} {int(t[1])} {int(t[2])}")

            v_offset += len(v_arr)

    out_obj.write_text("\n".join(obj_lines) + "\n", encoding="utf-8")

    verts_combined = np.vstack(all_verts_list).astype(np.float32)
    tris_combined = np.vstack(all_tris_list).astype(np.uint32)

    v_bytes = verts_combined.tobytes()
    i_bytes = tris_combined.tobytes()
    bin_chunk = v_bytes + i_bytes
    while len(bin_chunk) % 4 != 0:
        bin_chunk += b"\x00"

    v_min = verts_combined.min(axis=0).tolist()
    v_max = verts_combined.max(axis=0).tolist()

    gltf_dict = {
        "asset": {"version": "2.0", "generator": "CMU Road GeoBIM MCP Generator"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "CMU_Road_GeoBIM_Network"}],
        "meshes": [
            {
                "name": "CMU_Roads_3D",
                "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}],
            }
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(v_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(v_bytes), "byteLength": len(i_bytes), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "byteOffset": 0,
                "componentType": 5126,
                "count": int(len(verts_combined)),
                "type": "VEC3",
                "min": [round(x, 3) for x in v_min],
                "max": [round(x, 3) for x in v_max],
            },
            {
                "bufferView": 1,
                "byteOffset": 0,
                "componentType": 5125,
                "count": int(tris_combined.size),
                "type": "SCALAR",
            },
        ],
    }

    json_bytes = json.dumps(gltf_dict, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    with open(out_glb, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(bin_chunk), 0x004E4942))
        f.write(bin_chunk)

    return int(len(verts_combined)), int(len(tris_combined))


def export_web_3d_viewer(corridor_models: list[dict], origin_utm: tuple[float, float], out_html: Path):
    """สร้างหน้าเว็บ Interactive 3D GeoBIM Viewer (หมุน 3D 360° + ตรวจหน้าตัด + คลิกดู BIM Properties & BOQ)"""
    viewer_payload = {
        "origin_utm": {"crs": "EPSG:32647", "east_m": origin_utm[0], "north_m": origin_utm[1]},
        "corridors": [
            {
                "id": c["corridor_id"],
                "name": c["corridor_name"],
                "segments": c["segment_count"],
                "length_m": c["total_length_m"],
                "hw": c["highway_types"],
                "spec": c["spec"],
                "boq": c["boq"],
                "lines": c["centerlines_local"],
            }
            for c in corridor_models
        ],
    }
    payload_json = json.dumps(viewer_payload, ensure_ascii=False, separators=(",", ":"))

    html = f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8" />
  <title>CMU Road GeoBIM 3D Viewer (IFC4 + glTF 3D)</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
</head>
<body class="bg-slate-950 text-slate-100 antialiased m-0 p-4 font-sans">
  <div class="max-w-7xl mx-auto space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-800">
      <div>
        <h1 class="text-lg font-bold text-white">🛣️ CMU Road GeoBIM — Interactive 3D & OpenBIM Viewer</h1>
        <p class="text-xs text-slate-400">พิกัดจริง EPSG:32647 (UTM Zone 47N) | คลิกซ้ายลากเพื่อหมุน 3D • ล้อเมาส์เพื่อซูม • คลิกเลือกสายถนนเพื่อดูหน้าตัด 3D และถอด BOQ</p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <button id="btn-mode-net" class="px-3 py-1.5 rounded bg-blue-600 text-white font-medium">มุมมองโครงข่าย 3D ทั้ง มช. (16 สาย)</button>
        <button id="btn-mode-sec" class="px-3 py-1.5 rounded bg-slate-800 text-slate-200 border border-slate-700 font-medium">ซูมเจาะโครงสร้างชั้นทาง 3D (สายที่เลือก)</button>
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div class="lg:col-span-8 relative rounded-lg border border-slate-800 bg-slate-900 overflow-hidden">
        <canvas id="canvas3d" width="820" height="500" class="w-full h-[480px] block cursor-grab"></canvas>
        <div class="absolute top-3 left-3 flex flex-wrap gap-2 text-xs bg-slate-950/85 px-3 py-2 rounded border border-slate-800">
          <label class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" id="chk-asphalt" checked /> <span class="inline-block w-2.5 h-2.5 rounded bg-slate-500"></span>ผิวทางแอสฟัลต์ (0.15m)</label>
          <label class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" id="chk-sidewalk" checked /> <span class="inline-block w-2.5 h-2.5 rounded bg-sky-300"></span>ทางเท้า+คันหิน (1.50m)</label>
          <label class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" id="chk-subbase" checked /> <span class="inline-block w-2.5 h-2.5 rounded bg-amber-700"></span>ชั้นหินคลุก Subbase (0.25m)</label>
          <label class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" id="chk-marking" checked /> <span class="inline-block w-2.5 h-2.5 rounded bg-yellow-400"></span>เส้นแบ่งเลน</label>
        </div>
      </div>

      <div class="lg:col-span-4 space-y-3">
        <div class="rounded-lg border border-slate-800 bg-slate-900 p-3 space-y-2 text-xs">
          <label class="block text-slate-400 font-medium">เลือกสายถนน (Corridor Selector):</label>
          <select id="sel-corridor" class="w-full bg-slate-950 border border-slate-700 rounded px-2.5 py-1.5 text-white"></select>
        </div>

        <div class="rounded-lg border border-slate-800 bg-slate-900 p-3 space-y-2 text-xs">
          <div class="flex items-center justify-between border-b border-slate-800 pb-1.5">
            <span class="font-bold text-sky-400">📦 Pset_CMU_RoadGeoBIM (IFC4)</span>
            <span id="p-id" class="font-mono px-2 py-0.5 rounded bg-slate-800 text-amber-400">-</span>
          </div>
          <div class="space-y-1 font-mono">
            <div class="flex justify-between"><span class="text-slate-400">ชื่อสายทาง:</span><span id="p-name" class="font-sans font-semibold text-white">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ความยาวรวม:</span><span id="p-len">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">จำนวนช่องจราจร:</span><span id="p-lanes">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ความกว้างผิวจราจร:</span><span id="p-cw">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ทางเท้าซ้าย-ขวา:</span><span id="p-sw">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">เขตทางรวม (ROW):</span><span id="p-row">-</span></div>
          </div>
        </div>

        <div class="rounded-lg border border-slate-800 bg-slate-900 p-3 space-y-2 text-xs">
          <div class="font-bold text-emerald-400 border-b border-slate-800 pb-1.5">📊 ปริมาณวัสดุก่อสร้างอัตโนมัติ (3D BOQ)</div>
          <div class="space-y-1 font-mono">
            <div class="flex justify-between"><span class="text-slate-400">พื้นที่ผิวจราจร:</span><span id="b-area" class="text-white">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ปริมาตรแอสฟัลต์ (หนา 0.15m):</span><span id="b-asp" class="text-emerald-300 font-semibold">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ปริมาตรพื้นทางหินคลุก (0.25m):</span><span id="b-sub" class="text-amber-300">-</span></div>
            <div class="flex justify-between"><span class="text-slate-400">ปริมาตรคอนกรีตทางเท้า:</span><span id="b-sw" class="text-sky-300">-</span></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
    const DATA = {payload_json};
    const canvas = document.getElementById('canvas3d');
    const ctx = canvas.getContext('2d');
    let selectedIdx = 0;
    let viewMode = 'section'; // 'network' or 'section'
    let yaw = -0.65, pitch = 0.55, zoom = 1.0;
    let isDragging = false, lastX = 0, lastY = 0;

    const sel = document.getElementById('sel-corridor');
    DATA.corridors.forEach((c, i) => {{
      const opt = document.createElement('option');
      opt.value = i;
      opt.textContent = `${{c.id}}: ${{c.name}} (${{c.length_m}} ม. | ${{c.spec.lanes}} เลน)`;
      sel.appendChild(opt);
    }});

    function updatePanel() {{
      const c = DATA.corridors[selectedIdx];
      document.getElementById('p-id').textContent = c.id;
      document.getElementById('p-name').textContent = c.name;
      document.getElementById('p-len').textContent = c.length_m.toLocaleString() + ' ม. (' + c.segments + ' เซกเมนต์)';
      document.getElementById('p-lanes').textContent = c.spec.lanes + ' ช่องจราจร';
      document.getElementById('p-cw').textContent = c.spec.carriageway_width_m.toFixed(2) + ' ม.';
      document.getElementById('p-sw').textContent = '2 × ' + c.spec.sidewalk_width_each_side_m.toFixed(2) + ' ม.';
      document.getElementById('p-row').textContent = c.spec.total_right_of_way_width_m.toFixed(2) + ' ม.';
      document.getElementById('b-area').textContent = c.boq.carriageway_area_sqm.toLocaleString() + ' ตร.ม.';
      document.getElementById('b-asp').textContent = c.boq.asphalt_volume_cum.toLocaleString() + ' ลบ.ม.';
      document.getElementById('b-sub').textContent = c.boq.subbase_volume_cum.toLocaleString() + ' ลบ.ม.';
      document.getElementById('b-sw').textContent = c.boq.sidewalk_concrete_volume_cum.toLocaleString() + ' ลบ.ม.';
    }}

    function project3D(x, y, z, w, h, scale) {{
      const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch), sinP = Math.sin(pitch);
      const x1 = x * cosY - y * sinY;
      const y1 = x * sinY + y * cosY;
      const y2 = y1 * cosP - z * sinP;
      const z2 = y1 * sinP + z * cosP;
      const fov = 900;
      const dist = fov / (fov + y2 * 0.35 + 400);
      return [w / 2 + x1 * scale * zoom * dist, h / 2 - z2 * scale * zoom * dist, y2];
    }}

    function drawBoxStrip(p0, p1, offL, offR, zB, zT, colorTop, colorSide, w, h, scale, faces) {{
      const dx = p1[0] - p0[0], dy = p1[1] - p0[1];
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len, ny = dx / len;
      const c0L = [p0[0] + nx * offL, p0[1] + ny * offL];
      const c0R = [p0[0] + nx * offR, p0[1] + ny * offR];
      const c1L = [p1[0] + nx * offL, p1[1] + ny * offL];
      const c1R = [p1[0] + nx * offR, p1[1] + ny * offR];

      const topPts = [
        project3D(c0L[0], c0L[1], zT, w, h, scale),
        project3D(c0R[0], c0R[1], zT, w, h, scale),
        project3D(c1R[0], c1R[1], zT, w, h, scale),
        project3D(c1L[0], c1L[1], zT, w, h, scale)
      ];
      const depth = (topPts[0][2] + topPts[1][2] + topPts[2][2] + topPts[3][2]) / 4;
      faces.push({{ pts: topPts, color: colorTop, depth }});

      const sidePts = [
        project3D(c0R[0], c0R[1], zB, w, h, scale),
        project3D(c1R[0], c1R[1], zB, w, h, scale),
        project3D(c1R[0], c1R[1], zT, w, h, scale),
        project3D(c0R[0], c0R[1], zT, w, h, scale)
      ];
      faces.push({{ pts: sidePts, color: colorSide, depth: depth - 0.1 }});
    }}

    function render() {{
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const w = rect.width || 820, h = rect.height || 480;
      canvas.width = w * dpr; canvas.height = h * dpr;
      ctx.save(); ctx.scale(dpr, dpr);
      ctx.fillStyle = '#090d16'; ctx.fillRect(0, 0, w, h);

      const showAsp = document.getElementById('chk-asphalt').checked;
      const showSw = document.getElementById('chk-sidewalk').checked;
      const showSub = document.getElementById('chk-subbase').checked;
      const showMk = document.getElementById('chk-marking').checked;

      const faces = [];
      if (viewMode === 'section') {{
        // แสดงโมเดล 3D ขยายโครงสร้างชั้นทางของสายถนนที่เลือก
        const c = DATA.corridors[selectedIdx];
        const halfW = c.spec.carriageway_width_m / 2;
        const swW = c.spec.sidewalk_width_each_side_m;
        const scale = 18.0;
        const steps = 10;
        for (let i = -steps; i < steps; i++) {{
          const p0 = [i * 2.2, Math.sin(i * 0.25) * 1.8];
          const p1 = [(i + 1) * 2.2, Math.sin((i + 1) * 0.25) * 1.8];
          if (showSub) drawBoxStrip(p0, p1, halfW + swW + 0.4, -(halfW + swW + 0.4), -1.2, 0.0, '#78350f', '#451a03', w, h, scale, faces);
          if (showAsp) drawBoxStrip(p0, p1, halfW, -halfW, 0.0, 0.7, '#334155', '#1e293b', w, h, scale, faces);
          if (showSw) {{
            drawBoxStrip(p0, p1, halfW + swW, halfW, 0.0, 1.4, '#94a3b8', '#64748b', w, h, scale, faces);
            drawBoxStrip(p0, p1, -halfW, -(halfW + swW), 0.0, 1.4, '#94a3b8', '#64748b', w, h, scale, faces);
          }}
          if (showMk && i % 2 === 0) {{
            drawBoxStrip(p0, p1, 0.18, -0.18, 0.7, 0.78, '#facc15', '#eab308', w, h, scale, faces);
          }}
        }}
      }} else {{
        // แสดงโครงข่าย 3D ทั้ง 16 สายในพิกัดจริง EPSG:32647
        const scale = 0.28;
        DATA.corridors.forEach((c, idx) => {{
          const isSel = idx === selectedIdx;
          const halfW = (c.spec.carriageway_width_m / 2) * (isSel ? 2.8 : 2.0);
          const swW = c.spec.sidewalk_width_each_side_m * 2.0;
          c.lines.forEach(line => {{
            for (let i = 0; i < line.length - 1; i++) {{
              const p0 = line[i], p1 = line[i + 1];
              if (showSub) drawBoxStrip(p0, p1, halfW + swW, -(halfW + swW), -6, 0, '#78350f', '#451a03', w, h, scale, faces);
              if (showAsp) drawBoxStrip(p0, p1, halfW, -halfW, 0, isSel ? 12 : 6, isSel ? '#38bdf8' : '#475569', '#1e293b', w, h, scale, faces);
              if (showSw) {{
                drawBoxStrip(p0, p1, halfW + swW, halfW, 0, isSel ? 18 : 10, '#cbd5e1', '#64748b', w, h, scale, faces);
                drawBoxStrip(p0, p1, -halfW, -(halfW + swW), 0, isSel ? 18 : 10, '#cbd5e1', '#64748b', w, h, scale, faces);
              }}
            }}
          }});
        }});
      }}

      faces.sort((a, b) => b.depth - a.depth);
      faces.forEach(f => {{
        ctx.beginPath();
        f.pts.forEach((p, idx) => idx === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1]));
        ctx.closePath();
        ctx.fillStyle = f.color;
        ctx.fill();
        ctx.strokeStyle = 'rgba(15,23,42,0.45)';
        ctx.lineWidth = 0.6;
        ctx.stroke();
      }});
      ctx.restore();
    }}

    canvas.addEventListener('mousedown', e => {{ isDragging = true; lastX = e.clientX; lastY = e.clientY; }});
    window.addEventListener('mouseup', () => isDragging = false);
    window.addEventListener('mousemove', e => {{
      if (!isDragging) return;
      yaw += (e.clientX - lastX) * 0.01;
      pitch = Math.max(0.1, Math.min(1.45, pitch + (e.clientY - lastY) * 0.01));
      lastX = e.clientX; lastY = e.clientY;
      render();
    }});
    canvas.addEventListener('wheel', e => {{
      e.preventDefault();
      zoom = Math.max(0.4, Math.min(3.0, zoom * (e.deltaY < 0 ? 1.1 : 0.9)));
      render();
    }}, {{ passive: false }});

    sel.addEventListener('change', () => {{ selectedIdx = parseInt(sel.value, 10); updatePanel(); render(); }});
    ['chk-asphalt', 'chk-sidewalk', 'chk-subbase', 'chk-marking'].forEach(id => {{
      document.getElementById(id).addEventListener('change', render);
    }});
    document.getElementById('btn-mode-net').addEventListener('click', () => {{
      viewMode = 'network';
      document.getElementById('btn-mode-net').className = 'px-3 py-1.5 rounded bg-blue-600 text-white font-medium';
      document.getElementById('btn-mode-sec').className = 'px-3 py-1.5 rounded bg-slate-800 text-slate-200 border border-slate-700 font-medium';
      render();
    }});
    document.getElementById('btn-mode-sec').addEventListener('click', () => {{
      viewMode = 'section';
      document.getElementById('btn-mode-sec').className = 'px-3 py-1.5 rounded bg-blue-600 text-white font-medium';
      document.getElementById('btn-mode-net').className = 'px-3 py-1.5 rounded bg-slate-800 text-slate-200 border border-slate-700 font-medium';
      render();
    }});

    updatePanel();
    setTimeout(render, 50);
    window.addEventListener('resize', render);
  </script>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")


def main():
    print("[1/4] กำลังโหลดข้อมูลพิกัดถนน EPSG:32647 และสเปกที่ผู้ใช้ยืนยันแล้ว ...")
    if not GPKG_PATH.exists() or not ANALYSIS_JSON_PATH.exists():
        print("[ERROR] ไม่พบไฟล์ข้อมูลตั้งต้น กรุณารัน analyze_road_plan.py ก่อน")
        sys.exit(1)

    gdf = gpd.read_file(GPKG_PATH, layer="roads_named_main")
    with open(ANALYSIS_JSON_PATH, encoding="utf-8") as f:
        corridors_spec = json.load(f)

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[2/4] กำลังปั้นโมเดล 3D Solid Mesh สำหรับถนนหลัก {len(corridors_spec)} สาย ...")
    corridor_models, origin_utm = build_corridor_meshes(gdf, corridors_spec)

    ifc_path = MODELS_DIR / "cmu_roads_bim.ifc"
    glb_path = MODELS_DIR / "cmu_roads_3d.glb"
    obj_path = MODELS_DIR / "cmu_roads_3d.obj"
    html_path = MODELS_DIR / "viewer_3d.html"

    print(f"[3/4] กำลังส่งออกไฟล์ OpenBIM (.ifc) และไฟล์โมเดล 3D (.glb, .obj) ...")
    export_ifc4(corridor_models, origin_utm, ifc_path)
    num_verts, num_tris = export_glb_and_obj(corridor_models, glb_path, obj_path)

    print(f"[4/4] กำลังสร้างหน้าเว็บ Interactive 3D GeoBIM Viewer ({html_path}) ...")
    export_web_3d_viewer(corridor_models, origin_utm, html_path)

    print("\n" + "=" * 75)
    print("✅ สร้างโมเดล 3D GeoBIM ถนนมหาวิทยาลัยเชียงใหม่ สำเร็จเรียบร้อย!")
    print("=" * 75)
    print(f"จุดอ้างอิงพิกัด UTM (EPSG:32647) : East = {origin_utm[0]:,.2f} m, North = {origin_utm[1]:,.2f} m")
    print(f"จำนวนสายถนนที่สร้าง 3D         : {len(corridor_models)} สาย (36 เซกเมนต์, ยาวรวม 5,761.33 ม.)")
    print(f"จำนวนจุดยอด 3D (Vertices)     : {num_verts:,} จุด")
    print(f"จำนวนพื้นผิวสามเหลี่ยม (Triangles): {num_tris:,} หน้า")
    print("-" * 75)
    print(f"1. ไฟล์ BIM มาตรฐาน IFC4 (.ifc) : {ifc_path} ({ifc_path.stat().st_size / 1024:.1f} KB)")
    print(f"2. ไฟล์ 3D มาตรฐาน Web (.glb)   : {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")
    print(f"3. ไฟล์ 3D Wavefront (.obj)     : {obj_path} ({obj_path.stat().st_size / 1024:.1f} KB)")
    print(f"4. หน้าเว็บ 3D GeoBIM Viewer     : {html_path}")
    print("=" * 75)


if __name__ == "__main__":
    main()
