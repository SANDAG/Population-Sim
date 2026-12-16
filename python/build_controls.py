""" This module creates control files for use in populationsim."""

from pathlib import Path

import pandas as pd
import sqlalchemy as sql


def _read_control_procedure(
    sql_engine: sql.engine, procedure: str, schema: str, run_id: int, year: int,
    query: str = "EXEC {procedure} @run_id = :run_id, @year = :year",
) -> pd.DataFrame:
    preparer = sql_engine.dialect.identifier_preparer
    if schema.startswith("[") and schema.endswith("]"):
        schema = schema[1:-1].replace("]]", "]")
    procedure_name = f"{preparer.quote_identifier(schema)}.{preparer.quote_identifier(procedure)}"
    with sql_engine.connect() as connection:
        return pd.read_sql_query(
            sql.text(query.format(procedure=procedure_name)),
            connection,
            params={"run_id": run_id, "year": year},
        )


def get_mgra_controls(
    sql_engine: sql.engine, procedure: str, schema: str, run_id: int, year: int
) -> pd.DataFrame:
    """Get household MGRA controls from the configured stored procedure."""
    return _read_control_procedure(sql_engine, procedure, schema, run_id, year)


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
    mgra_base = _read_control_procedure(
        sql_engine, procedure, schema, run_id, year, query_file.read_text(encoding="utf-8")
    )
    military_gq = mgra_base["gq_mil"].sum(min_count=1)
    if pd.isna(military_gq):
        raise ValueError("MGRA base procedure returned no military GQ population")

    # Get Economic control data
    # Remove Military Group Quarters Region total from Job Type 2
    controls = (
        pd.read_csv(econ_file)
        .pivot_table(
            index="region", columns="Label", values=str(year), aggfunc="sum", dropna=True
        )
        .reset_index()
        .assign(job_2=lambda x: x["job_2"] - military_gq)[
            [
                "region",
                "job_1",
                "job_2",
                "job_3",
                "job_4",
                "job_5",
                "job_6",
                "job_7",
                "job_8",
                "job_9",
                "job_10",
                "job_11",
                "job_12",
                "job_13",
                "job_14",
                "lfp_black",
                "lfp_hispanic",
                "lfp_other",
                "lfp_white",
            ]
        ]
    )

    return controls
