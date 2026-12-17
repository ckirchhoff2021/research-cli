"""内置 3D 物理玩具与 AI+3D 场景预设（含机械机关、摆锤、搅拌机、跷跷板、音浪矩阵）。"""
from __future__ import annotations

import math
from typing import Any


def _castle_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    palette = ["#ff6b6b", "#ffd166", "#06d6a0", "#4cc9f0", "#a78bfa", "#f472b6"]
    levels = 6
    block_w, block_h, block_d = 1.6, 0.85, 0.85
    for lvl in range(levels):
        y = block_h * 0.5 + lvl * block_h + 0.02
        color = palette[lvl % len(palette)]
        if lvl % 2 == 0:
            for i in range(-1, 2):
                objects.append({
                    "shape": "box",
                    "pos": [i * 1.68, y, 0],
                    "size": [block_w, block_h, block_d],
                    "color": color,
                    "material": "matte",
                    "mass": 1.6,
                    "restitution": 0.25,
                })
        else:
            for i in [-0.84, 0.84]:
                objects.append({
                    "shape": "box",
                    "pos": [i, y, 0],
                    "size": [block_w, block_h, block_d],
                    "color": color,
                    "material": "wood",
                    "mass": 1.5,
                    "restitution": 0.25,
                })
    objects.append({
        "shape": "sphere",
        "pos": [0, block_h * levels + 0.85, 0],
        "size": [0.75, 0.75, 0.75],
        "color": "#38bdf8",
        "material": "neon",
        "mass": 1.2,
        "restitution": 0.65,
    })
    for sx in [-4.5, 4.5]:
        for k in range(3):
            objects.append({
                "shape": "cylinder",
                "pos": [sx, 0.6 + k * 1.22, -1.2],
                "size": [0.55, 1.2, 0.55],
                "color": "#fbbf24" if k == 2 else "#94a3b8",
                "material": "metal" if k == 2 else "matte",
                "mass": 1.8,
                "restitution": 0.3,
            })
        objects.append({
            "shape": "cone",
            "pos": [sx, 4.25, -1.2],
            "size": [0.72, 1.15, 0.72],
            "color": "#f43f5e",
            "material": "neon",
            "mass": 0.9,
            "restitution": 0.4,
        })
    return {
        "id": "castle_demolition",
        "title": "🏰 积木城堡爆破",
        "category": "physics",
        "description": "6层交错积木塔 + 双守卫塔，用炮弹、连发机枪或冲击波轰飞！",
        "theme": "studio_dark",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 6.5, 14.5], "target": [0, 2.8, 0]},
        "objects": objects,
        "effects": [],
    }


def _wrecking_ball_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    palette = ["#38bdf8", "#a855f7", "#ec4899", "#facc15", "#34d399"]
    # 5 层霓虹玻璃摩天塔，位于 x=2.8
    for lvl in range(5):
        y = 0.52 + lvl * 1.04
        for row in [-0.7, 0.7]:
            for col in [-0.7, 0.7]:
                objects.append({
                    "shape": "box",
                    "pos": [round(2.8 + col, 2), round(y, 2), round(row, 2)],
                    "size": [0.95, 1.0, 0.95],
                    "color": palette[lvl % len(palette)],
                    "material": "glass" if lvl % 2 == 0 else "neon",
                    "mass": 1.1,
                    "restitution": 0.35,
                })
    # 顶部龙门横梁（静态）
    objects.append({
        "shape": "box",
        "pos": [0, 9.2, 0],
        "size": [6.5, 0.45, 0.6],
        "color": "#475569",
        "material": "metal",
        "mass": 0,
        "restitution": 0.3,
    })
    return {
        "id": "wrecking_ball",
        "title": "⛓️ 巨型拆迁摆锤",
        "category": "physics",
        "description": "真实物理铁链悬挂金色巨球，松手瞬间摆动横扫 5 层霓虹玻璃塔！也可手动拖拽甩动。",
        "theme": "sunset_lab",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [1.5, 6.5, 15.0], "target": [0.8, 3.6, 0]},
        "objects": objects,
        "pendulums": [
            {
                "anchor": [0, 9.0, 0],
                "bob_pos": [-6.2, 6.2, 0],
                "radius": 1.05,
                "mass": 18.0,
                "color": "#fbbf24",
                "material": "metal",
            }
        ],
        "effects": [],
    }


