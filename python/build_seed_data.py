""" This module creates seed files for use in populationsim."""

import pandas as pd
import sqlalchemy as sql

def _read_seed(sql_engine: sql.engine, schema: str, procedure: str, year: int) -> pd.DataFrame:
    preparer = sql_engine.dialect.identifier_preparer
    procedure_name = f"{preparer.quote_identifier(schema)}.{preparer.quote_identifier(procedure)}"
    with sql_engine.connect() as connection:
        return pd.read_sql_query(
            sql.text(f"EXEC {procedure_name} @year = :year"),
            connection,
            params={"year": year},
        )


def _split_seed(seed: pd.DataFrame, sort_columns: list[str]) -> dict:
    gq_type = pd.to_numeric(seed["gq_type"], errors="raise")
    if gq_type.isna().any() or not gq_type.isin([0, 1, 2, 3, 4]).all():
        raise ValueError("Seed data contains missing or unsupported gq_type values")

    seed = seed.assign(gq_type=gq_type)
    result = {}
    for name, mask in (("hh", seed["gq_type"].eq(0)), ("gq", seed["gq_type"].ne(0))):
        subset = seed.loc[mask].sort_values(by=sort_columns).copy()
        subset["hhid"] = pd.factorize(subset["SERIALNO"])[0] + 1
        result[name] = subset
    return result


def get_seed_households(sql_engine: sql.engine, schema: str, procedure: str, year: int) -> dict:
    """Get households seed files.

    Get the ACS PUMS households seed data, splitting by Group Quarters versus
    Households.

    Args:
        sql_engine (sql.engine): SQL Database connection
        schema (str): Stored procedure schema.
        procedure (str): Household seed stored procedure name.
        year (int): ACS seed data year.

    Returns:
        dict[pd.DataFrame, pd.DataFrame]: A two-element dictionary. The first
            element, "gq", containing the Group Quarters houesholds seed data
            and the second element, "hh", containing the Households households
            seed data.
    """
    households = _read_seed(sql_engine, schema, procedure, year)
    return _split_seed(households, ["SERIALNO"])


def get_seed_persons(sql_engine: sql.engine, schema: str, procedure: str, year: int) -> dict:
    """Get persons seed files.

    Get the ACS PUMS persons seed data, splitting by Group Quarters versus
    Households.

    Args:
        sql_engine (sql.engine): SQL Database connection
        schema (str): Stored procedure schema.
        procedure (str): Person seed stored procedure name.
        year (int): ACS seed data year.

    Returns:
        dict[pd.DataFrame, pd.DataFrame]: A two-element dictionary. The first
            element, "gq", containing the Group Quarters persons seed data and
            the second element, "hh", containing the Households persons seed
            data.
    """
    persons = _read_seed(sql_engine, schema, procedure, year)
    return _split_seed(persons, ["SERIALNO", "SPORDER"])
