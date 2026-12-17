"""Entry point."""

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

import yaml

# User-defined modules
from python.build_controls import get_gq_controls, get_mgra_controls, get_region_controls
from python.build_seed_data import get_seed_households, get_seed_persons
from python.outputs import create_abm_outputs, organize_outputs
from python.datalake_exporter import (
    build_run_metadata,
    connect_to_azure,
    find_controls_paths,
    find_seed_paths,
    new_batch_id,
    write_to_datalake,
)
from python.db import get_engine

# Paths — anchored to this file so the pipeline can be run from any directory
ROOT_DIR    = Path(__file__).parent
POPSIM_DIR  = ROOT_DIR / "populationsim"
DATA_DIR    = POPSIM_DIR / "data"
CONFIGS_DIR = POPSIM_DIR / "configs"
CONFIGS_MP_DIR = POPSIM_DIR / "configs_mp"
CONFIGS_COMMON_DIR = POPSIM_DIR / "configs_common"
OUTPUT_DIR  = POPSIM_DIR / "output"
FINAL_OUTPUT_DIR = ROOT_DIR / "output"   # post-processed, year-stamped output

class GQType(TypedDict):
    seed_type_code: int
    pop_type: str
    control_name: str


# Registry of GQ types — one entry per type, used for both seed and controls.
# Single source of truth so seed and control splits can't drift out of sync
# if a type is ever added, renamed, or a key gets typo'd in only one place.
GQ_TYPES: dict[str, GQType] = {
    "gq_mil": {"seed_type_code": 1, "pop_type": "Group Quarters - Military", "control_name": "GQ_Military"},
    "gq_col": {"seed_type_code": 2, "pop_type": "Group Quarters - College", "control_name": "GQ_College"},
    "gq_oth": {"seed_type_code": 3, "pop_type": "Group Quarters - Other", "control_name": "GQ_Other"},
    "gq_pri": {"seed_type_code": 4, "pop_type": "Group Quarters - Institutional Correctional Facilities", "control_name": "GQ_Prison"},
}

def load_configs() -> tuple[dict, dict]:
    with open("config.yml", "r") as file:
        config = yaml.safe_load(file)
    with open("secrets.yml", "r") as file:
        secrets = yaml.safe_load(file)
    return config, secrets

def write_seed_files(engine, config: dict, secrets: dict) -> None:
    sql_config = config["sql"]
    schema = secrets["sql"]["schema"]
    year = sql_config["seed_year"]
    seed_households = get_seed_households(engine, schema, sql_config["seed_households"], year)
    seed_persons = get_seed_persons(engine, schema, sql_config["seed_persons"], year)

    for group in ("hh", "gq"):
        households = seed_households[group].set_index("SERIALNO", verify_integrity=True)
        persons = seed_persons[group]
        persons["hhid"] = persons["SERIALNO"].map(households["hhid"])
        if persons["hhid"].isna().any():
            raise ValueError(f"{group} seed persons include records without matching seed households")
        if not persons["gq_type"].eq(persons["SERIALNO"].map(households["gq_type"])).all():
            raise ValueError(f"{group} seed household and person GQ classifications differ")
        if not households.index.isin(persons["SERIALNO"]).all():
            raise ValueError(f"{group} seed households include records without matching seed persons")
        persons["hhid"] = persons["hhid"].astype(int)

    # Household seed
    seed_households["hh"].to_csv(DATA_DIR / "seed_households_hh.csv", index=False)
    seed_persons["hh"].to_csv(DATA_DIR / "seed_persons_hh.csv", index=False)

    # GQ seed — split the combined extract into one file per type, so each
    # configs_gq_*/ run only ever sees its own type's records.
    gq_households = seed_households["gq"]
    gq_persons = seed_persons["gq"]

    for name, spec in GQ_TYPES.items():
        hh_subset = gq_households[gq_households["gq_type"] == spec["seed_type_code"]]
        persons_subset = gq_persons[gq_persons["hhid"].isin(hh_subset["hhid"])]

        if hh_subset.empty:
            logging.warning("No seed households found for %s (gq_type=%s)", name, spec["seed_type_code"])

        hh_subset.to_csv(DATA_DIR / f"seed_households_{name}.csv", index=False)
        persons_subset.to_csv(DATA_DIR / f"seed_persons_{name}.csv", index=False)