def _spinner_arena_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    # 中心旋转双臂搅拌器（kinematic + spin）
    objects.append({
        "shape": "box",
        "pos": [0, 0.65, 0],
        "size": [10.5, 0.75, 0.55],
        "color": "#f43f5e",
        "material": "neon",
        "mass": 0,
        "restitution": 0.9,
        "spin": [0, 2.4, 0],
    })
    objects.append({
        "shape": "box",
        "pos": [0, 1.55, 0],
        "size": [0.55, 0.75, 9.0],
        "color": "#22d3ee",
        "material": "neon",
        "mass": 0,
        "restitution": 0.9,
        "spin": [0, -1.8, 0],
    })
    # 32 个高弹力玩具持续被搅拌抛飞
    colors = ["#38bdf8", "#facc15", "#34d399", "#f472b6", "#a855f7", "#fb923c"]
    shapes = ["sphere", "torus", "box", "octahedron", "cylinder"]
    for i in range(32):
        ang = (i / 32) * math.pi * 2 * 3
        r = 1.6 + (i % 5) * 0.9
        objects.append({
            "shape": shapes[i % len(shapes)],
            "pos": [round(math.cos(ang) * r, 2), round(2.8 + (i // 8) * 1.15, 2), round(math.sin(ang) * r, 2)],
            "size": [0.52, 0.52, 0.52],
            "color": colors[i % len(colors)],
            "material": "rubber" if i % 2 == 0 else "neon",
            "mass": 0.9,
            "restitution": 0.92,
        })
    return {
        "id": "spinner_arena",
        "title": "🎡 疯狂霓虹搅拌机",
        "category": "physics",
        "description": "双层反向高速旋转霓虹扫臂，32 个弹力球与水晶在场地内疯狂乱飞！",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 10.5, 13.5], "target": [0, 1.5, 0]},
        "objects": objects,
        "effects": [],
    }


def _catapult_seesaw_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    # 支点三棱柱/圆柱（静态）
    objects.append({
        "shape": "cylinder",
        "pos": [0, 0.6, 0],
        "rot": [math.pi / 2, 0, 0],
        "size": [0.6, 2.2, 0.6],
        "color": "#64748b",
        "material": "metal",
        "mass": 0,
        "restitution": 0.3,
    })
    # 跷跷板长木板
    objects.append({
        "shape": "box",
        "pos": [0, 1.42, 0],
        "size": [9.4, 0.36, 1.9],
        "color": "#f59e0b",
        "material": "wood",
        "mass": 4.5,
        "restitution": 0.35,
    })
    # 右端待弹射的彩色玩具堆
    colors = ["#38bdf8", "#f43f5e", "#34d399", "#a855f7", "#facc15"]
    for i in range(6):
        objects.append({
            "shape": ["box", "sphere", "octahedron"][i % 3],
            "pos": [round(3.5 + (i % 2) * 0.65 - 0.3, 2), round(2.1 + (i // 2) * 0.72, 2), round(((i % 3) - 1) * 0.45, 2)],
            "size": [0.58, 0.58, 0.58],
            "color": colors[i % len(colors)],
            "material": "neon",
            "mass": 0.65,
            "restitution": 0.65,
        })
    # 左端高空砸下的超级巨石（自动触发弹射！）
    objects.append({
        "shape": "sphere",
        "pos": [-3.7, 9.2, 0],
        "size": [1.15, 1.15, 1.15],
        "color": "#e2e8f0",
        "material": "metal",
        "mass": 16.0,
        "restitution": 0.25,
    })
    return {
        "id": "catapult_seesaw",
        "title": "🏗️ 巨石跷跷板弹射",
        "category": "physics",
        "description": "16 吨金属巨石从高空砸下，瞬间把另一端的霓虹玩具一飞冲天！",
        "theme": "pastel_day",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 6.2, 15.0], "target": [0, 3.0, 0]},
        "objects": objects,
        "effects": [],
    }


def _domino_spiral_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    count = 32
    for i in range(count):
        t = i / (count - 1)
        angle = t * math.pi * 2.15
        radius = 1.8 + t * 5.2
        x = math.cos(angle) * radius
        z = math.sin(angle) * radius
        hue_colors = ["#ff595e", "#ffca3a", "#8ac926", "#1982c4", "#6a4c93", "#ec4899"]
        color = hue_colors[i % len(hue_colors)]
        yaw = -angle
        objects.append({
            "shape": "box",
            "pos": [round(x, 3), 0.92, round(z, 3)],
            "rot": [0, round(yaw, 3), 0],
            "size": [0.22, 1.8, 0.85],
            "color": color,
            "material": "neon" if i % 6 == 0 else "matte",
            "mass": 0.9,
            "restitution": 0.2,
        })
    first_angle = math.pi * 2.15
    start_r = 7.0
    sx = math.cos(first_angle) * start_r + math.sin(first_angle) * 1.15
    sz = math.sin(first_angle) * start_r - math.cos(first_angle) * 1.15
    objects.append({
        "shape": "sphere",
        "pos": [round(sx, 3), 1.4, round(sz, 3)],
        "size": [0.65, 0.65, 0.65],
        "color": "#fbbf24",
        "material": "metal",
        "mass": 4.0,
        "restitution": 0.5,
        "vel": [
            round(-math.sin(first_angle) * 4.5, 3),
            0,
            round(math.cos(first_angle) * 4.5, 3),
        ],
    })
    for row in range(3):
        n = 3 - row
        for c in range(n):
            objects.append({
                "shape": "box",
                "pos": [(c - (n - 1) / 2) * 0.72, 0.36 + row * 0.72, 0],
                "size": [0.66, 0.66, 0.66],
                "color": "#38bdf8",
                "material": "glass",
                "mass": 0.7,
                "restitution": 0.45,
            })
    return {
        "id": "domino_spiral",
        "title": "🎴 螺旋多米诺阵",
        "category": "physics",
        "description": "32 张彩虹多米诺自动触发连锁推倒，终点直击中心玻璃金字塔。",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 11.5, 13.5], "target": [0, 1.0, 0]},
        "objects": objects,
        "effects": [],
    }


