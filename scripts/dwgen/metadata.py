#!/usr/bin/env python3
"""
DWGen - YAML Metadata Loader
==============================
Load/save project config from YAML files.
"""

from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from dwgen.models import (
    Additivity, DimConfig, FactConfig, FactType, MeasureConfig,
    ProjectConfig, Relationship, RelationshipType, SCDType,
)


def load_metadata(path: Path) -> ProjectConfig:
    """Load project config from YAML file."""
    with open(path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}

    config = ProjectConfig(
        source_name=data.get('source_name', 'giaviet'),
        schema=data.get('schema', 'public'),
    )

    # Parse relationships
    for r in data.get('relationships', []):
        config.relationships.append(Relationship(
            from_table=r['from_table'],
            from_column=r['from_column'],
            to_table=r['to_table'],
            to_column=r['to_column'],
            type=RelationshipType(r.get('type', 'many_to_one')),
            is_polymorphic=r.get('is_polymorphic', False),
            type_column=r.get('type_column', ''),
            type_value=r.get('type_value', ''),
        ))

    # Parse dimensions
    for d in data.get('dimensions', []):
        config.dimensions.append(DimConfig(
            name=d['name'],
            business_key=d['business_key'],
            source_tables=d.get('source_tables', [d.get('source_table', '')]),
            attributes=d.get('attributes', []),
            scd_type=SCDType(d.get('scd_type', 1)),
            source_name=data.get('source_name', 'giaviet'),
            schema=data.get('schema', 'public'),
            description=d.get('description', ''),
        ))

    # Parse facts
    for f_data in data.get('facts', []):
        measures = []
        for m in f_data.get('measures', []):
            if isinstance(m, str):
                measures.append(MeasureConfig(column=m))
            else:
                measures.append(MeasureConfig(
                    column=m['column'],
                    additivity=Additivity(m.get('additivity', 'additive')),
                    description=m.get('description', ''),
                ))

        config.facts.append(FactConfig(
            name=f_data['name'],
            grain_columns=f_data.get('grain_columns', []),
            grain_description=f_data.get('grain_description', ''),
            source_tables=f_data.get('source_tables', []),
            fact_type=FactType(f_data.get('fact_type', 'transaction')),
            measures=measures,
            degenerate_dims=f_data.get('degenerate_dims', []),
            dimension_lookups=f_data.get('dimension_lookups', []),
            source_name=data.get('source_name', 'giaviet'),
            schema=data.get('schema', 'public'),
            incremental=f_data.get('incremental', False),
            incremental_column=f_data.get('incremental_column', ''),
            incremental_strategy=f_data.get('incremental_strategy', 'append'),
            exclude_is_deleted=f_data.get('exclude_is_deleted', True),
            description=f_data.get('description', ''),
        ))

    return config


def save_metadata(config: ProjectConfig, path: Path) -> None:
    """Save project config to YAML file."""
    data: Dict[str, Any] = {
        'source_name': config.source_name,
        'schema': config.schema,
    }

    # Relationships
    if config.relationships:
        data['relationships'] = []
        for r in config.relationships:
            entry = {
                'from_table': r.from_table,
                'from_column': r.from_column,
                'to_table': r.to_table,
                'to_column': r.to_column,
                'type': r.type.value,
            }
            if r.is_polymorphic:
                entry['is_polymorphic'] = True
                entry['type_column'] = r.type_column
                entry['type_value'] = r.type_value
            data['relationships'].append(entry)

    # Dimensions
    if config.dimensions:
        data['dimensions'] = []
        for d in config.dimensions:
            data['dimensions'].append({
                'name': d.name,
                'business_key': d.business_key,
                'source_tables': d.source_tables,
                'attributes': d.attributes,
                'scd_type': d.scd_type.value,
                'description': d.description,
            })

    # Facts
    if config.facts:
        data['facts'] = []
        for f in config.facts:
            entry = {
                'name': f.name,
                'grain_columns': f.grain_columns,
                'grain_description': f.grain_description,
                'source_tables': f.source_tables,
                'fact_type': f.fact_type.value,
                'measures': [
                    {'column': m.column, 'additivity': m.additivity.value}
                    for m in f.measures
                ],
                'degenerate_dims': f.degenerate_dims,
                'dimension_lookups': f.dimension_lookups,
            }
            if f.incremental:
                entry['incremental'] = True
                entry['incremental_column'] = f.incremental_column
                if getattr(f, 'incremental_strategy', None) and f.incremental_strategy != 'append':
                    entry['incremental_strategy'] = f.incremental_strategy
            if not getattr(f, 'exclude_is_deleted', True):
                entry['exclude_is_deleted'] = False
            data['facts'].append(entry)

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as out:
        yaml.dump(data, out, default_flow_style=False, allow_unicode=True, sort_keys=False)