def write_gq_control_files(control_engine, config: dict, secrets: dict, year: int) -> None:
    for name, spec in GQ_TYPES.items():
        control_name = spec["control_name"]
        controls = get_gq_controls(
            sql_engine=control_engine,
            procedure=config["sql"]["mgra_gq_controls"],
            schema=secrets["sql"]["schema"],
            run_id=config["sql"]["run_id"],
            year=year,
            pop_type=spec["pop_type"],
        )
        missing = {"mgra", "pop"}.difference(controls.columns)
        if missing:
            raise ValueError(
                f"MGRA GQ controls for {name} missing required columns: {', '.join(sorted(missing))}"
            )

        subset = controls[["mgra", "pop"]].copy()
        subset = subset[subset["pop"] > 0].rename(columns={"pop": control_name})

        # Total_GQ is the "total" control PopulationSim's total_hh_control setting
        # expects — structurally required alongside the type-specific target,
        # even though for a single-type run the two are numerically identical
        # (there's only one category of record in this run's seed).
        subset["Total_GQ"] = subset[control_name]

        subset = subset[["mgra", "Total_GQ", control_name]]
        subset.to_csv(DATA_DIR / f"mgra_controls_{name}.csv", index=False)

        if subset.empty:
            logging.warning("No MGRAs with pop > 0 — %s control file is empty", name)

def write_control_files(control_engine, config: dict, secrets: dict, year: int) -> None:
    mgra_controls = get_mgra_controls(
        sql_engine=control_engine,
        procedure=config["sql"]["mgra_controls"],
        schema=secrets["sql"]["schema"],
        run_id=config["sql"]["run_id"],
        year=year,
    )
    mgra_controls.to_csv(DATA_DIR / "mgra_controls.csv", index=False)
    get_region_controls(
        sql_engine=control_engine,
        procedure=config["sql"]["mgrabase"],
        schema=secrets["sql"]["schema"],
        econ_file=config["economic_controls"],
        run_id=config["sql"]["run_id"],
        year=year,
        query_file=ROOT_DIR / config["sql"]["region_controls"],
    ).to_csv(DATA_DIR / "region_controls.csv", index=False)

    write_gq_control_files(control_engine, config, secrets, year)

def run_simulation(configs_dirs: list[Path], data_dir: Path, output_dir: Path, num_processes: int = 1) -> None:
    cmd = [sys.executable, str(POPSIM_DIR / "run_populationsim.py")]
    for c in configs_dirs:
        cmd += ["-c", str(c)]
    cmd += ["-d", str(data_dir), "-o", str(output_dir)]
    if num_processes > 1:
        cmd += ["-m", str(num_processes)]

    logging.info("Running: %s", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=POPSIM_DIR)
    logging.info("Simulation run successful: %s", output_dir.name)

def process_year(year: int, control_engine, config: dict, secrets: dict, batch_id: str) -> None:
    folder = "populationsim/data/"

    print(f"Building controls for {year}")
    write_control_files(control_engine, config, secrets, year)

    for run in config["synthesis_runs"]:
        print(f"Running populationsim: {run['name']} ({year})")
        run_simulation(
            configs_dirs=[POPSIM_DIR / c for c in run["configs"]],
            data_dir=POPSIM_DIR / run["data"],
            output_dir=POPSIM_DIR / run["output"],
            num_processes=run.get("num_processes", 1)
        )

    organize_outputs(
        year=year,
        config=config,
        popsim_dir=POPSIM_DIR,
        data_dir=DATA_DIR,
        final_output_dir=FINAL_OUTPUT_DIR,
    )

    create_abm_outputs(
        year=year,
        sql_engine=control_engine,
        procedure=config["sql"]["mgrabase"],
        schema=secrets["sql"]["schema"],
        run_id=config["sql"]["run_id"],
        final_output_dir=FINAL_OUTPUT_DIR,
    )

    if config["sql"]["load_to_database"]:
        export_succeeded = write_to_datalake(
            output_path=str(FINAL_OUTPUT_DIR / str(year)),
            env=config["datalake"]["env"],
            metadata=build_run_metadata(year=year, config=config, batch_id=batch_id),
            controls_paths=find_controls_paths(config["synthesis_runs"], POPSIM_DIR),
            seed_paths=find_seed_paths(config["synthesis_runs"], POPSIM_DIR),
        )
        if not export_succeeded:
            raise RuntimeError(f"Data lake export failed for {year}")

def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )

    config, secrets = load_configs()

    # Check data lake access up front so a missing SAS token or bad env fails
    # now, not after the first year's simulation has finished
    if config["sql"]["load_to_database"]:
        connected, _ = connect_to_azure(config["datalake"]["env"])
        if not connected:
            raise RuntimeError(
                "Cannot connect to the Azure data lake; check datalake.env in "
                "config.yml and the SAS token environment variable"
            )

    control_engine = get_engine(database=secrets["sql"]["control_database"])

    seed_engine = get_engine(database=secrets["sql"]["seed_database"])
    write_seed_files(seed_engine, config, secrets)

    # One batch_id per execution, shared by every year's exported run_metadata
    batch_id = new_batch_id()
    for year in config["years"]:
        process_year(year, control_engine, config, secrets, batch_id)

    logging.info("All years processed successfully.")


if __name__ == "__main__":
    sys.exit(main())