def _zero_g_orbit_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    colors = ["#38bdf8", "#a855f7", "#ec4899", "#22d3ee", "#facc15", "#34d399"]
    shapes = ["sphere", "box", "torus", "cone", "octahedron"]
    objects.append({
        "shape": "sphere",
        "pos": [0, 4.2, 0],
        "size": [1.15, 1.15, 1.15],
        "color": "#f59e0b",
        "material": "neon",
        "mass": 0,
        "restitution": 0.8,
    })
    for i in range(28):
        angle = (i / 28) * math.pi * 2 * 2
        r = 2.6 + (i % 7) * 0.65
        y = 4.2 + math.sin(i * 0.9) * 2.2
        vx = -math.sin(angle) * 2.8
        vz = math.cos(angle) * 2.8
        objects.append({
            "shape": shapes[i % len(shapes)],
            "pos": [round(math.cos(angle) * r, 2), round(y, 2), round(math.sin(angle) * r, 2)],
            "size": [0.55, 0.55, 0.55],
            "color": colors[i % len(colors)],
            "material": "neon" if i % 3 == 0 else "glass",
            "mass": 1.0,
            "restitution": 0.9,
            "vel": [round(vx, 2), round(math.cos(i) * 0.4, 2), round(vz, 2)],
        })
    return {
        "id": "zero_g_blackhole",
        "title": "🌌 零重力星核黑洞",
        "category": "ai3d",
        "description": "零重力太空舱，28 个发光水晶环绕恒星，配合龙卷风/手势控物超解压！",
        "theme": "deep_space",
        "gravity": [0, 0, 0],
        "camera": {"pos": [0, 6.5, 13.0], "target": [0, 4.2, 0]},
        "objects": objects,
        "effects": [{"type": "attractor", "pos": [0, 4.2, 0], "strength": 16}],
    }


