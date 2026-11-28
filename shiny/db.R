# Database access for the Shiny app.
# Connection settings come from the standard PG* environment variables, which
# docker-compose.yml sets for the `shiny` service.

db_connect <- function(drv = RPostgres::Postgres()) {
  DBI::dbConnect(
    drv,
    host     = Sys.getenv("PGHOST", "localhost"),
    port     = as.integer(Sys.getenv("PGPORT", "5432")),
    dbname   = Sys.getenv("PGDATABASE", "eia"),
    user     = Sys.getenv("PGUSER", "eia"),
    password = Sys.getenv("PGPASSWORD", "eia")
  )
}

# One row per state x month (residential), straight from the pipeline's clean table.
# Returns a data frame with 0 rows if the pipeline hasn't created the table yet.
load_prices <- function(con) {
  if (!DBI::dbExistsTable(con, "clean_retail_sales")) {
    return(data.frame())
  }
  df <- DBI::dbGetQuery(con, "
    SELECT period, state_id, state_name,
           price_cents_per_kwh, revenue_usd, sales_kwh, retrieved_at
    FROM clean_retail_sales
    WHERE sector_id = 'RES'
    ORDER BY state_id, period
  ")
  # NUMERIC columns can arrive as text or integer64 depending on the driver.
  for (col in c("price_cents_per_kwh", "revenue_usd", "sales_kwh")) {
    df[[col]] <- as.numeric(as.character(df[[col]]))
  }
  df$date <- as.Date(paste0(df$period, "-01"))
  df$year <- as.integer(substr(df$period, 1, 4))
  df
}

# Connect, read, disconnect. Used once per browser session.
fetch_prices <- function(drv = RPostgres::Postgres()) {
  con <- db_connect(drv)
  on.exit(DBI::dbDisconnect(con))
  load_prices(con)
}

# Annual average price per state, weighted the way EIA does it:
# total revenue / total sales for the year, not the mean of 12 monthly prices.
# A year with any month missing revenue or sales (e.g. Alaska 2016) is left NA.
annual_prices <- function(df) {
  if (nrow(df) == 0) return(data.frame())
  keys <- unique(df[, c("state_id", "state_name", "year")])
  out <- lapply(seq_len(nrow(keys)), function(i) {
    rows <- df[df$state_id == keys$state_id[i] & df$year == keys$year[i], ]
    complete <- nrow(rows) == 12 && !anyNA(rows$revenue_usd) && !anyNA(rows$sales_kwh)
    price <- if (complete) sum(rows$revenue_usd) / sum(rows$sales_kwh) * 100 else NA_real_
    data.frame(keys[i, ], price = price)
  })
  out <- do.call(rbind, out)
  rownames(out) <- NULL
  out
}
