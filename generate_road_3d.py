"""
generate_road_3d.py (High-Detail Engineering & Visual Realism Upgrade - LOD 350)
สร้างโมเดลถนน 3 มิติ (Python Open GeoBIM) ความละเอียดสูงตามมาตรฐานวิศวกรรมทาง
จากข้อมูลพิกัดจริง EPSG:32647 และสเปกที่อนุมัติใน output/road_plan_analysis.json

องค์ประกอบ 3D ที่สร้างในไฟล์ .ifc, .glb, .obj (7 ชั้นโครงสร้าง):
1. Asphalt_Wearing_Course  : ชั้นผิวจราจรแอสฟัลต์ชั้นบน (หนา 0.05 ม.) พร้อมความลาดเอียงระบายน้ำ (Camber 2.5%)
2. Asphalt_Binder_Course   : ชั้นแอสฟัลต์รองพื้น (หนา 0.10 ม.)
3. Crushed_Rock_Base       : ชั้นพื้นทางหินคลุก (หนา 0.20 ม.)
4. Subbase_Embankment      : ชั้นรองพื้นทางลูกรังบดอัด (หนา 0.25 ม.) พร้อมลาดคันทาง (Slope 1:1.5)
5. Concrete_Gutter_Drain   : รางระบายน้ำ ค.ส.ล. ซ้าย-ขวา (กว้างข้างละ 0.40 ม.)
6. Curb_And_Sidewalk       : ขอบคันหินลบมุม + ทางเท้าปูกระเบื้อง + แนวเบรลล์บล็อก (กว้างข้างละ 1.50 ม. สูง 0.18 ม.)
7. Markings_And_Poles      : เส้นแบ่งเลนสีเหลือง, เส้นขาวขอบทางซ้าย-ขวา (Edge Lines), และเสาไฟส่องสว่างทุกระยะ 25 ม.
"""

import json
import math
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
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    return []


def chaikin_smooth_coords(coords: list[tuple[float, float]], iterations: int = 2) -> list[tuple[float, float]]:
    """ปรับเส้นโค้งถนนให้เนียนสมจริงด้วย Chaikin Corner-Cutting Spline"""
    pts = list(coords)
    if len(pts) < 3:
        return pts
    for _ in range(iterations):
        new_pts = [pts[0]]
        for i in range(len(pts) - 1):
            p0 = pts[i]
            p1 = pts[i + 1]
            dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if dist < 2.0:
                new_pts.append(p1)
                continue
            q = (0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1])
            r = (0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1])
            new_pts.extend([q, r])
        new_pts.append(pts[-1])
        pts = new_pts
    return pts


def compute_station_normals(pts: np.ndarray) -> np.ndarray:
    """คำนวณเวกเตอร์ตั้งฉาก (Miter Normal) ที่แต่ละจุดของเส้น Centerline"""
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
            dot = max(0.4, float(np.dot(avg_n, seg_normals[i])))
            normals[i] = avg_n / dot
    return normals


def extrude_profile_along_line(
    coords: list[tuple[float, float]],
    profile_2d: list[tuple[float, float]],
) -> tuple[np.ndarray, np.ndarray]:
    """
    สร้าง 3D Solid Mesh ด้วยการกวาดหน้าตัด 2D (profile_2d = [(offset_m, z_m), ...])
    ไปตามแนวเส้นถนนที่ผ่านการปรับโค้ง Smooth Spline แล้ว
    """
    pts = np.array(coords, dtype=np.float64)
    if len(pts) < 2:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    diffs = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    keep = np.concatenate(([True], diffs > 0.08))
    pts = pts[keep]
    if len(pts) < 2:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    normals = compute_station_normals(pts)
    n_pts = len(pts)
    m_prof = len(profile_2d)

    verts = []
    for i in range(n_pts):
        px, py = pts[i]
        nx, ny = normals[i]
        for off, z in profile_2d:
            verts.append([px + nx * off, py + ny * off, z])

    verts_arr = np.array(verts, dtype=np.float32)
    tris = []

    for i in range(n_pts - 1):
        b0 = i * m_prof
        b1 = (i + 1) * m_prof
        for j in range(m_prof):
            jn = (j + 1) % m_prof
            tris.append([b0 + j, b1 + j, b1 + jn])
            tris.append([b0 + j, b1 + jn, b0 + jn])

    # ปิดหน้าตัดหัว-ท้าย (Start & End Caps)
    for j in range(1, m_prof - 1):
        tris.append([0, j + 1, j])
    last = (n_pts - 1) * m_prof
    for j in range(1, m_prof - 1):
        tris.append([last, last + j, last + j + 1])

    return verts_arr, np.array(tris, dtype=np.int32)