def _music_matrix_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    colors = ["#22d3ee", "#38bdf8", "#818cf8", "#c084fc", "#f472b6"]
    for gx in range(-2, 3):
        for gz in range(-2, 3):
            idx = (gx + 2) + (gz + 2)
            objects.append({
                "shape": "box" if (gx + gz) % 2 == 0 else "octahedron",
                "pos": [gx * 1.7, 0.8 + (idx % 3) * 0.4, gz * 1.7],
                "size": [0.72, 0.72, 0.72],
                "color": colors[idx % len(colors)],
                "material": "neon",
                "mass": 1.0,
                "restitution": 0.85,
            })
    return {
        "id": "music_matrix",
        "title": "🎵 赛博音浪弹跳矩阵",
        "category": "ai3d",
        "description": "25 个霓虹音块随内置电音鼓点自动弹跳起舞，开启「🎵 音乐律动」秒变 3D 派对！",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 7.8, 12.5], "target": [0, 1.8, 0]},
        "objects": objects,
        "effects": [{"type": "music_bounce", "enabled": True}],
    }


def _cyber_bowling_preset() -> dict[str, Any]:
    objects: list[dict[str, Any]] = []
    pin_idx = 0
    for row in range(4):
        for col in range(row + 1):
            x = (col - row * 0.5) * 1.1
            z = -2.0 - row * 1.05
            objects.append({
                "shape": "cylinder",
                "pos": [round(x, 2), 1.05, round(z, 2)],
                "size": [0.28, 2.0, 0.28],
                "color": "#f43f5e" if pin_idx % 2 == 0 else "#22d3ee",
                "material": "neon",
                "mass": 0.8,
                "restitution": 0.45,
            })
            pin_idx += 1
    objects.append({
        "shape": "sphere",
        "pos": [0.05, 0.85, 6.8],
        "size": [0.8, 0.8, 0.8],
        "color": "#fbbf24",
        "material": "metal",
        "mass": 7.0,
        "restitution": 0.5,
        "vel": [0, 0, -14.5],
    })
    return {
        "id": "cyber_bowling",
        "title": "🎳 赛博霓虹保龄球",
        "category": "physics",
        "description": "重金属金球全速撞击 10 支霓虹光柱瓶，体验全中慢动作快感！",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [4.5, 5.2, 11.5], "target": [0, 1.2, -2.5]},
        "objects": objects,
        "effects": [],
    }


def _mech_robot_preset() -> dict[str, Any]:
    """可轰成零件的 3D 巨型机甲机器人雕塑。"""
    objects = [
        # 双腿
        {"shape": "box", "pos": [-0.95, 1.1, 0], "size": [0.75, 2.2, 0.85], "color": "#334155", "material": "metal", "mass": 2.4, "restitution": 0.25},
        {"shape": "box", "pos": [0.95, 1.1, 0], "size": [0.75, 2.2, 0.85], "color": "#334155", "material": "metal", "mass": 2.4, "restitution": 0.25},
        # 躯干 + 发光反应堆胸核
        {"shape": "box", "pos": [0, 3.25, 0], "size": [2.7, 2.1, 1.3], "color": "#0ea5e9", "material": "metal", "mass": 3.5, "restitution": 0.3},
        {"shape": "sphere", "pos": [0, 3.35, 0.72], "size": [0.42, 0.42, 0.42], "color": "#22d3ee", "material": "neon", "mass": 0.6, "restitution": 0.7},
        # 双肩 + 双臂
        {"shape": "sphere", "pos": [-1.85, 3.9, 0], "size": [0.52, 0.52, 0.52], "color": "#f43f5e", "material": "neon", "mass": 1.0, "restitution": 0.4},
        {"shape": "sphere", "pos": [1.85, 3.9, 0], "size": [0.52, 0.52, 0.52], "color": "#f43f5e", "material": "neon", "mass": 1.0, "restitution": 0.4},
        {"shape": "cylinder", "pos": [-1.95, 2.65, 0], "size": [0.34, 1.7, 0.34], "color": "#94a3b8", "material": "metal", "mass": 1.4, "restitution": 0.3},
        {"shape": "cylinder", "pos": [1.95, 2.65, 0], "size": [0.34, 1.7, 0.34], "color": "#94a3b8", "material": "metal", "mass": 1.4, "restitution": 0.3},
        # 头部 + 发光目镜 + 天线
        {"shape": "box", "pos": [0, 4.95, 0], "size": [1.3, 1.15, 1.15], "color": "#e2e8f0", "material": "metal", "mass": 1.6, "restitution": 0.35},
        {"shape": "box", "pos": [0, 5.0, 0.62], "size": [0.95, 0.28, 0.16], "color": "#facc15", "material": "neon", "mass": 0.4, "restitution": 0.5},
        {"shape": "cone", "pos": [0, 5.95, 0], "size": [0.22, 0.8, 0.22], "color": "#f43f5e", "material": "neon", "mass": 0.4, "restitution": 0.5},
        # 旁边一艘太空火箭
        {"shape": "cylinder", "pos": [4.6, 1.8, -1.2], "size": [0.68, 3.5, 0.68], "color": "#f8fafc", "material": "metal", "mass": 2.2, "restitution": 0.35},
        {"shape": "cone", "pos": [4.6, 4.25, -1.2], "size": [0.72, 1.4, 0.72], "color": "#f43f5e", "material": "neon", "mass": 1.0, "restitution": 0.4},
        {"shape": "torus", "pos": [4.6, 0.45, -1.2], "size": [0.78, 0.78, 0.78], "color": "#fb923c", "material": "neon", "mass": 1.1, "restitution": 0.5},
    ]
    return {
        "id": "mech_robot",
        "title": "🤖 机甲与太空火箭",
        "category": "ai3d",
        "description": "多部件拼装的发光机甲与太空火箭雕塑，开启「✨ 泛光」再用炮弹轰成零件超爽！",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [1.5, 5.8, 13.5], "target": [1.2, 2.8, 0]},
        "objects": objects,
        "effects": [],
    }


