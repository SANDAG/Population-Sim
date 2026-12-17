from pathlib import Path
from typing import Optional, Union

import pandas as pd
import yaml
import sqlalchemy as sql


def read_control_procedure(
    sql_engine: sql.engine, procedure: str, schema: str, run_id: int, year: int,
    query: str = "EXEC {procedure} @run_id = :run_id, @year = :year",
    *, pop_type: Optional[str] = None,
) -> pd.DataFrame:
    preparer = sql_engine.dialect.identifier_preparer
    if schema.startswith("[") and schema.endswith("]"):
        schema = schema[1:-1].replace("]]", "]")
    procedure_name = f"{preparer.quote_identifier(schema)}.{preparer.quote_identifier(procedure)}"
    params: dict[str, Union[int, str]] = {"run_id": run_id, "year": year}
    if pop_type is not None:
        query += ", @pop_type = :pop_type"
        params["pop_type"] = pop_type
    with sql_engine.connect() as connection:
        return pd.read_sql_query(
            sql.text(query.format(procedure=procedure_name)),
            connection,
            params=params,
        )


def get_engine(database=None):
    secrets_path = Path(__file__).parent.parent / "secrets.yml"
    with open(secrets_path, "r") as file:
        secrets = yaml.safe_load(file)

    dbname = database or secrets["sql"]["output_database"]

    return sql.create_engine(
        "mssql+pyodbc://@"
        + secrets["sql"]["server"]
        + "/"
        + dbname
        + "?trusted_connection=yes"
        + "&driver=ODBC Driver 18 for SQL Server"
        + "&TrustServerCertificate=yes",
        fast_executemany=True,
    )