"""Is this face the same photograph as that face? A check on pixels, not on who the person is.

Two posters can carry one photograph: a group poster shows each member's photo, and
a photo can be filed on two posters. A face embedding cannot tell that case apart from
two people who look alike, and a person must not decide it from the faces. This check
asks only whether the two pictures are copies of one photograph, resized, recompressed,
cropped, or re-toned, the way `eval/lfw_corrections.json` asks it of LFW files.

Each face's surroundings are cut out at the same scale (the window is 2 * WINDOW_FACES
face-widths across, WINDOW_PX pixels), keypoints are matched, and one move-scale-turn
is fitted (RANSAC). A copy keeps most keypoints in place under that one move. Two
different photographs, even of one person against the same background, do not move the
face's own pixels onto each other. All of these must hold:

- at least MIN_INLIERS keypoints agree with the fitted move, and at least MIN_FRACTION
  of the keypoints the smaller picture has;
- the move is close to "no move" (the windows are already centred and scaled on each
  face): scale within SCALE_SLACK, turn within TURN_SLACK degrees, and the face centre
  moved by at most CENTRE_SLACK face-widths;
- after the move, the pixels inside the face box correlate at FACE_NCC or more.

The thresholds were set on LFW (eval/README.md, "Same photograph"): copies made by
resizing, recompressing, cropping, re-toning, and pasting into a montage, against
the most alike different photographs of one person.
"""

import numpy as np

WINDOW_PX = 200
WINDOW_FACES = 1.6
MIN_INLIERS = 20
MIN_FRACTION = 0.3
SCALE_SLACK = 0.15
TURN_SLACK = 10.0
CENTRE_SLACK = 0.15
FACE_NCC = 0.95
RATIO = 0.75
REPROJECTION_PX = 3.0


def _window(gray, rect):
    """The face's surroundings, centred and scaled on the face box, and where the picture is."""
    from PIL import Image

    x, y, w, h = rect
    f = WINDOW_PX / (2 * WINDOW_FACES * max(w, h, 1))
    width, height = max(1, round(gray.width * f)), max(1, round(gray.height * f))
    small = np.asarray(gray.resize((width, height), Image.LANCZOS), dtype=np.uint8)
    x0 = int(round((x + w / 2) * f - WINDOW_PX / 2))
    y0 = int(round((y + h / 2) * f - WINDOW_PX / 2))
    out = np.zeros((WINDOW_PX, WINDOW_PX), np.uint8)
    inside = np.zeros((WINDOW_PX, WINDOW_PX), np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(width, x0 + WINDOW_PX), min(height, y0 + WINDOW_PX)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0] = small[sy0:sy1, sx0:sx1]
        inside[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0] = 255
    return out, inside


def _gray(path):
    from PIL import Image

    with Image.open(path) as img:
        img.seek(0)
        return img.convert("L")


def compare(path_a, rect_a, path_b, rect_b):
    """The measurements and the verdict for one face in each of two pictures."""
    import cv2

    a, inside_a = _window(_gray(path_a), rect_a)
    b, inside_b = _window(_gray(path_b), rect_b)
    sift = cv2.SIFT_create()
    ka, da = sift.detectAndCompute(a, inside_a)
    kb, db = sift.detectAndCompute(b, inside_b)
    result = {"inliers": 0, "fraction": 0.0, "scale": None, "turn": None, "centre_moved": None, "face_ncc": None,
              "same": False}
    if da is None or db is None or len(ka) < 3 or len(kb) < 3:
        return result
    good = [m for m, n in (p for p in cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2) if len(p) == 2)
            if m.distance < RATIO * n.distance]
    if len(good) < 3:
        return result
    src = np.float32([ka[m.queryIdx].pt for m in good])
    dst = np.float32([kb[m.trainIdx].pt for m in good])
    move, kept = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=REPROJECTION_PX,
                                             maxIters=5000, confidence=0.999, refineIters=10)
    if move is None:
        return result
    inliers = int(kept.sum())
    scale = float(np.hypot(move[0, 0], move[1, 0]))
    turn = float(np.degrees(np.arctan2(move[1, 0], move[0, 0])))
    centre = np.array([WINDOW_PX / 2, WINDOW_PX / 2, 1.0])
    face_px = WINDOW_PX / (2 * WINDOW_FACES)
    moved = float(np.hypot(*(move @ centre - centre[:2])) / face_px)
    # The face box of `a`, moved onto `b`, against `b`'s pixels there.
    warped = cv2.warpAffine(a, move, (WINDOW_PX, WINDOW_PX), flags=cv2.INTER_LINEAR)
    seen = cv2.warpAffine(inside_a, move, (WINDOW_PX, WINDOW_PX), flags=cv2.INTER_NEAREST) > 0
    lo, hi = int(WINDOW_PX / 2 - face_px / 2), int(WINDOW_PX / 2 + face_px / 2)
    box = np.zeros_like(seen)
    box[lo:hi, lo:hi] = True
    both = box & seen & (inside_b > 0)
    face_ncc = None
    if both.sum() >= 0.5 * box.sum():
        p = warped[both].astype(np.float64) - warped[both].mean()
        q = b[both].astype(np.float64) - b[both].mean()
        d = np.sqrt((p * p).sum() * (q * q).sum())
        face_ncc = float((p * q).sum() / d) if d > 0 else None
    fraction = inliers / max(1, min(len(ka), len(kb)))
    same = (inliers >= MIN_INLIERS and fraction >= MIN_FRACTION and abs(scale - 1) <= SCALE_SLACK
            and abs(turn) <= TURN_SLACK and moved <= CENTRE_SLACK and face_ncc is not None and face_ncc >= FACE_NCC)
    return {"inliers": inliers, "fraction": round(fraction, 3), "scale": round(scale, 3), "turn": round(turn, 2),
            "centre_moved": round(moved, 3), "face_ncc": None if face_ncc is None else round(face_ncc, 3),
            "same": bool(same)}