def _volcano_sandbox_preset() -> dict[str, Any]:
    """火山喷发沙盒：火山锥 + 持续喷发熔岩火球与火焰粒子。"""
    objects = [
        # 静态火山锥体
        {"shape": "cone", "pos": [0, 1.8, 0], "size": [3.8, 3.6, 3.8], "color": "#292524", "material": "matte", "mass": 0, "restitution": 0.4},
        # 火山口发光熔岩环
        {"shape": "torus", "pos": [0, 3.55, 0], "rot": [math.pi / 2, 0, 0], "size": [0.9, 0.9, 0.9], "color": "#f97316", "material": "neon", "mass": 0, "restitution": 0.5},
    ]
    # 初始喷出的 18 颗炽热熔岩石
    for i in range(18):
        ang = (i / 18) * math.pi * 2
        objects.append({
            "shape": "octahedron" if i % 2 == 0 else "sphere",
            "pos": [round(math.cos(ang) * 0.5, 2), round(4.4 + (i % 4) * 0.55, 2), round(math.sin(ang) * 0.5, 2)],
            "size": [0.42, 0.42, 0.42],
            "color": "#f97316" if i % 2 == 0 else "#ef4444",
            "material": "neon",
            "mass": 1.1,
            "restitution": 0.65,
            "vel": [round(math.cos(ang) * 4.5, 2), round(8.5 + (i % 3) * 2.0, 2), round(math.sin(ang) * 4.5, 2)],
        })
    return {
        "id": "volcano_sandbox",
        "title": "🌋 火山熔岩喷发沙盒",
        "category": "physics",
        "description": "自带火焰粒子喷泉与滚烫熔岩石持续喷发，开启泛光超震撼！",
        "theme": "sunset_lab",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [0, 7.2, 14.5], "target": [0, 3.2, 0]},
        "objects": objects,
        "effects": [{"type": "fire_fountain", "enabled": True}, {"type": "trails", "enabled": True}],
    }


def _fountain_sandbox_preset() -> dict[str, Any]:
    """彩虹喷泉沙盒：中心喷泉 + 星尘雪花 + 拖尾粒子。"""
    objects = [
        {"shape": "cylinder", "pos": [0, 0.35, 0], "size": [2.8, 0.7, 2.8], "color": "#1e293b", "material": "glass", "mass": 0, "restitution": 0.85},
    ]
    colors = ["#38bdf8", "#f43f5e", "#facc15", "#34d399", "#a855f7", "#fb923c"]
    for i in range(24):
        ang = (i / 24) * math.pi * 2 * 2
        objects.append({
            "shape": ["sphere", "torus", "octahedron"][i % 3],
            "pos": [round(math.cos(ang) * 0.6, 2), round(1.5 + (i % 5) * 0.45, 2), round(math.sin(ang) * 0.6, 2)],
            "size": [0.46, 0.46, 0.46],
            "color": colors[i % len(colors)],
            "material": "neon",
            "mass": 0.85,
            "restitution": 0.92,
            "vel": [round(math.cos(ang) * 3.8, 2), round(9.5 + (i % 4) * 1.4, 2), round(math.sin(ang) * 3.8, 2)],
        })
    return {
        "id": "fountain_sandbox",
        "title": "⛲ 彩虹粒子喷泉沙盒",
        "category": "physics",
        "description": "24 个霓虹弹力球带运动拖尾与星尘飘雪漫天飞舞，解压神沙盒！",
        "theme": "deep_space",
        "gravity": [0, -7.2, 0],
        "camera": {"pos": [0, 6.8, 13.8], "target": [0, 3.5, 0]},
        "objects": objects,
        "effects": [{"type": "snow", "enabled": True}, {"type": "trails", "enabled": True}],
    }


