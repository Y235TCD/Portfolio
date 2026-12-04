"""Données de marché : PMMS, Trésor, chômage, prix immobiliers, spread à l'octroi."""
from .series import (  # noqa: F401
    FRED_DIR,
    SERIES,
    download_fred,
    load_market,
    market_rate_series,
    yyyymm_to_period,
)
from .spread import (  # noqa: F401
    ORIGINATION_LAG,
    add_origination_spread,
)
from .immo import (  # noqa: F401
    load_hpi_etats,
)
from .macro import (  # noqa: F401
    SERIES_MACRO,
    load_macro,
)
