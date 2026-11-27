"""Project artwork onto depth planes. HUD coordinates remain in screen space."""
import math
from bisect import bisect_right

from PIL import Image

GRIDS = {"fine": (960, 540), "classic": (480, 270), "native": (1920, 1080)}
LABELS = {"fixed": "固定", "truck": "横移", "push": "推进", "pull": "拉远",
          "orbit": "小弧环绕", "through": "穿过前景", "path": "自定路线", "spatial": "空间运镜"}


def grid_size(name):
    if name not in GRIDS:
        raise ValueError("pixel_grid 可选 fine、classic 或 native")
    return GRIDS[name]


def finite(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("镜头参数应为有限数值")
    return value


def camera_spec(value):
    spec = {"mode": value} if isinstance(value, str) else value
    if not isinstance(spec, dict) or spec.get("mode") not in LABELS:
        raise ValueError("请指定支持的 camera.mode")
    mode = spec["mode"]
    if mode in ("path", "spatial"):
        keys = spec.get("keys", [])
        times = [finite(k["t"]) for k in keys]
        if len(times) < 2 or times[0] != 0 or times[-1] != 1 or times != sorted(set(times)):
            raise ValueError("镜头关键帧 t 须从 0 到 1 严格递增")
        for k in keys:
            for axis in ("x", "y", "z", "yaw"):
                finite(k.get(axis, 0))
            if abs(k.get("yaw", 0)) > 55:
                raise ValueError("分层镜头单侧转角上限为 55 度")
    if spec.get("ease", "smooth") not in ("smooth", "linear"):
        raise ValueError("镜头曲线可选 smooth 或 linear")
    return spec


def background_margin(spec):
    return {"truck": 1.12, "orbit": 1.5, "path": 1.5}.get(spec["mode"], 1)


def pose(spec, u):
    mode = spec["mode"]
    def ease(v):
        return v if spec.get("ease") == "linear" else v * v * (3 - 2 * v)
    if mode == "path":
        keys = spec["keys"]
        i = max(0, min(len(keys)-2, bisect_right([k["t"] for k in keys], u)-1))
        a, b = keys[i:i+2]
        v = ease((u-a["t"])/(b["t"]-a["t"]))
        return tuple(a.get(k, 0) + v*(b.get(k, 0)-a.get(k, 0)) for k in ("x","y","z","yaw"))
    v = ease(u)
    if mode == "orbit":
        theta = math.radians(-13 + 26*v)
        return (1.9*math.sin(theta), 0, 1.9*(1-math.cos(theta)), -math.degrees(theta))
    if mode == "truck":
        return (-0.13 + 0.26*v, 0, 0, 0)
    if mode in ("push", "pull", "through"):
        z = {"push": 0.44*v, "pull": 0.44*(1-v), "through": 1.05*v}[mode]
        return (0, 0, z, 0)
    return (0, 0, 0, 0)


def project(plane, position, depth, overscan=1, background=False):
    """Inverse pinhole projection from screen to a front-facing textured plane."""
    x, y, z, yaw = position
    if depth <= z + 0.01:
        if background:
            raise ValueError("镜头越过了远景，请加大 scene_depth 或缩短路线")
        return None
    if position == (0, 0, 0, 0) and overscan == 1:
        return plane
    w, h = plane.size
    cx, cy = w/2, h/2
    ct = math.cos(math.radians(yaw))
    st = math.sin(math.radians(yaw))
    # Pixel (px, py) emits a ray whose forward component is den = e*px + d.
    e, d = -st/w, ct + st*cx/w
    dist = depth-z
    units = w/(depth*overscan)
    bx, by = cx+units*x, cy+units*y
    ax = bx*e + units*dist*ct/w
    ox = bx*d + units*dist*(st-ct*cx/w)
    ay = by*e
    sy = units*dist/w
    oy = by*d - sy*cy
    coeffs = (ax/d, 0, ox/d, ay/d, sy/d, oy/d, e/d, 0)
    if background:
        # A camera that exposes the edge needs a wider establishing composition.
        corners = [(px, py) for px in (0, w) for py in (0, h)]
        uv = [((ax*px+ox)/(e*px+d), (ay*px+sy*py+oy)/(e*px+d)) for px,py in corners]
        if any(u < -0.01 or v < -0.01 or u > w+0.01 or v > h+0.01 for u,v in uv):
            raise ValueError("运镜露出远景边缘，请增大镜头 scene_overscan 并预留远景构图")
    return plane.transform((w,h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.NEAREST)
