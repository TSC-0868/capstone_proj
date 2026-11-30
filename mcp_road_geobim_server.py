"""
mcp_road_geobim_server.py
Model Context Protocol (MCP) Server สำหรับโปรเจกต์ Road GeoBIM มหาวิทยาลัยเชียงใหม่
รองรับการเชื่อมต่อกับ AI Agent (Claude Desktop / Cursor / Antigravity) ตามมาตรฐาน JSON-RPC 2.0 (stdio)
พร้อมโหมด CLI ทดสอบการทำงานครบวงจร

กติกาเหล็ก (Human-in-the-Loop Safety Gate):
1. ต้องเรียก tool `analyze_road_plan` เพื่อศึกษาแบบถนนจาก GIS (cmu_geobim.gpkg) ก่อนเสมอ
2. ระบบจะออกรหัส `approval_token` และสรุปสเปกหน้าตัดถนน + ข้อมูลที่ขาดหายไปให้ผู้ใช้ตรวจสอบ
3. Tool `generate_road_3d` จะปฏิเสธการทำงานทันที หากไม่ได้รับ `user_confirmed=True` และ `approval_token` ที่ถูกต้อง
"""

import hashlib
import json
import sys
from pathlib import Path

from analyze_road_plan import analyze_corridors, save_and_print_report
import generate_road_3d

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

STATE_FILE = Path("output/mcp_approval_state.json")


def _generate_approval_token(corridors: list[dict]) -> str:
    payload = json.dumps([c["corridor_id"] for c in corridors], sort_keys=True)
    return "APPROVE-CMU-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:10].upper()


def tool_list_cmu_corridors() -> dict:
    """แสดงรายชื่อสายถนนหลักใน มช. ทั้ง 16 สายจากฐานข้อมูล QGIS GeoPackage (EPSG:32647)"""
    corridors = analyze_corridors()
    return {
        "crs": "EPSG:32647 (WGS 84 / UTM zone 47N)",
        "total_corridors": len(corridors),
        "total_length_m": round(sum(c["total_length_m"] for c in corridors), 2),
        "corridors": [
            {
                "corridor_id": c["corridor_id"],
                "corridor_name": c["corridor_name"],
                "segments": c["segment_count"],
                "length_m": c["total_length_m"],
                "osm_lanes": c["osm_lanes"],
                "osm_width_m": c["osm_width_m"],
                "missing_in_osm": c["missing_in_osm"],
            }
            for c in corridors
        ],
    }


def tool_analyze_road_plan(corridor_id: str | None = None, custom_lane_width_m: float = 3.50) -> dict:
    """
    ขั้นที่ 1 (บังคับก่อนปั้นโมเดล): ศึกษาและวิเคราะห์แบบถนนจาก GIS
    ตรวจหาค่าที่ขาดหายไป คำนวณสเปกหน้าตัด LOD 350 และออกรหัส approval_token เพื่อถามยืนยันจากผู้ใช้
    """
    corridors = analyze_corridors()
    save_and_print_report(corridors)

    if corridor_id and corridor_id.upper() != "ALL":
        selected = [c for c in corridors if c["corridor_id"].upper() == corridor_id.upper()]
        if not selected:
            return {"error": f"ไม่พบรหัสสายถนน {corridor_id}"}
    else:
        selected = corridors

    for c in selected:
        lanes = c["recommended_spec"]["lanes"]
        cw = round(lanes * float(custom_lane_width_m), 2)
        c["recommended_spec"]["lane_width_m"] = float(custom_lane_width_m)
        c["recommended_spec"]["carriageway_width_m"] = cw
        c["recommended_spec"]["total_right_of_way_width_m"] = round(
            cw + 2 * c["recommended_spec"]["sidewalk_width_each_side_m"], 2
        )

    token = _generate_approval_token(selected)
    state = {
        "status": "WAITING_FOR_USER_APPROVAL",
        "approval_token": token,
        "target_corridors": [c["corridor_id"] for c in selected],
        "custom_lane_width_m": custom_lane_width_m,
    }
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "status": "WAITING_FOR_HUMAN_APPROVAL",
        "approval_token": token,
        "instruction_to_ai": (
            "ห้ามเรียก generate_road_3d ทันที! คุณต้องแสดงสรุปสเปกหน้าตัดถนน ข้อมูลที่ขาดใน OSM "
            "และปริมาณวัสดุ BOQ ด้านล่างนี้ให้ผู้ใช้ตรวจ แล้วถามผู้ใช้ว่า 'จะให้สร้างโมเดล 3D ตามสเปกนี้เลยไหม?'"
        ),
        "analyzed_corridors_count": len(selected),
        "total_length_m": round(sum(c["total_length_m"] for c in selected), 2),
        "proposed_specs": selected,
    }


