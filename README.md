# SANDAG PopulationSim Repository

## Introduction

This repository is dedicated to running PopulationSim, a powerful demographic simulation tool used by SANDAG to translate marginal control totals produced by the Estimates & Forecast team to micro-simulated households and persons for use by SANDAG's Activity-Based Model team.

PopulationSim is well-suited for generating detailed household and person-level synthetic populations based on sample data and control totals. It is a important component in urban planning and transportation modeling. Learn more about PopulationSim in its [official documentation](https://activitysim.github.io/populationsim/).

## Getting Started

### Running PopulationSim

1. **Clone the Repository** and ensure an installation of [uv](https://docs.astral.sh/uv/) exists. Use the `pyproject.toml` file in the root directory of the project to create the Python virtual environment needed to run the project with `uv sync`.

2. **Configuration of Private Data in secrets.yml**
In order to avoid exposing certain data to the public this repository uses a secrets file to store sensitive configurations in addition to a standard configuration file. This file is stored in the root directory of the repository as `secrets.yml` and is included in the `.gitignore` intentionally to avoid it ever being committed to the repository.

The `secrets.yml` should mirror the following structure. 
```yaml
sql:
  server: "<SQLInstanceName>" # SQL instance containing seed and control data
  schema: "<SQLSchemaName>" # control stored procedure and legacy staging schema
  control_database: "<control database name>" # database containing control procedures
  seed_database: "<seed database name>" # unbracketed SQL identifier
```
3. **Update the `config.yml` configuration file** in the project root directory

```yaml
sql:
  seed_households: "sp_seed_households" # household seed stored procedure
  seed_persons: "sp_seed_persons" # person seed stored procedure
  seed_year: 2024 # ACS seed year passed to both procedures
  mgra_controls: "sp_popsim_hhp_hh_controls" # household MGRA controls procedure
  mgra_gq_controls: "sp_popsim_gq_controls" # MGRA GQ controls procedure
  run_id: 27 # completed control database run passed to the control procedures
  region_controls: "sql/region_controls.sql" # stored procedure call for regional controls
  mgrabase: "sp_mgra_base" # MGRA base procedure used for regional controls and ABM output
  load_to_database: True # Write outputs to the Azure datalake (for ingestion by the Databricks pipeline); set to False to skip the export

datalake:
  env: dev # Required when exporting; use 'dev' or 'prod'

economic_controls: "data/Economic Team Region Controls.csv" # region economic controls provided by SANDAG's Economics Team

years: # years for which to generate controls and run populationsim
  - 2025
```
The seed procedures use `sql.server`, `sql.seed_database`, and `sql.seed_schema`
from `secrets.yml`. Person outputs contain `WKWN` instead of `WKW` and no
longer include `NAICSP`. The 2024 seed procedures use 2020 PUMAs; update
`populationsim/data/geo_cross_walk.csv` to the same PUMA geography before running.
Demographic and labor-force participation controls use the seed procedure's
`ethnicity` categories; records with unclassified ethnicity match none of those
controls. Job controls use `NAICS2` without a labor-force filter.
Person input settings preserve `NAICS2` as text so numeric-only codes still
match those expressions.

Household MGRA controls use `sql.control_database` and `sql.schema` from
`secrets.yml` and the configured `run_id` and year. Regional controls use the
same database, schema, run ID and year with `mgrabase`, summing its MGRA
military GQ values before subtracting them from `job_2`. The SQL call is read
from `sql/region_controls.sql`. The ABM MGRA base output also uses `mgrabase`
with that database, schema, run ID and year, and retains the procedure's columns.
GQ controls use the same database, schema, run ID and year with
`mgra_gq_controls`, called once per GQ population type. Its `mgra` and `pop`
columns provide the MGRA-level targets for the corresponding GQ run.
The household procedure's column names are used directly; the `control_field`
entries in `populationsim/configs/controls.csv` map them to the fitting targets.
The household procedure does not provide the `HHChild_0` and `HHChild_1Plus`
reporting benchmarks; their target values are unavailable in new outputs.

4. **Update PopulationSim configuration files** (if necessary)

   - SANDAG commonly sets the `populationsim/conigs_mp/settings.yaml` file such that `multiprocess: True`, `num_processes: 22`, `multiprocess_steps: num_processes: 22` to enable the maximum level of multiprocessing using the 22 San Diego PUMAS as the `slice_geography: PUMA`. If at least 22 logical processors are not available (not advised due to long run times), it is suggested to set both `num_processes:` configurations to the number of logical processors.
   - See the PopulationSim [official documentation](https://activitysim.github.io/populationsim/)

5. **Run the `main.py` entry point file** from the project root directory:
  **On Windows:**
  ```bash
  uv run main.py
  ```
## Outputs of PopulationSim

Once completed, the output folder will contain subfolders for each year specified in the `config.yml` file. Each subfolder will contain the following files.

| File                            | Description                                                                 |
| ------------------------------- | --------------------------------------------------------------------------- |
| synthetic_persons_gq.csv        | PopulationSim output synthetic group quarters persons                       |
| synthetic_persons.csv           | PopulationSim output synthetic persons (non-group quarters)                 |
| synthetic*persons*`year`.csv    | Combined synthetic persons file for use by the Activity-Based Model team    |
| synthetic_households_gq.csv     | PopulationSim output synthetic group quarters households                    |
| synthetic_households.csv        | PopulationSim output synthetic households (non-group quarters)              |
| synthetic*households*`year`.csv | Combined synthetic households file for use by the Activity-Based Model team |
| mgra15*based_input*`year`.csv   | The mgrabase file for use by the Activity-Based Model team                  |
| timing_log.csv                  | PopulationSim log of process runtimes                                       |


If running PopulationSim as an _official run_ for use by SANDAG's QA and/or Activity-Based Model teams, update the version tracker at: `\\sandag.org\transdata\socioec\Current_Projects\SR15\version_history.xlsx`

*Note: This is temporary until ABM team feels comfortable with use of production SQL database*

### Azure Data Lake Export
This repository contains the option in `config.yml` (`load_to_database: True`) to export PopulationSim outputs to an Azure Data Lake as Parquet via `python/datalake_exporter.py`. Once a run's export is complete, the exporter writes a `_export_status/<year>/_SUCCESS_*.json` completion marker.

The Databricks pipeline that ingests and transforms these exports (bronze/silver/gold layers, file arrival trigger, and bundle configuration) is maintained in the `databricks-projects` repository under `src/python/jobs/transformation/population_sim`.


### Streamlit Report App
This repository contains a Streamlit app that generates validation reports for PopulationSim outputs stored in SANDAG's production database. You can use it to visualize the results of the run interactively using Streamlit's easy-to-use interface. The documentation can be found here https://docs.streamlit.io/.

#### Prerequisites
Before generating the report, ensure that you have the following:
- Set the proper SQL instance and database containing PopulationSim outputs in the `secrets.yml`.
- Are running in a Python virtual environment with all required dependencies listed in the `environment.yml`.

#### Generate validation reports
Run the Streamlit app in the base project directory with the following command.
```bash
uv run -- streamlit run report/report.py
```

#### Reporting-only controls
For the report's **Local Output** source, reporting-only benchmarks are defined
in `populationsim/configs/reporting_controls.csv`. These definitions are
separate from the fitting constraints in `controls.csv` and are not passed to
PopulationSim. The `expression` column uses pandas expressions, following the
same convention as `controls.csv`.

The report uses each run's reporting definitions to compare saved geography
control targets with counts from the final synthetic population, excluding
group quarters (`gq_type != 0`) from both household and person benchmarks.
These rows appear as **Benchmark Only** in the regional table and plots. Saved
PopulationSim summary rows remain **Fitting Control** and are not recomputed.
Missing targets or population data produce unavailable values, not zero counts.
A percentage difference is unavailable when the target is zero, except when
the result is also zero, in which case it is zero.

New runs archive the active fitting and reporting definitions alongside their
outputs, so benchmark definitions may vary between runs. Local reports use the
archived definitions when available; older outputs without snapshots fall back
to the current definitions. The database reporting path is unchanged.

Each run also saves the report's benchmark rows to `output/<year>/benchmark_comparisons.csv`
(one row per benchmark and geography, plus a region total for MGRA benchmarks),
which the data lake export uploads with the other outputs. Databricks loads that
file as-is rather than recalculating the benchmarks, so the Streamlit report and
Power BI show the same numbers for newly generated files.