def build_streetlight_pole_mesh(x: float, y: float, nx: float, ny: float, z_base: float) -> tuple[np.ndarray, np.ndarray]:
    """สร้างโมเดล 3D เสาไฟส่องสว่างกิ่งโค้งพร้อมโคมไฟ LED"""
    # เสาตั้งสูง 6.5 ม. + กิ่งยื่นเข้าหาผิวจราจร 1.8 ม.
    r = 0.09
    h = 6.5
    arm = 1.8
    verts = np.array(
        [
            [x - r, y - r, z_base],
            [x + r, y - r, z_base],
            [x + r, y + r, z_base],
            [x - r, y + r, z_base],
            [x - r, y - r, z_base + h],
            [x + r, y - r, z_base + h],
            [x + r, y + r, z_base + h],
            [x - r, y + r, z_base + h],
            # ปลายกิ่งโคมไฟยื่นเข้าถนน
            [x + nx * arm - 0.15, y + ny * arm - 0.15, z_base + h + 0.3],
            [x + nx * arm + 0.15, y + ny * arm - 0.15, z_base + h + 0.3],
            [x + nx * arm + 0.15, y + ny * arm + 0.15, z_base + h + 0.45],
            [x + nx * arm - 0.15, y + ny * arm + 0.15, z_base + h + 0.45],
        ],
        dtype=np.float32,
    )
    tris = np.array(
        [
            [0, 1, 5], [0, 5, 4],
            [1, 2, 6], [1, 6, 5],
            [2, 3, 7], [2, 7, 6],
            [3, 0, 4], [3, 4, 7],
            [4, 5, 9], [4, 9, 8],
            [5, 6, 10], [5, 10, 9],
            [6, 7, 11], [6, 11, 10],
            [7, 4, 8], [7, 8, 11],
            [8, 9, 10], [8, 10, 11],
        ],
        dtype=np.int32,
    )
    return verts, tris


