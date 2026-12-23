import cv2
import numpy as np
from tqdm import trange
import math
from PIL import Image
import random
from pp import greedy_linemerge_reorder_kdtree


random.seed(4)


def draw_polyline(ad, vertices: list[tuple[float, float]]):
    if len(vertices) >= 2:
        ad.draw_path([[x, y] for (x, y) in vertices])
    elif len(vertices) == 1:
        ad.moveto(vertices[0][0], vertices[0][1])

from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class markframe:
    x: float
    y: float
    w: float
    h: float

from copy import deepcopy

def draw_paths_in_frame(ad, paths: list[list[tuple[float,float]]], frame: markframe):
    new_paths = []
    for path in paths:
        p = []
        for point in path:
            if point[0] > frame.x and point[1] > frame.y and point[0] < frame.x + frame.w and point[1] < frame.y + frame.h:
                p.append(point)
            else:
                if len(p) > 0:
                    new_paths.append(deepcopy(p))
                    p = []
        if len(p) > 0:
            new_paths.append(deepcopy(p))
    for path in new_paths:
        draw_polyline(ad, path)




def main():
    from fake_ad import FakeAD

    try:
        ad = FakeAD()
    except Exception as e:
        from pyaxidraw import axidraw
        ad = axidraw.AxiDraw()

    ad.interactive()
    ad.options.speed_pendown = 80
    ad.options.speed_penup = 80
    ad.options.pen_rate_lower = 100
    ad.options.pen_rate_raise = 100
    if not ad.connect():
        return 1

    ad.penup()






    ad.penup()
    ad.goto(0, 0)
    ad.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