def _mega_pyramid_sandbox() -> dict[str, Any]:
    """终极积木金字塔沙盒：5层 3D 金字塔 + 自动烟花庆祝。"""
    objects = []
    colors = ["#f43f5e", "#fb923c", "#facc15", "#34d399", "#38bdf8"]
    for lvl in range(5):
        n = 5 - lvl
        y = 0.46 + lvl * 0.92
        for ix in range(n):
            for iz in range(n):
                if lvl < 3 and 0 < ix < n - 1 and 0 < iz < n - 1:
                    continue  # 空心外墙减轻物体数且更容易坍塌
                objects.append({
                    "shape": "box",
                    "pos": [round((ix - (n - 1) / 2) * 1.05, 2), round(y, 2), round((iz - (n - 1) / 2) * 1.05, 2)],
                    "size": [0.95, 0.88, 0.95],
                    "color": colors[lvl % len(colors)],
                    "material": "neon" if lvl == 4 else "matte",
                    "mass": 1.2,
                    "restitution": 0.35,
                })
    return {
        "id": "mega_pyramid",
        "title": "🔺 终极金字塔沙盒",
        "category": "physics",
        "description": "5 层彩虹金字塔 + 天空自动烟花秀，用连发机枪或冲击波轰个痛快！",
        "theme": "cyber_neon",
        "gravity": [0, -9.8, 0],
        "camera": {"pos": [7.5, 7.0, 12.5], "target": [0, 2.4, 0]},
        "objects": objects,
        "effects": [{"type": "fireworks", "enabled": True}],
    }


PRESETS: list[dict[str, Any]] = [
    _castle_preset(),
    _volcano_sandbox_preset(),
    _fountain_sandbox_preset(),
    _mega_pyramid_sandbox(),
    _mech_robot_preset(),
    _wrecking_ball_preset(),
    _spinner_arena_preset(),
    _catapult_seesaw_preset(),
    _domino_spiral_preset(),
    _zero_g_orbit_preset(),
    _music_matrix_preset(),
    _cyber_bowling_preset(),
]

AI_PROMPT_IDEAS: list[dict[str, str]] = [
    {
        "label": "🗼 霓虹玻璃摩天塔",
        "mode": "scene",
        "prompt": "在赛博朋克霓虹主题下搭一座8层高的发光玻璃和金色金属混合高塔，旁边放2颗高速飞来的金属炮弹",
    },
    {
        "label": "🌙 月球弹力游乐场",
        "mode": "scene",
        "prompt": "月球低重力环境，放两个倾斜的金属跳台和25个五颜六色的高弹力球和甜甜圈",
    },
    {
        "label": "🌪️ 召唤3D龙卷风风暴",
        "mode": "command",
        "prompt": "开启龙卷风模式，再从天空降下25个霓虹方块和水晶，把它们全部卷上天",
    },
    {
        "label": "🎵 开启电音弹跳派对",
        "mode": "command",
        "prompt": "切换到赛博霓虹主题，开启音乐律动模式，下20个发光球一起跟着节奏蹦迪",
    },
    {
        "label": "💥 慢动作中心大爆破",
        "mode": "command",
        "prompt": "在场景中心引爆一次强力冲击波，然后把时间调成0.25倍子弹时间慢动作",
    },
    {
        "label": "🙃 重力反转升空",
        "mode": "command",
        "prompt": "把重力反转向上，让所有物体慢慢飘向天空",
    },
]