def build_corridor_meshes(gdf: gpd.GeoDataFrame, corridors_spec: list[dict]):
    """สร้างโมเดล 3D ความละเอียดสูง 7 ชั้นโครงสร้างวิศวกรรมทางสำหรับทุกสายถนน"""
    gdf["osmid_str"] = gdf["osmid"].astype(str)

    bounds = gdf.total_bounds
    origin_x = round(float((bounds[0] + bounds[2]) / 2.0), 2)
    origin_y = round(float((bounds[1] + bounds[3]) / 2.0), 2)

    corridor_models = []

    for c_info in corridors_spec:
        c_name = c_info["corridor_name"]
        c_id = c_info["corridor_id"]
        spec = c_info["recommended_spec"]
        boq = c_info["estimated_boq"]
        target_osmids = set(str(x) for x in c_info.get("osmids", []))

        half_road = float(spec["carriageway_width_m"]) / 2.0
        gutter_w = 0.40  # รางระบายน้ำ ค.ส.ล. กว้างข้างละ 0.40 ม.
        sw_width = float(spec["sidewalk_width_each_side_m"])
        t_wear = 0.05    # Wearing Course 5 ซม.
        t_bind = 0.10    # Binder Course 10 ซม.
        t_base = 0.20    # Crushed Rock Base 20 ซม.
        t_sub = 0.25     # Subbase Embankment 25 ซม.
        h_curb = float(spec["curb_height_m"])
        camber = round(half_road * 0.025, 3)  # ความลาดเอียงผิวจราจร 2.5%

        sub_gdf = gdf[gdf["osmid_str"].isin(target_osmids)]
        components = {
            "Asphalt_Wearing_Course": {"verts": [], "tris": [], "color": (0.18, 0.20, 0.23)},
            "Asphalt_Binder_Course": {"verts": [], "tris": [], "color": (0.28, 0.30, 0.34)},
            "Crushed_Rock_Base": {"verts": [], "tris": [], "color": (0.48, 0.46, 0.42)},
            "Subbase_Embankment": {"verts": [], "tris": [], "color": (0.58, 0.42, 0.26)},
            "Concrete_Gutter_Drain": {"verts": [], "tris": [], "color": (0.65, 0.68, 0.71)},
            "Curb_And_Sidewalk": {"verts": [], "tris": [], "color": (0.80, 0.82, 0.85)},
            "Markings_And_Poles": {"verts": [], "tris": [], "color": (0.95, 0.78, 0.08)},
        }

        centerlines_local = []
        pole_count = 0

        # หน้าตัด 2D ของแต่ละชั้นทาง (มี Crown Camber ตรงกลางถนน และลาดคันทาง 1:1.5)
        w_gutter_edge = half_road + gutter_w
        w_sw_edge = w_gutter_edge + sw_width
        w_base_edge = w_sw_edge + 0.25
        w_sub_top = w_base_edge + 0.20
        w_sub_bot = w_sub_top + (t_sub * 1.5)  # ลาดคันทาง 1:1.5

        # 1. Wearing Course (มีหลังเต่า Camber ตรงกลาง offset=0 สูงกว่าขอบ)
        prof_wear = [
            (-half_road, t_bind),
            (0.0, t_bind + camber),
            (half_road, t_bind),
            (half_road, t_bind + t_wear),
            (0.0, t_bind + t_wear + camber),
            (-half_road, t_bind + t_wear),
        ]
        # 2. Binder Course
        prof_bind = [
            (-half_road, 0.0),
            (0.0, camber),
            (half_road, 0.0),
            (half_road, t_bind),
            (0.0, t_bind + camber),
            (-half_road, t_bind),
        ]
        # 3. Crushed Rock Base
        prof_base = [
            (-w_base_edge, -t_base),
            (w_base_edge, -t_base),
            (w_base_edge, 0.0),
            (-w_base_edge, 0.0),
        ]
        # 4. Subbase Embankment (Trapezoidal Slope 1:1.5)
        prof_sub = [
            (-w_sub_bot, -(t_base + t_sub)),
            (w_sub_bot, -(t_base + t_sub)),
            (w_sub_top, -t_base),
            (-w_sub_top, -t_base),
        ]
        # 5. Concrete Gutter Left & Right (รางระบายน้ำรูปตัว U ตื้น)
        prof_gutter_l = [
            (half_road, 0.0),
            (w_gutter_edge, 0.0),
            (w_gutter_edge, t_bind + t_wear),
            (half_road + gutter_w * 0.5, t_bind + t_wear - 0.03),
            (half_road, t_bind + t_wear),
        ]
        prof_gutter_r = [
            (-w_gutter_edge, 0.0),
            (-half_road, 0.0),
            (-half_road, t_bind + t_wear),
            (-(half_road + gutter_w * 0.5), t_bind + t_wear - 0.03),
            (-w_gutter_edge, t_bind + t_wear),
        ]
        # 6. Curb & Sidewalk Left & Right (มีลบมุมขอบคันหิน Beveled Curb)
        z_road_top = t_bind + t_wear
        z_sw_top = z_road_top + h_curb
        prof_sw_l = [
            (w_gutter_edge, 0.0),
            (w_sw_edge, 0.0),
            (w_sw_edge, z_sw_top),
            (w_gutter_edge + 0.08, z_sw_top),
            (w_gutter_edge, z_road_top + 0.04),
        ]
        prof_sw_r = [
            (-w_sw_edge, 0.0),
            (-w_gutter_edge, 0.0),
            (-w_gutter_edge, z_road_top + 0.04),
            (-(w_gutter_edge + 0.08), z_sw_top),
            (-w_sw_edge, z_sw_top),
        ]
        # 7. เส้นจราจร (Center Yellow Line + Left/Right White Edge Lines)
        z_mk = z_road_top + camber
        prof_mk_center = [(-0.09, z_mk), (0.09, z_mk), (0.09, z_mk + 0.015), (-0.09, z_mk + 0.015)]
        prof_mk_edge_l = [
            (half_road - 0.22, z_road_top),
            (half_road - 0.08, z_road_top),
            (half_road - 0.08, z_road_top + 0.015),
            (half_road - 0.22, z_road_top + 0.015),
        ]
        prof_mk_edge_r = [
            (-(half_road - 0.08), z_road_top),
            (-(half_road - 0.22), z_road_top),
            (-(half_road - 0.22), z_road_top + 0.015),
            (-(half_road - 0.08), z_road_top + 0.015),
        ]

        for _, row in sub_gdf.iterrows():
            for line in extract_lines(row.geometry):
                raw_local = [(x - origin_x, y - origin_y) for x, y in line.coords]
                if len(raw_local) < 2:
                    continue
                smooth_coords = chaikin_smooth_coords(raw_local, iterations=2)
                centerlines_local.append([[round(pt[0], 2), round(pt[1], 2)] for pt in smooth_coords])

                _append_mesh(components["Asphalt_Wearing_Course"], *extrude_profile_along_line(smooth_coords, prof_wear))
                _append_mesh(components["Asphalt_Binder_Course"], *extrude_profile_along_line(smooth_coords, prof_bind))
                _append_mesh(components["Crushed_Rock_Base"], *extrude_profile_along_line(smooth_coords, prof_base))
                _append_mesh(components["Subbase_Embankment"], *extrude_profile_along_line(smooth_coords, prof_sub))
                _append_mesh(components["Concrete_Gutter_Drain"], *extrude_profile_along_line(smooth_coords, prof_gutter_l))
                _append_mesh(components["Concrete_Gutter_Drain"], *extrude_profile_along_line(smooth_coords, prof_gutter_r))
                _append_mesh(components["Curb_And_Sidewalk"], *extrude_profile_along_line(smooth_coords, prof_sw_l))
                _append_mesh(components["Curb_And_Sidewalk"], *extrude_profile_along_line(smooth_coords, prof_sw_r))
                _append_mesh(components["Markings_And_Poles"], *extrude_profile_along_line(smooth_coords, prof_mk_center))
                _append_mesh(components["Markings_And_Poles"], *extrude_profile_along_line(smooth_coords, prof_mk_edge_l))
                _append_mesh(components["Markings_And_Poles"], *extrude_profile_along_line(smooth_coords, prof_mk_edge_r))

                # ปักเสาไฟส่องสว่างทุกระยะ 25 เมตรริมทางเท้า
                pts_arr = np.array(smooth_coords, dtype=np.float64)
                normals = compute_station_normals(pts_arr)
                acc_dist = 0.0
                next_pole_dist = 5.0
                for idx_pt in range(len(pts_arr) - 1):
                    p0 = pts_arr[idx_pt]
                    p1 = pts_arr[idx_pt + 1]
                    seg_d = float(np.linalg.norm(p1 - p0))
                    if acc_dist + seg_d >= next_pole_dist:
                        nx, ny = normals[idx_pt]
                        pole_off = w_gutter_edge + sw_width * 0.75
                        px = float(p0[0] + nx * pole_off)
                        py = float(p0[1] + ny * pole_off)
                        vp, fp = build_streetlight_pole_mesh(px, py, -nx, -ny, z_sw_top)
                        _append_mesh(components["Markings_And_Poles"], vp, fp)
                        pole_count += 1
                        next_pole_dist += 25.0
                    acc_dist += seg_d

        # เพิ่มข้อมูลปริมาณงานละเอียดลงใน BOQ
        length_m = float(c_info["total_length_m"])
        boq["wearing_course_cum"] = round(length_m * spec["carriageway_width_m"] * t_wear, 2)
        boq["binder_course_cum"] = round(length_m * spec["carriageway_width_m"] * t_bind, 2)
        boq["crushed_rock_base_cum"] = round(length_m * (w_base_edge * 2) * t_base, 2)
        boq["concrete_gutter_cum"] = round(length_m * (gutter_w * 2) * (t_wear + t_bind), 2)
        boq["streetlight_poles_count"] = max(1, pole_count)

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
    """ส่งออกไฟล์ OpenBIM มาตรฐาน IFC4 (ISO-10303-21) ความละเอียด LOD 350"""
    ox, oy = origin_utm
    timestamp = int(time.time())
    lines = []
    eid = 100

    def add_entity(stmt: str) -> int:
        nonlocal eid
        eid += 1
        lines.append(f"#{eid}={stmt};")
        return eid

    p_org = add_entity("IFCORGANIZATION($,'Chiang Mai University - Road GeoBIM MCP',$,$,$)")
    p_app = add_entity(f"IFCAPPLICATION(#{p_org},'2.0','Python Open GeoBIM LOD350 Generator','RoadGeoBIM_MCP')")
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

    u_len = add_entity("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    u_area = add_entity("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    u_vol = add_entity("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    u_assign = add_entity(f"IFCUNITASSIGNMENT((#{u_len},#{u_area},#{u_vol}))")

    p_proj = add_entity(
        f"IFCPROJECT('{make_ifc_guid()}',#{p_owner},'CMU Road GeoBIM Project (LOD 350)',"
        f"'High-Detail 3D Road Infrastructure Model (7 Structural Layers, EPSG:32647)',"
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
            f_all = np.vstack(comp["tris"]) + 1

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
            f"'LOD350 Road GeoBIM Corridor ({c['highway_types']})',$,#{p_elem_pl},#{p_prod_shape},'{c_id}',.COMPLEX.)"
        )
        site_elements.append(f"#{p_elem}")

        props = [
            ("CorridorID", f"IFCLABEL('{c_id}')"),
            ("CorridorName", f"IFCLABEL('{c_name}')"),
            ("LOD_Level", "IFCLABEL('LOD 350 (7-Layer Engineering Cross-Section)')"),
            ("CRS", "IFCLABEL('EPSG:32647 (WGS84 / UTM Zone 47N)')"),
            ("UTM_Origin_East_m", f"IFCREAL({ox})"),
            ("UTM_Origin_North_m", f"IFCREAL({oy})"),
            ("SegmentCount", f"IFCINTEGER({c['segment_count']})"),
            ("TotalLength_m", f"IFCREAL({c['total_length_m']})"),
            ("Lanes", f"IFCINTEGER({spec['lanes']})"),
            ("CrownCamber_pct", "IFCREAL(2.5)"),
            ("CarriagewayWidth_m", f"IFCREAL({spec['carriageway_width_m']})"),
            ("ConcreteGutterWidth_m", "IFCREAL(0.40)"),
            ("SidewalkWidthEachSide_m", f"IFCREAL({spec['sidewalk_width_each_side_m']})"),
            ("BOQ_CarriagewayArea_sqm", f"IFCREAL({boq['carriageway_area_sqm']})"),
            ("BOQ_WearingCourse_5cm_cum", f"IFCREAL({boq['wearing_course_cum']})"),
            ("BOQ_BinderCourse_10cm_cum", f"IFCREAL({boq['binder_course_cum']})"),
            ("BOQ_CrushedRockBase_20cm_cum", f"IFCREAL({boq['crushed_rock_base_cum']})"),
            ("BOQ_SubbaseEmbankment_25cm_cum", f"IFCREAL({boq['subbase_volume_cum']})"),
            ("BOQ_ConcreteGutter_cum", f"IFCREAL({boq['concrete_gutter_cum']})"),
            ("BOQ_SidewalkConcrete_cum", f"IFCREAL({boq['sidewalk_concrete_volume_cum']})"),
            ("Asset_StreetlightPoles_count", f"IFCINTEGER({boq['streetlight_poles_count']})"),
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
        "FILE_NAME('cmu_roads_bim.ifc','2026-11-30T15:00:00',('TSC-0868'),('CMU Capstone'),'Python Open GeoBIM LOD350','RoadGeoBIM_MCP','');\n"
        "FILE_SCHEMA(('IFC4'));\n"
        "ENDSEC;\n"
        "DATA;\n"
    )
    footer = "\nENDSEC;\nEND-ISO-10303-21;\n"
    out_path.write_text(header + "\n".join(lines) + footer, encoding="utf-8")


def export_glb_and_obj(corridor_models: list[dict], out_glb: Path, out_obj: Path) -> tuple[int, int]:
    """ส่งออกไฟล์ 3D มาตรฐาน glTF 2.0 Binary (.glb พร้อม Vertex Colors) และ Wavefront (.obj)"""
    all_verts_list = []
    all_colors_list = []
    all_tris_list = []
    obj_lines = ["# CMU Road GeoBIM LOD 350 3D Model (EPSG:32647 Local Offset in meters)"]
    v_offset = 0

    for c in corridor_models:
        obj_lines.append(f"\no {c['corridor_id']}_{c['corridor_name']}")
        for comp_name, comp in c["components"].items():
            if not comp["verts"]:
                continue
            v_arr = np.vstack(comp["verts"])
            f_arr = np.vstack(comp["tris"])

            v_gltf = np.column_stack((v_arr[:, 0], v_arr[:, 2], -v_arr[:, 1])).astype(np.float32)
            r, g, b = comp["color"]
            c_arr = np.tile(np.array([r, g, b], dtype=np.float32), (len(v_arr), 1))

            all_verts_list.append(v_gltf)
            all_colors_list.append(c_arr)
            all_tris_list.append((f_arr + v_offset).astype(np.uint32))

            obj_lines.append(f"g {c['corridor_id']}_{comp_name}")
            for v in v_arr:
                obj_lines.append(f"v {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
            for t in f_arr + v_offset + 1:
                obj_lines.append(f"f {int(t[0])} {int(t[1])} {int(t[2])}")

            v_offset += len(v_arr)

    out_obj.write_text("\n".join(obj_lines) + "\n", encoding="utf-8")

    verts_combined = np.vstack(all_verts_list).astype(np.float32)
    colors_combined = np.vstack(all_colors_list).astype(np.float32)
    tris_combined = np.vstack(all_tris_list).astype(np.uint32)

    v_bytes = verts_combined.tobytes()
    c_bytes = colors_combined.tobytes()
    i_bytes = tris_combined.tobytes()
    bin_chunk = v_bytes + c_bytes + i_bytes
    while len(bin_chunk) % 4 != 0:
        bin_chunk += b"\x00"

    v_min = verts_combined.min(axis=0).tolist()
    v_max = verts_combined.max(axis=0).tolist()

    gltf_dict = {
        "asset": {"version": "2.0", "generator": "CMU Road GeoBIM LOD350 Generator"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "CMU_Road_GeoBIM_LOD350"}],
        "meshes": [
            {
                "name": "CMU_Roads_LOD350",
                "primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 1}, "indices": 2, "mode": 4}],
            }
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(v_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(v_bytes), "byteLength": len(c_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(v_bytes) + len(c_bytes), "byteLength": len(i_bytes), "target": 34963},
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
                "componentType": 5126,
                "count": int(len(colors_combined)),
                "type": "VEC3",
            },
            {
                "bufferView": 2,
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


def main():
    print("[1/3] กำลังโหลดข้อมูลพิกัดถนน EPSG:32647 และสเปก LOD 350 ...")
    gdf = gpd.read_file(GPKG_PATH, layer="roads_vehicle_only")
    with open(ANALYSIS_JSON_PATH, encoding="utf-8") as f:
        corridors_spec = json.load(f)

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[2/3] กำลังปั้นโมเดล 3D ความละเอียดสูง (7 ชั้นโครงสร้าง + Smooth Spline + เสาไฟถนน) สำหรับ {len(corridors_spec)} สาย ...")
    corridor_models, origin_utm = build_corridor_meshes(gdf, corridors_spec)

    ifc_path = MODELS_DIR / "cmu_roads_bim.ifc"
    glb_path = MODELS_DIR / "cmu_roads_3d.glb"
    obj_path = MODELS_DIR / "cmu_roads_3d.obj"

    print("[3/3] กำลังส่งออกไฟล์ OpenBIM (.ifc) และไฟล์โมเดล 3D (.glb, .obj) ...")
    export_ifc4(corridor_models, origin_utm, ifc_path)
    num_verts, num_tris = export_glb_and_obj(corridor_models, glb_path, obj_path)

    print("\n" + "=" * 75)
    print("✅ อัปเกรดโมเดล 3D GeoBIM ความละเอียดสูง (LOD 350) สำเร็จเรียบร้อย!")
    print("=" * 75)
    print(f"จุดอ้างอิงพิกัด UTM (EPSG:32647) : East = {origin_utm[0]:,.2f} m, North = {origin_utm[1]:,.2f} m")
    print(f"จำนวนจุดยอด 3D (Vertices)     : {num_verts:,} จุด")
    print(f"จำนวนพื้นผิวสามเหลี่ยม (Triangles): {num_tris:,} หน้า")
    print("-" * 75)
    print(f"1. ไฟล์ BIM มาตรฐาน IFC4 (.ifc) : {ifc_path} ({ifc_path.stat().st_size / 1024:.1f} KB)")
    print(f"2. ไฟล์ 3D มาตรฐาน Web (.glb)   : {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")
    print(f"3. ไฟล์ 3D Wavefront (.obj)     : {obj_path} ({obj_path.stat().st_size / 1024:.1f} KB)")
    print("=" * 75)


if __name__ == "__main__":
    main()
