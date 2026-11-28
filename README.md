# What will heating and electricity cost this winter?

A data pipeline on the [EIA Open Data API](https://www.eia.gov/opendata/) for analyzing electricity and natural gas prices by state.

## Database schema

All data goes into one SQLite file, `data/eia.db`. The file isn't committed. Each person builds their own copy by running the fetch scripts:

```bash
python src/fetch_retail_sales.py   # electricity_retail_sales
python src/fetch_natural_gas.py    # natural_gas_prices, natural_gas_futures_weekly
```

Each script upserts on the table's primary key, so you can rerun it to pick up new months without creating duplicates. `loaded_at` records when each row was last written.

| Table | EIA route | Frequency | Grain (primary key) | Starts |
|---|---|---|---|---|
| `electricity_retail_sales` | `electricity/retail-sales` | monthly | `(period, stateid, sectorid)` | 2006-01 |
| `natural_gas_prices` | `natural-gas/pri/sum` | monthly | `(period, series)` | 2006-01 |
| `natural_gas_futures_weekly` | `natural-gas/pri/fut` | weekly | `(period, series)` | 2006-01-06 |

### `electricity_retail_sales`

One row per state, sector and month.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Month, `YYYY-MM` |
| `stateid` | TEXT | Two-letter state code, `DC`, a census division code, or `US` |
| `state_description` | TEXT | Name, e.g. `Illinois`, `New England`, `U.S. Total` |
| `sectorid` | TEXT | `RES` residential, `COM` commercial, `IND` industrial, `TRA` transportation, `OTH` other, `ALL` all sectors |
| `sector_name` | TEXT | Sector name |
| `customers` | INTEGER | Number of customers |
| `price` | REAL | Average price, cents per kWh |
| `revenue` | REAL | Revenue, million dollars |
| `sales` | REAL | Electricity sold, million kWh |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Notes:
- `stateid` includes 10 census-division codes (`NEW`, `MAT`, `ENC`, `WNC`, `SAT`, `ESC`, `WSC`, `MTN`, `PACC`, `PACN`; Pacific is split in two) and `US`. Exclude them when comparing states.
- `customers` is `0` for every row before 2008-01. EIA didn't report it then, so treat those zeros as missing.
- `OTH` is all zeros from 2006 on.

### `natural_gas_prices`

One row per EIA series and month. Each series is one price, or one percentage, for one area.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Month, `YYYY-MM` |
| `series` | TEXT | EIA series ID, e.g. `N3010IL3` (Illinois residential price) |
| `duoarea` | TEXT | `S` plus a state code (e.g. `SIL`), or `NUS` / `NUS-Z00` for the U.S. |
| `area_name` | TEXT | Area name, e.g. `USA-IL` |
| `process` | TEXT | What is measured (see below) |
| `process_name` | TEXT | Name of the process |
| `series_description` | TEXT | Full series name from EIA |
| `value` | REAL | The number itself, in `units` |
| `units` | TEXT | `$/MCF` (dollars per thousand cubic feet) or `%` |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Values of `process`:
- **By state, in $/MCF:**
  - `PRS` residential
  - `PCS` commercial
  - `PIN` industrial
  - `PEU` electric power. It's often null.
  - `PG1` citygate
- **U.S. only, in $/MCF:**
  - `FWA` wellhead
  - `PM0`, `PML`, `PRP` imports
  - `PEX`, `PNG`, `PNP` exports
- **By state, in %, not prices:** `VFA`, `VFC` and `VRX` give the share of deliveries the price covers. Filter these out when looking at prices.

Notes:
- Monthly gas data runs about a month behind electricity.
- The residential price per MCF is highest in summer, because fixed charges are spread over very little use. A low winter price doesn't mean a low winter bill.

### `natural_gas_futures_weekly`

Same columns as `natural_gas_prices`. One row per series and week.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Week-ending Friday, `YYYY-MM-DD` |
| `series` | TEXT | `RNGWHHD` Henry Hub spot price, or `RNGC1`–`RNGC4` NYMEX futures contracts 1–4 |
| `duoarea` | TEXT | `RGC` for Henry Hub, `Y35NY` for NYMEX |
| `area_name` | TEXT | Area name |
| `process` | TEXT | `PS0` spot price, `PE1`–`PE4` futures contract 1–4 |
| `process_name` | TEXT | Name of the process |
| `series_description` | TEXT | Full series name from EIA |
| `value` | REAL | Price in `units` |
| `units` | TEXT | `$/MMBTU` (dollars per million British thermal units) |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Note: EIA stopped publishing the futures contracts (`RNGC1`–`RNGC4`) after 2024-04-05. Only the Henry Hub spot price (`RNGWHHD`) is still current.
