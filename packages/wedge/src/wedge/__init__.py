"""wedge: package a fromargs CLI into a content-addressed .pyz.

``wedge bundle`` writes one executable archive per CLI under the skill's ``scripts`` directory.
``wedge build`` writes the same archives to another directory.
"""

from typing import TYPE_CHECKING

from wedge._cli import main, public_export as __getattr__
from wedge._config import TARGET_KEYS, ConfigError, WedgeConfig, defaults_path, load_targets, parse_targets
from wedge._key import BuildPaths, first_party_files

if TYPE_CHECKING:
    from wedge._build import (
        SiteLayer,
        build_from_layer,
        layer_import_names,
        open_site_layer,
        populate_site_layer,
        resolve_target,
        stage_sources,
    )
    from wedge._bundle import bundle_path

__all__ = [
    "TARGET_KEYS",
    "BuildPaths",
    "ConfigError",
    "SiteLayer",
    "WedgeConfig",
    "build_from_layer",
    "bundle_path",
    "defaults_path",
    "first_party_files",
    "layer_import_names",
    "load_targets",
    "main",
    "open_site_layer",
    "parse_targets",
    "populate_site_layer",
    "resolve_target",
    "stage_sources",
]
