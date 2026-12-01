"""
webapp/app.py
Full-Stack Web Application Server สำหรับโปรเจกต์ CMU Road GeoBIM MCP
- ให้บริการหน้าเว็บ Three.js WebGL 3D Viewer (60+ FPS GPU Accelerated) ที่ http://localhost:8000
- เชื่อมต่อกับ MCP Server (Human-in-the-Loop):
  * GET  /api/campus-data   : ดึงข้อมูลพิกัดถนน มช. ทั้ง 366 สาย + โมเดลถนนหลัก 16 สาย (EPSG:32647)
  * POST /api/mcp/analyze   : ขั้นที่ 1 สั่ง MCP ศึกษาแบบถนนและออกรหัส Approval Token
  * POST /api/mcp/generate  : ขั้นที่ 2 ยืนยันอนุมัติ (Human-in-the-Loop) และสั่งปั้นโมเดล .ifc / .glb / .obj
  * GET  /download/<fmt>    : ดาวน์โหลดไฟล์ .ifc, .glb, .obj, .gpkg
"""

import json
import math
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import geopandas as gpd
from pyproj import Transformer
from shapely.ops import linemerge

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from analyze_road_plan import analyze_corridors, save_and_print_report, save_user_override
import mcp_road_geobim_server as mcp_srv
from generate_road_3d import chaikin_smooth_coords, extract_lines

STATIC_DIR = Path(__file__).resolve().parent / "static"
CAMPUS_DATA_JSON = STATIC_DIR / "campus_3d_data.json"
HOST = "127.0.0.1"
PORT = 8000


