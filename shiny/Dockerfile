# Shiny app image. Built automatically by `docker compose up -d`.
#
# rocker/r-ver images for a released R version point CRAN at a dated Posit Package
# Manager snapshot, so install2.r gets the same package versions on every build.
FROM rocker/r-ver:4.5.1

# libpq is the PostgreSQL client library that RPostgres needs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq-dev \
 && rm -rf /var/lib/apt/lists/*

RUN install2.r --error --skipinstalled shiny DBI RPostgres ggplot2

# The app code (shiny/*.R) is mounted at /app by docker-compose.yml, so after editing
# it you only need `docker compose restart shiny`, not a rebuild.
WORKDIR /app
EXPOSE 3838
CMD ["R", "-e", "shiny::runApp('/app', host = '0.0.0.0', port = 3838, launch.browser = FALSE)"]
