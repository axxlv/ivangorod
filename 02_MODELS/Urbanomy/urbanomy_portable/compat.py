"""Адаптер для семи типов BlocksNet и нормированных бинарных весов PySAL."""
from enum import Enum
from types import SimpleNamespace
import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist

from .constants import ORIGINAL_FEATURES

LandUse = Enum("LandUse", {k.upper(): k for k in ORIGINAL_FEATURES[:7]})


def distances(points):
    xy = np.column_stack((points.x, points.y))
    return cdist(xy, xy)


class DistanceBand:
    @classmethod
    def from_dataframe(cls, frame, threshold, binary, silence_warnings):
        assert binary and frame.crs.to_epsg() == 32635
        assert frame.index.equals(pd.RangeIndex(len(frame)))
        d = distances(frame.centroid)
        linked = (d > 0) & (d <= threshold)
        return SimpleNamespace(
            neighbors={i: np.flatnonzero(row) for i, row in enumerate(linked)},
            matrix=linked / linked.sum(axis=1, keepdims=True).clip(min=1),
        )


def lag_spatial(weight, series):
    assert weight.transform == "r"
    return weight.matrix @ series.to_numpy(dtype=float)


def calculate_distance_matrix(frame):
    return np.rint(distances(frame.representative_point()))


def area_accessibility(minutes, frame):
    mean = np.average(minutes, weights=frame.site_area, axis=1)
    return pd.DataFrame({"area_accessibility": mean}, index=frame.index)


def get_strelka_morphotypes(frame):
    # Границы классов из BlocksNet 1.0.0a9, analysis/morphotypes/strelka.py.
    def classify(levels, density, housing):
        if density <= 0:
            return None
        if levels < 4:
            if housing < .05:
                return "low-rise non-residential"
            return "individual residential" if density <= .1 else "low-rise model"
        if levels < 9:
            if housing < .2:
                return "mid-rise non-residential"
            if housing < .45:
                return "mid-rise microdistrict" if density <= .8 else "mid-rise block"
            return "central model" if housing >= .6 and density > 1.5 else "mid-rise"
        if housing < .1:
            return "high-rise non-residential"
        return "high-rise soviet microdistrict" if density <= 1.5 else "high-rise modern microdistrict"

    return pd.DataFrame({"morphotype": [classify(*r) for r in frame.itertuples(index=False)]},
                        index=frame.index)
