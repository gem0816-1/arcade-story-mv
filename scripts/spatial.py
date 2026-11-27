"""Render project-specific textured quads with a perspective camera and depth testing."""
import math
from bisect import bisect_right
from functools import lru_cache

import numpy as np
from PIL import Image


def vector(value):
    a = np.asarray(value, dtype="f4")
    if a.shape != (3,) or not np.isfinite(a).all():
        raise ValueError("空间坐标需要三个有限数值")
    return a


def normalized(v):
    length = np.linalg.norm(v)
    if length < 1e-6:
        raise ValueError("镜头位置与注视点须分开，视线须与朝上方向错开")
    return v / length


def validate(camera, shot, assets):
    keys = camera["keys"]
    for k in keys:
        forward = normalized(vector(k["look"])-vector(k["eye"]))
        normalized(np.cross(forward, [0,1,0]))
    if not 10 <= float(camera.get("fov", 48)) <= 100:
        raise ValueError("空间镜头垂直视角应在 10 到 100 度之间")
    surfaces = shot.get("surfaces")
    if not surfaces:
        raise ValueError("空间镜头需要用本项目素材搭建 surfaces")
    for surface in surfaces:
        if surface["asset"] not in assets:
            raise ValueError("空间贴图须使用本项目已登记素材")
        corners = [vector(v) for v in surface["corners"]]
        if len(corners) != 4:
            raise ValueError("每个贴图面须按左上、右上、左下、右下指定四点")
        if np.linalg.norm(np.cross(corners[1]-corners[0],corners[2]-corners[0])) < 1e-6:
            raise ValueError("贴图面没有面积")
    if shot.get("cast") or shot.get("foreground") or shot.get("layers"):
        raise ValueError("空间镜头的人物和前景都放在 surfaces 中，封面可单设 cover.cast")


def view_projection(camera, u, aspect):
    keys = camera["keys"]
    i = min(len(keys)-2, max(0,bisect_right([k["t"] for k in keys],u)-1))
    a,b = keys[i:i+2]
    t = (u-a["t"])/(b["t"]-a["t"])
    if camera.get("ease","smooth") == "smooth":
        t = t*t*(3-2*t)
    eye = (1-t)*vector(a["eye"]) + t*vector(b["eye"])
    aim = (1-t)*vector(a["look"]) + t*vector(b["look"])
    front = normalized(aim-eye)
    right = normalized(np.cross(front,[0,1,0]))
    up = np.cross(right,front)
    view = np.eye(4)
    view[:3,:3] = [right, up, -front]
    view[:3,3] = -view[:3,:3] @ eye
    f = 1/math.tan(math.radians(camera.get("fov",48)) / 2)
    near, far = .02, 2000.
    proj = np.array([[f/aspect,0,0,0],[0,f,0,0],[0,0,(far+near)/(near-far),
                     2*far*near/(near-far)],[0,0,-1,0]])
    return np.asarray((proj@view).T, dtype="f4").tobytes()


class SpatialStage:
    def __init__(self, film):
        try:
            import moderngl
        except ImportError as e:
            raise ValueError("空间运镜需要 ModernGL，请运行 setup.ps1 -Spatial") from e
        self.gl = moderngl
        self.film = film
        self.ctx = ctx = moderngl.create_standalone_context(require=330)
        self.target = ctx.simple_framebuffer(film.size, components=4)
        self.shader = ctx.program(vertex_shader="""#version 330
            in vec3 pos; in vec2 uv; uniform mat4 vp; out vec2 texcoord;
            void main(){ gl_Position=vp*vec4(pos,1); texcoord=uv; }""",
            fragment_shader="""#version 330
            uniform sampler2D art; in vec2 texcoord; out vec4 color;
            void main(){ color=texture(art,texcoord); if(color.a<0.5) discard; }""")
        self.shader["art"] = 0
        self.uvs = np.asarray([(0,0),(1,0),(0,1),(1,1)],dtype="f4")

    @lru_cache(128)
    def mesh(self, si, index):
        surface = self.film.all_shots[si]["surfaces"][index]
        vertices = np.column_stack((surface["corners"],self.uvs)).astype("f4")
        buf = self.ctx.buffer(vertices.tobytes())
        return self.ctx.vertex_array(self.shader,[(buf,"3f 2f","pos","uv")])

    @lru_cache(40)
    def texture(self, si, asset, index):
        art = self.film.cel(si,asset,index).convert("RGBA")
        texture = self.ctx.texture(art.size,4,art.tobytes(),alignment=1)
        texture.filter = (self.gl.NEAREST,self.gl.NEAREST)
        texture.repeat_x = texture.repeat_y = False
        return texture

    def render(self, si, f, u, backdrop):
        self.target.use()
        self.target.clear(0,0,0,0,depth=1)
        self.ctx.enable(self.gl.DEPTH_TEST)
        size = self.film.size
        self.shader["vp"].write(view_projection(self.film.cameras[si],u,size[0]/size[1]))
        for i, surface in enumerate(self.film.all_shots[si]["surfaces"]):
            key = surface["asset"]
            k = int(f*surface.get("fps",8)/30) % len(self.film.assets[key])
            self.texture(si,key,k).use(0)
            self.mesh(si,i).render(mode=self.gl.TRIANGLE_STRIP)
        image = Image.frombytes("RGBA",size,self.target.read(components=4,alignment=1))
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        out = backdrop.copy()
        out.paste(image,(0,0),image)
        return out
