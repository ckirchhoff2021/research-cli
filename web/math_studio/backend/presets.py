"""内置经典曲线/曲面预设，前端一键加载。"""
from __future__ import annotations


def s(label, color, **kw):
    d = {"label": label, "color": color}
    d.update(kw)
    return d


PRESETS = [
    # ── 2D 直角坐标 ─────────────────────────────
    {
        "id": "sinc",
        "category": "2D 直角坐标",
        "emoji": "〰️",
        "spec": {
            "title": "辛格函数 sinc(x)",
            "mode": "yfx",
            "ranges": {"x": ["-8*pi", "8*pi"]},
            "samples": 1200,
            "series": [s("sin(x)/x", "#3d7dc9", expr="sin(x)/(x+0.00001)")],
            "explanation": "sinc 函数，信号处理中的经典波形，x=0 处极限为 1。",
        },
    },
    {
        "id": "damped",
        "category": "2D 直角坐标",
        "emoji": "🌊",
        "spec": {
            "title": "阻尼振荡",
            "mode": "yfx",
            "ranges": {"x": ["0", "6*pi"]},
            "samples": 1000,
            "series": [
                s("包络 e^(-x/8)", "#e0a32e", expr="exp(-x/8)"),
                s("阻尼波", "#e0594d", expr="exp(-x/8)*cos(3*x)"),
                s("负包络", "#e0a32e", expr="-exp(-x/8)"),
            ],
            "explanation": "振幅随指数衰减的余弦振荡，类似弹簧振子的能量耗散。",
        },
    },
    {
        "id": "lissajous",
        "category": "2D 参数曲线",
        "emoji": "🌀",
        "spec": {
            "title": "利萨茹曲线 3:2",
            "mode": "parametric2d",
            "ranges": {"t": ["0", "2*pi"]},
            "samples": 1200,
            "series": [s("利萨茹", "#7b5cff", x="sin(3*t+pi/2)", y="sin(2*t)")],
            "explanation": "两个垂直简谐振动的合成轨迹，频率比 3:2、相位差 π/2。",
        },
    },
    {
        "id": "heart",
        "category": "2D 参数曲线",
        "emoji": "❤️",
        "spec": {
            "title": "心形曲线",
            "mode": "parametric2d",
            "ranges": {"t": ["0", "2*pi"]},
            "samples": 900,
            "series": [s("爱心", "#e0594d",
                         x="16*sin(t)^3",
                         y="13*cos(t)-5*cos(2*t)-2*cos(3*t)-cos(4*t)")],
            "explanation": "经典心形参数方程，t 走完 2π 描出一颗爱心。",
        },
    },
    {
        "id": "butterfly",
        "category": "2D 极坐标",
        "emoji": "🦋",
        "spec": {
            "title": "蝴蝶曲线",
            "mode": "polar",
            "ranges": {"theta": ["0", "12*pi"]},
            "samples": 2400,
            "series": [s("蝴蝶", "#b14bd8",
                         r="exp(cos(theta))-2*cos(4*theta)+sin(theta/12)^5")],
            "explanation": "Temple Fay 蝴蝶曲线，极径随角度复杂变化，多圈缠绕成蝶翼。",
        },
    },
    {
        "id": "rose",
        "category": "2D 极坐标",
        "emoji": "🌹",
        "spec": {
            "title": "八叶玫瑰线",
            "mode": "polar",
            "ranges": {"theta": ["0", "2*pi"]},
            "samples": 1600,
            "series": [s("r=cos(4θ)", "#e0594d", r="cos(4*theta)"),
                       s("r=0.6sin(4θ)", "#e0a32e", r="0.6*sin(4*theta)")],
            "explanation": "玫瑰线 r=cos(nθ)：n 为偶数时花瓣数为 2n，这里 n=4 共八叶。",
        },
    },
    {
        "id": "spiral",
        "category": "2D 极坐标",
        "emoji": "🐚",
        "spec": {
            "title": "阿基米德螺线",
            "mode": "polar",
            "ranges": {"theta": ["0", "8*pi"]},
            "samples": 1600,
            "series": [s("r=0.5θ", "#3a9d6d", r="0.5*theta")],
            "explanation": "极径与角度成正比，相邻螺距恒定，蚊香与发条的形状。",
        },
    },
    # ── 3D 曲面 ─────────────────────────────────
    {
        "id": "saddle",
        "category": "3D 直角曲面",
        "emoji": "🐴",
        "spec": {
            "title": "马鞍面（双曲抛物面）",
            "mode": "zfx",
            "ranges": {"x": ["-3", "3"], "y": ["-3", "3"]},
            "grid": 80,
            "series": [{"label": "z=x²-y²", "colorscale": "Viridis", "expr": "x^2-y^2"}],
            "explanation": "一个方向上凹、另一方向上凸的直纹曲面，原点是典型的鞍点。",
        },
    },
    {
        "id": "ripple",
        "category": "3D 直角曲面",
        "emoji": "💧",
        "spec": {
            "title": "水波涟漪",
            "mode": "zfx",
            "ranges": {"x": ["-8", "8"], "y": ["-8", "8"]},
            "grid": 110,
            "series": [{"label": "sin(r)/r", "colorscale": "Blues",
                        "expr": "2.5*sin(sqrt(x^2+y^2))/(sqrt(x^2+y^2)+0.001)"}],
            "explanation": "二维 sinc 函数，像水面投下石子后扩散的同心波纹。",
        },
    },
    {
        "id": "monkey",
        "category": "3D 直角曲面",
        "emoji": "🐵",
        "spec": {
            "title": "猴鞍面",
            "mode": "zfx",
            "ranges": {"x": ["-2.5", "2.5"], "y": ["-2.5", "2.5"]},
            "grid": 90,
            "series": [{"label": "z=x³-3xy²", "colorscale": "Turbo",
                        "expr": "x^3-3*x*y^2"}],
            "explanation": "猴鞍有三个凹陷（两条腿加一条尾巴），是普通马鞍面的高阶版本。",
        },
    },
    {
        "id": "sphere",
        "category": "3D 参数曲面",
        "emoji": "🌐",
        "spec": {
            "title": "球面",
            "mode": "parametric3d",
            "ranges": {"u": ["0", "2*pi"], "v": ["0", "pi"]},
            "grid": 90,
            "series": [{"label": "单位球", "colorscale": "Earth",
                        "x": "cos(u)*sin(v)", "y": "sin(u)*sin(v)", "z": "cos(v)"}],
            "explanation": "球坐标参数化：u 是经度、v 是极角，半径为 1。",
        },
    },
    {
        "id": "torus",
        "category": "3D 参数曲面",
        "emoji": "🍩",
        "spec": {
            "title": "环面（甜甜圈）",
            "mode": "parametric3d",
            "ranges": {"u": ["0", "2*pi"], "v": ["0", "2*pi"]},
            "grid": 90,
            "series": [{"label": "环面 R=2,r=0.8", "colorscale": "Sunset",
                        "x": "(2+0.8*cos(v))*cos(u)",
                        "y": "(2+0.8*cos(v))*sin(u)",
                        "z": "0.8*sin(v)"}],
            "explanation": "圆绕同轴外轴旋转一周扫出的曲面，R 是管心半径，r 是管半径。",
        },
    },
    {
        "id": "mobius",
        "category": "3D 参数曲面",
        "emoji": "♾️",
        "spec": {
            "title": "莫比乌斯带",
            "mode": "parametric3d",
            "ranges": {"u": ["0", "2*pi"], "v": ["-1", "1"]},
            "grid": 80,
            "series": [{"label": "莫比乌斯", "colorscale": "Rainbow",
                        "x": "(2+v/2*cos(u/2))*cos(u)",
                        "y": "(2+v/2*cos(u/2))*sin(u)",
                        "z": "v/2*sin(u/2)"}],
            "explanation": "只有一个面、一条边界的神奇曲面，纸条扭转 180° 后首尾相接。",
        },
    },
    {
        "id": "shell",
        "category": "3D 参数曲面",
        "emoji": "🐚",
        "spec": {
            "title": "海螺曲面",
            "mode": "parametric3d",
            "ranges": {"u": ["0", "6*pi"], "v": ["0", "2*pi"]},
            "grid": 110,
            "series": [{"label": "鹦鹉螺式螺旋", "colorscale": "Magma",
                        "x": "u*cos(u)*(2+cos(v))/12",
                        "y": "u*sin(u)*(2+cos(v))/12",
                        "z": "u*sin(v)/12"}],
            "explanation": "半径随参数线性增长的螺旋扫描曲面，形似鹦鹉螺的对数螺旋壳。",
        },
    },
]