def tool_generate_road_3d(approval_token: str, user_confirmed: bool = False) -> dict:
    """
    ขั้นที่ 2: สร้างโมเดลถนน 3D (LOD 350: .ifc, .glb, .obj และ 3D Viewer)
    ทำงานเฉพาะเมื่อผู้ใช้ตอบตกลง (user_confirmed=True) และมี approval_token จากขั้น analyze_road_plan เท่านั้น
    """
    if not user_confirmed:
        return {
            "status": "BLOCKED_BY_HUMAN_IN_THE_LOOP_GATE",
            "error": "ไม่อนุญาตให้ปั้นโมเดล 3D โดยพลการ! ต้องถามผู้ใช้และได้รับการยืนยัน (user_confirmed=True) ก่อนเสมอ",
        }

    if not STATE_FILE.exists():
        return {
            "status": "BLOCKED_NO_ANALYSIS",
            "error": "ยังไม่ได้รัน analyze_road_plan เพื่อศึกษาแบบถนน กรุณารัน analyze_road_plan ก่อน",
        }

    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    if state.get("approval_token") != approval_token:
        return {
            "status": "BLOCKED_INVALID_TOKEN",
            "error": f"รหัส approval_token ไม่ตรงกับรอบการวิเคราะห์ล่าสุด (ต้องการ {state.get('approval_token')})",
        }

    generate_road_3d.main()
    state["status"] = "COMPLETED_3D_GENERATION"
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "status": "SUCCESS_3D_GENERATED",
        "crs": "EPSG:32647 (UTM Zone 47N)",
        "lod": "LOD 350 (7-Layer Engineering Road Cross-Section along Real GIS Route)",
        "files_generated": {
            "ifc4_bim": "output/models_3d/cmu_roads_bim.ifc",
            "gltf_glb": "output/models_3d/cmu_roads_3d.glb",
            "wavefront_obj": "output/models_3d/cmu_roads_3d.obj",
            "web_3d_viewer": "output/models_3d/viewer_3d.html",
        },
    }


MCP_TOOLS = [
    {
        "name": "list_cmu_corridors",
        "description": "แสดงรายชื่อสายถนนหลักในมหาวิทยาลัยเชียงใหม่ทั้ง 16 สายจากฐานข้อมูล QGIS GeoPackage (EPSG:32647)",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "analyze_road_plan",
        "description": "ขั้นที่ 1 (บังคับทำก่อนเสมอ): ศึกษาและวิเคราะห์แบบถนน ตรวจหาค่า width/lanes ที่ขาด และสร้างสเปกหน้าตัด 3D พร้อมรหัส approval_token เพื่อนำไปถามยืนยันจากผู้ใช้",
        "inputSchema": {
            "type": "object",
            "properties": {
                "corridor_id": {
                    "type": "string",
                    "description": "รหัสสายถนน เช่น 'CMU-RD-01' หรือ 'ALL' สำหรับทั้งหมด 16 สาย",
                },
                "custom_lane_width_m": {
                    "type": "number",
                    "description": "ความกว้างช่องจราจรต่อเลน (เมตร) ค่าเริ่มต้น 3.50",
                },
            },
        },
    },
    {
        "name": "generate_road_3d",
        "description": "ขั้นที่ 2: สั่งสร้างโมเดลถนน 3D LOD 350 (.ifc, .glb, .obj และ Web 3D Route Viewer) เรียกได้เฉพาะหลังผู้ใช้ตอบยืนยันอนุมัติสเปกจาก analyze_road_plan แล้วเท่านั้น",
        "inputSchema": {
            "type": "object",
            "properties": {
                "approval_token": {
                    "type": "string",
                    "description": "รหัสอนุมัติที่ได้จาก tool analyze_road_plan",
                },
                "user_confirmed": {
                    "type": "boolean",
                    "description": "ต้องเป็น True เฉพาะเมื่อผู้ใช้ตอบยืนยันให้สร้างโมเดลแล้วเท่านั้น",
                },
            },
            "required": ["approval_token", "user_confirmed"],
        },
    },
]


def run_mcp_stdio_loop():
    """รัน JSON-RPC 2.0 MCP Server ผ่าน Standard I/O"""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}

        if method == "initialize":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "cmu-road-geobim-mcp", "version": "1.0.0"},
                },
            }
        elif method == "tools/list":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
        elif method == "tools/call":
            t_name = params.get("name")
            t_args = params.get("arguments") or {}
            if t_name == "list_cmu_corridors":
                out = tool_list_cmu_corridors()
            elif t_name == "analyze_road_plan":
                out = tool_analyze_road_plan(
                    corridor_id=t_args.get("corridor_id"),
                    custom_lane_width_m=float(t_args.get("custom_lane_width_m", 3.50)),
                )
            elif t_name == "generate_road_3d":
                out = tool_generate_road_3d(
                    approval_token=str(t_args.get("approval_token", "")),
                    user_confirmed=bool(t_args.get("user_confirmed", False)),
                )
            else:
                out = {"error": f"Unknown tool: {t_name}"}

            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}]},
            }
        else:
            if req_id is None:
                continue
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}

        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    if "--demo" in sys.argv:
        print("=== ทดสอบการทำงาน MCP Server (Human-in-the-Loop Flow) ===")
        res1 = tool_analyze_road_plan("ALL")
        token = res1["approval_token"]
        print(f"\n[Step 1] analyze_road_plan ออกรหัส Approval Token: {token}")
        res_block = tool_generate_road_3d(token, user_confirmed=False)
        print(f"[Step 2 - ทดสอบสั่งปั้นโดยไม่ขออนุญาต] -> {res_block['status']}: {res_block['error']}")
        res_ok = tool_generate_road_3d(token, user_confirmed=True)
        print(f"[Step 3 - ผู้ใช้กดอนุมัติ user_confirmed=True] -> {res_ok['status']}")
    else:
        run_mcp_stdio_loop()
