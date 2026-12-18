""" This module creates control files for use in populationsim."""

from pathlib import Path

import pandas as pd
import sqlalchemy as sql

from python.db import read_control_procedure


def get_mgra_controls(
    sql_engine: sql.engine, procedure: str, schema: str, run_id: int, year: int
) -> pd.DataFrame:
    """Get household MGRA controls from the configured stored procedure."""
    return read_control_procedure(sql_engine, procedure, schema, run_id, year)


def get_gq_controls(
    sql_engine: sql.engine, procedure: str, schema: str, run_id: int, year: int,
    pop_type: str,
) -> pd.DataFrame:
    """Get MGRA controls for one group quarters population."""
    return read_control_procedure(
        sql_engine, procedure, schema, run_id, year, pop_type=pop_type
    )


def get_region_controls(
    sql_engine: sql.engine, procedure: str, schema: str, econ_file: str,
    run_id: int, year: int, query_file: Path,
) -> pd.DataFrame:
    """Get region-level controls.

    Args:
        sql_engine (sql.engine): SQL Database connection
        procedure (str): MGRA base stored procedure name
        schema (str): Stored procedure schema
        econ_file (str): File path to economic control totals
        run_id (int): Control database run identifier
        year (int): Increment year of mgra controls
        query_file (Path): SQL template used to call the MGRA base procedure

    Returns:
        pd.DataFrame: region-level controls
    """
    mgra_base = read_control_procedure(
        sql_engine, procedure, schema, run_id, year, query_file.read_text(encoding="utf-8")
    )
    military_gq = mgra_base["gq_mil"].sum(min_count=1)
    if pd.isna(military_gq):
        raise ValueError("MGRA base procedure returned no military GQ population")

    # Get Economic control data
    # Remove Military Group Quarters Region total from Job Type 2
    economic_controls = pd.read_csv(econ_file)
    controls = (
        economic_controls
        .pivot_table(
            index="region", columns="Label", values=str(year), aggfunc="sum", dropna=True
        )
        .reset_index()
        .assign(job_2=lambda x: x["job_2"] - military_gq)
    )

    job_columns = [f"job_{i}" for i in range(1, 15)]
    missing = [column for column in job_columns if column not in controls]
    if missing:
        raise ValueError(
            f"Economic controls missing required job labels: {', '.join(missing)}"
        )

    return controls[["region", *job_columns]]
