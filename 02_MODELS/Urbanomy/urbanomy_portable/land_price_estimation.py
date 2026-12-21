"""Tools for estimating land prices using spatial lag features."""

from __future__ import annotations

from typing import Mapping, Sequence, Any

import geopandas as gpd
import numpy as np
import pandas as pd
from .compat import DistanceBand, lag_spatial

from .compat import LandUse

from .constants import CATEGORICAL_FEATURES, ORIGINAL_FEATURES, RADIUS_LIST, SERVICE_FEATURES


class LandPriceEstimator:
    """Estimate land prices for blocks using a pretrained regression model.

    Parameters
    ----------
    model : object
        Fitted regression model exposing a ``predict`` method that accepts a
        pandas DataFrame and returns unit-price predictions.
    blocks : geopandas.GeoDataFrame
        Blocks dataset containing the geometry and all required base features.
    radius_list : Sequence[float], optional
        Distance thresholds used to build spatial weights. Defaults to
        ``(300, 500, 1000, 2000, 3000)``.
    orig_features : Sequence[str], optional
        Names of the base features that will be passed to the model. Defaults to
        the feature list used in the original notebook workflow.
    categorical_features : Sequence[str], optional
        Subset of ``orig_features`` that should be treated as categorical.
    """

    DEFAULT_FEATURES: Sequence[str] = ORIGINAL_FEATURES

    DEFAULT_CATEGORICAL: Sequence[str] = CATEGORICAL_FEATURES

    DEFAULT_RADII: Sequence[float] = RADIUS_LIST

    def __init__(
        self,
        *,
        model,
        blocks: gpd.GeoDataFrame,
        radius_list: Sequence[float] | None = None,
        orig_features: Sequence[str] | None = None,
        categorical_features: Sequence[str] | None = None,
        use_service_features: bool = False,
        service_features: Sequence[str] | None = None,
    ) -> None:
        """Initialise the estimator with model, data and feature configuration.

        Parameters
        ----------
        model : object
            Trained estimator exposing a ``predict`` method that accepts a
            pandas DataFrame and returns logarithmic prices.
        blocks : geopandas.GeoDataFrame
            Dataset containing geometries and base features required by
            ``orig_features``.
        radius_list : Sequence[float], optional
            Distance thresholds for spatial lag computation.
        orig_features : Sequence[str], optional
            Feature names supplied to the estimator.
        categorical_features : Sequence[str], optional
            Subset of features that should be treated as categorical.
        use_service_features : bool, optional
            When ``True`` дополнительно включает сервисные признаки вроде
            ``count_*`` и ``osr``/``share_*``. Полезно, если модель обучена с
            такими колонками. По умолчанию выключено для обратной совместимости.
        service_features : Sequence[str], optional
            Явный список сервисных признаков, если нужно переопределить
            стандартный набор ``SERVICE_FEATURES``.
        """
        self.model = model
        self._blocks = blocks.copy()
        self._radii = tuple(radius_list) if radius_list is not None else tuple(self.DEFAULT_RADII)
        base_features = tuple(orig_features) if orig_features is not None else tuple(self.DEFAULT_FEATURES)
        self._service_features = tuple(service_features) if service_features is not None else tuple(SERVICE_FEATURES)
        if use_service_features and self._service_features:
            base_features = tuple(dict.fromkeys([*base_features, *self._service_features]))
        self._orig_features = base_features
        self._categorical_features = (
            tuple(categorical_features)
            if categorical_features is not None
            else tuple(self.DEFAULT_CATEGORICAL)
        )
        self._numeric_features = tuple(
            feature for feature in self._orig_features if feature not in self._categorical_features
        )
        self._validate_inputs()
        self._weights = self._build_distance_weights()

    def predict(self) -> gpd.GeoDataFrame:
        """Generate price predictions for each block.

        Returns
        -------
        geopandas.GeoDataFrame
            Copy of the original blocks with one extra column:
            ``land_value``.
        """
        return self.predict_prices(
            include_unit_price=False,
            predictions_in_log_scale=True,
        )

    def predict_prices(
        self,
        *,
        unit_price_column: str = "land_value_per_sqm",
        total_price_column: str = "land_value",
        area_column: str = "site_area",
        predictions_in_log_scale: bool = False,
        include_unit_price: bool = True,
    ) -> gpd.GeoDataFrame:
        """Generate total and unit land value predictions.

        Parameters
        ----------
        unit_price_column : str, optional
            Output column for unit price predictions (rub/sqm), calculated as
            ``total_price_column / area_column``.
        total_price_column : str, optional
            Output column for total block value predicted by the model.
        area_column : str, optional
            Area column used to convert total value to unit price.
        predictions_in_log_scale : bool, optional
            When ``True``, applies ``np.expm1`` to model outputs
            (inverse transform for ``log1p`` targets).
        include_unit_price : bool, optional
            When ``True``, computes ``unit_price_column`` as
            ``total_price_column / area_column``.
        """
        design_matrix = self._design_matrix(self._blocks)
        design_matrix = self._align_features_to_model(design_matrix)
        y_pred = np.asarray(self.model.predict(design_matrix)).reshape(-1)
        if predictions_in_log_scale:
            y_pred = np.expm1(y_pred)

        blocks_pred = self._blocks.copy()
        blocks_pred[total_price_column] = y_pred

        if include_unit_price:
            if area_column not in blocks_pred.columns:
                raise ValueError(
                    f"Cannot compute '{unit_price_column}': area column '{area_column}' is missing."
                )
            area = pd.to_numeric(blocks_pred[area_column], errors="coerce")
            total = pd.to_numeric(blocks_pred[total_price_column], errors="coerce")
            blocks_pred[unit_price_column] = np.where(area > 0, total / area, np.nan)
        return blocks_pred

    def _build_distance_weights(self) -> Mapping[float, DistanceBand]:
        """Construct distance-band spatial weights for each configured radius.

        Returns
        -------
        Mapping[float, libpysal.weights.DistanceBand]
            Dictionary mapping radius values to ``DistanceBand`` instances.
        """
        weights = {}
        for radius in self._radii:
            weight = DistanceBand.from_dataframe(
                self._blocks,
                threshold=radius,
                binary=True,
                silence_warnings=True,
            )
            weight.transform = "r"
            weights[radius] = weight
        return weights

    def _design_matrix(self, blocks: gpd.GeoDataFrame) -> pd.DataFrame:
        """Assemble the model design matrix including spatial lag features.

        Parameters
        ----------
        blocks : geopandas.GeoDataFrame
            Dataset for which predictions will be generated.

        Returns
        -------
        pandas.DataFrame
            Feature matrix aligned with ``blocks.index``.
        """
        base = blocks[list(self._orig_features)].copy()

        for column in self._categorical_features:
            if column in base.columns:
                base[column] = (
                    base[column]
                    .apply(self._categorical_token)
                    .astype("string")
                )

        lag_features = self._compute_lag_features(blocks)
        return pd.concat([base, lag_features], axis=1)

    def _align_features_to_model(self, design_matrix: pd.DataFrame) -> pd.DataFrame:
        """Align feature order with model metadata when available."""
        model_feature_names = getattr(self.model, "feature_names_", None)
        if not model_feature_names:
            return design_matrix

        expected = list(model_feature_names)
        actual = list(design_matrix.columns)

        missing = [name for name in expected if name not in design_matrix.columns]
        extra = [name for name in actual if name not in model_feature_names]
        if missing or extra:
            details = []
            if missing:
                details.append("missing in design matrix: " + ", ".join(missing[:10]))
            if extra:
                details.append("not used by model: " + ", ".join(extra[:10]))
            raise ValueError(
                "Feature mismatch between model and estimator input (" + "; ".join(details) + ")"
            )
        return design_matrix.loc[:, expected]
    
    @staticmethod
    def _categorical_token(value: Any) -> str:
        """Convert categorical values to stable tokens for model input."""
        if value is None:
            return "missing"
        if isinstance(value, float) and np.isnan(value):
            return "missing"
        if isinstance(value, LandUse):
            return value.name

        text = str(value).strip()
        if not text or text.lower() == "nan":
            return "missing"

        try:
            return LandUse(text).name
        except ValueError:
            pass

        upper = text.upper()
        if upper.startswith("LANDUSE."):
            upper = upper.split(".", 1)[1]
        if upper in LandUse.__members__:
            return upper
        return upper

    def _compute_lag_features(self, blocks: gpd.GeoDataFrame) -> pd.DataFrame:
        """Compute spatial lag features for numeric columns and neighbour counts.

        Parameters
        ----------
        blocks : geopandas.GeoDataFrame
            Dataset whose numeric columns are used to compute lags.

        Returns
        -------
        pandas.DataFrame
            Lag feature frame indexed by ``blocks.index``.
        """
        lag_parts: list[pd.Series] = []

        if self._numeric_features:
            numeric = blocks[list(self._numeric_features)]
            global_mean = numeric.mean(numeric_only=True)

            for feature in self._numeric_features:
                filled = numeric[feature].fillna(global_mean.get(feature, 0.0))
                for radius, weight in self._weights.items():
                    series = pd.Series(
                        lag_spatial(weight, filled),
                        index=blocks.index,
                        name=f"lag{radius}_{feature}",
                    )
                    lag_parts.append(series)

        for radius, weight in self._weights.items():
            neighbors = pd.Series(
                {index: len(neigh) for index, neigh in weight.neighbors.items()},
                name=f"n_neighbors_{radius}",
            )
            lag_parts.append(neighbors.reindex(blocks.index).fillna(0))

        if not lag_parts:
            return pd.DataFrame(index=blocks.index)
        return pd.concat(lag_parts, axis=1)

    def _align_features_to_model(self, design_matrix: pd.DataFrame) -> pd.DataFrame:
        """Reorder/validate columns to match the fitted model's feature layout."""
        model_features = getattr(self.model, "feature_names_", None)
        if not model_features:
            return design_matrix

        missing = [name for name in model_features if name not in design_matrix.columns]
        if missing:
            raise ValueError(
                "Design matrix is missing features expected by the model: " + ", ".join(sorted(missing))
            )
        return design_matrix.reindex(columns=model_features)

    def _validate_inputs(self) -> None:
        """Ensure that all required features are present in the blocks dataset.

        Raises
        ------
        ValueError
            If any of ``orig_features`` are missing from ``self._blocks``.
        """
        missing_categorical = [
            feature for feature in self._categorical_features if feature not in self._orig_features
        ]
        if missing_categorical:
            raise ValueError(
                "categorical_features must be a subset of orig_features. "
                "Missing from orig_features: " + ", ".join(sorted(missing_categorical))
            )

        missing_columns = [feature for feature in self._orig_features if feature not in self._blocks.columns]
        if missing_columns:
            raise ValueError(
                "The blocks dataset is missing required features: " + ", ".join(sorted(missing_columns))
            )