def build_campus_3d_json() -> dict:
    """สร้างชุดข้อมูลพิกัดจริง EPSG:32647 สำหรับเรนเดอร์บน Three.js WebGL GPU"""
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    gpkg = ROOT_DIR / "qgis_workspace" / "cmu_geobim.gpkg"
    analysis_json = ROOT_DIR / "output" / "road_plan_analysis.json"

    gdf_b = gpd.read_file(gpkg, layer="campus_boundary")
    gdf_v = gpd.read_file(gpkg, layer="roads_vehicle_only")
    gdf_v["osmid_str"] = gdf_v["osmid"].astype(str)

    with open(analysis_json, encoding="utf-8") as f:
        specs = json.load(f)

    bounds = gdf_b.total_bounds
    ox = float((bounds[0] + bounds[2]) / 2.0)
    oy = float((bounds[1] + bounds[3]) / 2.0)

    # คำนวณพิกัด Esri World Imagery Satellite Tiles (Zoom 16) แปลงเป็นเมตริก EPSG:32647 แบบเป๊ะทุกพิกเซล
    to_4326 = Transformer.from_crs("EPSG:32647", "EPSG:4326", always_xy=True)
    to_32647 = Transformer.from_crs("EPSG:4326", "EPSG:32647", always_xy=True)

    def lonlat_to_tile(lon, lat, z):
        n = 2 ** z
        xt = int((lon + 180.0) / 360.0 * n)
        lat_rad = math.radians(lat)
        yt = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
        return xt, yt

    def tile_to_lonlat(xt, yt, z):
        n = 2 ** z
        lon = xt / n * 360.0 - 180.0
        lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * yt / n)))
        lat = math.degrees(lat_rad)
        return lon, lat

    min_lon, min_lat = to_4326.transform(bounds[0] - 250, bounds[1] - 250)
    max_lon, max_lat = to_4326.transform(bounds[2] + 250, bounds[3] + 250)
    zoom_lvl = 16
    tx_min, ty_max = lonlat_to_tile(min_lon, min_lat, zoom_lvl)
    tx_max, ty_min = lonlat_to_tile(max_lon, max_lat, zoom_lvl)

    satellite_tiles = []
    for tx in range(tx_min, tx_max + 1):
        for ty in range(ty_min, ty_max + 1):
            w_lon, n_lat = tile_to_lonlat(tx, ty, zoom_lvl)
            e_lon, s_lat = tile_to_lonlat(tx + 1, ty + 1, zoom_lvl)
            x0, y0 = to_32647.transform(w_lon, s_lat)
            x1, y1 = to_32647.transform(e_lon, n_lat)
            satellite_tiles.append(
                {
                    "url": f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom_lvl}/{ty}/{tx}",
                    "x0": round(x0 - ox, 2),
                    "y0": round(y0 - oy, 2),
                    "x1": round(x1 - ox, 2),
                    "y1": round(y1 - oy, 2),
                }
            )

    b_coords = list(gdf_b.geometry.iloc[0].exterior.coords)
    boundary_pts = [[round(x - ox, 2), round(y - oy, 2)] for x, y in b_coords]

    bg_roads = []
    for _, row in gdf_v.iterrows():
        for l in extract_lines(row.geometry):
            c = list(l.coords)
            pts = [[round(x - ox, 2), round(y - oy, 2)] for x, y in c]
            if len(pts) >= 2:
                bg_roads.append(pts)

    corridors = []
    for c in specs:
        target_ids = set(str(x) for x in c.get("osmids", []))
        sub = gdf_v[gdf_v["osmid_str"].isin(target_ids)]
        merged = linemerge(list(sub.geometry))
        raw_lines = extract_lines(merged)
        seg_paths = []
        all_x, all_y = [], []
        for l in raw_lines:
            raw_local = [(x - ox, y - oy) for x, y in l.coords]
            if len(raw_local) < 2:
                continue
            sm = chaikin_smooth_coords(raw_local, iterations=2)
            res = [[round(sm[0][0], 2), round(sm[0][1], 2)]]
            for i in range(len(sm) - 1):
                p0, p1 = sm[i], sm[i + 1]
                d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                if d < 0.8:
                    continue
                steps = max(1, int(round(d / 6.0)))
                for s in range(1, steps + 1):
                    t = s / steps
                    px = round(p0[0] + (p1[0] - p0[0]) * t, 2)
                    py = round(p0[1] + (p1[1] - p0[1]) * t, 2)
                    res.append([px, py])
            for pt in res:
                all_x.append(pt[0])
                all_y.append(pt[1])
            seg_paths.append(res)

        cx = round(sum(all_x) / len(all_x), 2) if all_x else 0.0
        cy = round(sum(all_y) / len(all_y), 2) if all_y else 0.0
        span = round(max(max(all_x) - min(all_x), max(all_y) - min(all_y), 120.0), 2) if all_x else 200.0

        cls_info = c.get("structured_classification", {})
        corridors.append(
            {
                "id": c["corridor_id"],
                "name": c["corridor_name"],
                "seg": c["segment_count"],
                "len": c["total_length_m"],
                "hw": c["highway_types"],
                "osm_lanes": c["osm_lanes"],
                "osm_width_m": c["osm_width_m"],
                "missing_in_osm": c["missing_in_osm"],
                "label": cls_info.get("label", "collector_2lane"),
                "confidence": cls_info.get("confidence", 0.85),
                "route_to_human": cls_info.get("route_to_human", False),
                "anomaly_flags": cls_info.get("anomaly_flags", []),
                "lanes": c["recommended_spec"]["lanes"],
                "lane_width_m": c["recommended_spec"]["lane_width_m"],
                "w": c["recommended_spec"]["carriageway_width_m"],
                "sw_w": c["recommended_spec"]["sidewalk_width_each_side_m"],
                "row_w": c["recommended_spec"]["total_right_of_way_width_m"],
                "cx": cx,
                "cy": cy,
                "span": span,
                "boq": c["estimated_boq"],
                "paths": seg_paths,
            }
        )

    payload = {
        "crs": "EPSG:32647 (WGS 84 / UTM zone 47N)",
        "ox": round(ox, 2),
        "oy": round(oy, 2),
        "satellite_tiles": satellite_tiles,
        "boundary": boundary_pts,
        "bg_roads": bg_roads,
        "corridors": corridors,
    }
    CAMPUS_DATA_JSON.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return payload


class GeoBIMRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stdout.write(f"[WebApp] {self.address_string()} - {fmt % args}\n")
        sys.stdout.flush()

    def _send_json(self, data: dict, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path, download_name: str | None = None):
        if not file_path.exists():
            self._send_json({"error": f"File not found: {file_path.name}"}, 404)
            return
        data = file_path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(file_path))
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path

        if route in ("/", "/index.html"):
            self._send_file(STATIC_DIR / "index.html")
        elif route == "/api/campus-data":
            if not CAMPUS_DATA_JSON.exists():
                build_campus_3d_json()
            self._send_file(CAMPUS_DATA_JSON)
        elif route == "/api/evaluation-report":
            self._send_file(ROOT_DIR / "output/evaluation_report.json")
        elif route == "/download/ifc":
            self._send_file(ROOT_DIR / "output/models_3d/cmu_roads_bim.ifc", "cmu_roads_bim.ifc")
        elif route == "/download/glb":
            self._send_file(ROOT_DIR / "output/models_3d/cmu_roads_3d.glb", "cmu_roads_3d.glb")
        elif route == "/download/obj":
            self._send_file(ROOT_DIR / "output/models_3d/cmu_roads_3d.obj", "cmu_roads_3d.obj")
        elif route == "/download/gpkg":
            self._send_file(ROOT_DIR / "qgis_workspace/cmu_geobim.gpkg", "cmu_geobim.gpkg")
        else:
            candidate = STATIC_DIR / route.lstrip("/")
            if candidate.is_file():
                self._send_file(candidate)
            else:
                self._send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception:
            body = {}

        if parsed.path == "/api/mcp/analyze":
            corridor_id = body.get("corridor_id", "ALL")
            lane_w = float(body.get("lane_width_m", 3.50))
            res = mcp_srv.tool_analyze_road_plan(corridor_id=corridor_id, custom_lane_width_m=lane_w)
            self._send_json(res)
        elif parsed.path == "/api/mcp/generate":
            token = str(body.get("approval_token", ""))
            confirmed = bool(body.get("user_confirmed", False))
            res = mcp_srv.tool_generate_road_3d(approval_token=token, user_confirmed=confirmed)
            if res.get("status") == "SUCCESS_3D_GENERATED":
                build_campus_3d_json()
            self._send_json(res)
        elif parsed.path == "/api/corridors/override":
            cid = str(body.get("corridor_id", "")).strip()
            if not cid:
                self._send_json({"error": "Missing corridor_id"}, 400)
                return
            override_fields = {}
            if "corridor_name" in body:
                override_fields["corridor_name"] = str(body["corridor_name"]).strip()
            if "lanes" in body:
                override_fields["lanes"] = int(body["lanes"])
            if "carriageway_width_m" in body:
                override_fields["carriageway_width_m"] = float(body["carriageway_width_m"])
            if "sidewalk_width_each_side_m" in body:
                override_fields["sidewalk_width_each_side_m"] = float(body["sidewalk_width_each_side_m"])

            saved = save_user_override(cid, override_fields)
            corridors = analyze_corridors()
            save_and_print_report(corridors)
            build_campus_3d_json()
            self._send_json({"status": "OVERRIDE_SAVED_AND_3D_UPDATED", "corridor_id": cid, "saved": saved})
        else:
            self._send_json({"error": "Unknown endpoint"}, 404)


def main():
    print("[WebApp] กำลังเตรียมข้อมูลพิกัด 3D GeoBIM สำหรับ Three.js WebGL ...", flush=True)
    build_campus_3d_json()
    server = ThreadingHTTPServer((HOST, PORT), GeoBIMRequestHandler)
    print(f"[WebApp] 🚀 CMU Road GeoBIM 3D Web App พร้อมใช้งานที่: http://localhost:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[WebApp] ปิดเซิร์ฟเวอร์เรียบร้อย")
        server.server_close()


if __name__ == "__main__":
    main()
