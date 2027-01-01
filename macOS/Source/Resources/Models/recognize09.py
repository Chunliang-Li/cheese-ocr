"""Image preprocessing from the CPU engine; no training or previous model entry points."""
import math
import cv2
import numpy as np


def pieces(im):
    """Retain all pixels apart from a verified vertical gutter separating cells."""
    h, w = im.shape[:2]
    if w < 5*h:
        return [im]
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    level, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU | cv2.THRESH_BINARY)
    content = (gray < min(202, max(70, level + 15))).any(axis=0)
    xs = np.flatnonzero(content)
    if len(xs) < 2:
        return [im]
    cuts = np.flatnonzero(np.diff(xs) > 1.35*h)
    if not len(cuts):
        return [im]
    pad = max(2, round(.13*h))
    start = [0]+[max(0, int(xs[k+1])-pad) for k in cuts]
    end = [min(w, int(xs[k])+pad+1) for k in cuts]+[w]
    return [im[:,a:b].copy() for a,b in zip(start,end)]


def bucket(im, scale=1.):
    h,w = im.shape[:2]
    width = 48*w/h*scale
    return next((k for k in (320, 640, 960, 1280, 1600, 1920) if width <= k),1920)


def resized(im, width, scale=1.):
    h,w = im.shape[:2]
    true_w = min(width, max(1, math.ceil(48*w/h*scale)))
    out = np.zeros((3,48,width), dtype=np.float32)
    z=cv2.resize(im,(true_w,48),interpolation=cv2.INTER_LINEAR)
    out[:,:,:true_w] = z.transpose(2,0,1).astype('float32')/127.5-1.
    return out
