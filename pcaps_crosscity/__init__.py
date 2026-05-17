"""P-CAPS cross-city replication module.

Provides a minimum-schema interface for re-applying the P-CAPS
infrastructure-crime methodology to any second jurisdiction.
"""

from .crosscity import (
    SchemaSpec,
    REQUIRED_SCHEMA,
    validate_schema,
    build_panel,
    add_lag_and_temporal,
    run_c3_analysis,
    compare_to_pe,
    permutation_test_c3,
    generate_synthetic_data,
    replicate_pipeline,
    CHICAGO_CATEGORY_MAP,
)

__version__ = "1.0.0"
__author__ = "Ana Paula de Barros Araujo, Ana Paula Cabral Seixas Costa"
__license__ = "MIT"

__all__ = [
    "SchemaSpec",
    "REQUIRED_SCHEMA",
    "validate_schema",
    "build_panel",
    "add_lag_and_temporal",
    "run_c3_analysis",
    "compare_to_pe",
    "permutation_test_c3",
    "generate_synthetic_data",
    "replicate_pipeline",
    "CHICAGO_CATEGORY_MAP",
]
