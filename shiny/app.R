# Residential electricity prices by state, 2015-2025.
# Reads clean_retail_sales from the pipeline's Postgres database.
# Started by docker compose (service `shiny`), open http://localhost:3838

library(shiny)
library(ggplot2)

source("db.R", local = TRUE)

# 50 states + DC, listed by name. Built in to R, so the UI doesn't need the database.
STATE_CHOICES <- setNames(c(state.abb, "DC"), c(state.name, "District of Columbia"))
STATE_CHOICES <- STATE_CHOICES[order(names(STATE_CHOICES))]
DEFAULT_STATES <- c("IL", "CA", "TX", "NY", "FL")
MAX_STATES <- 8

ui <- fluidPage(
  titlePanel("Residential electricity prices by state"),
  sidebarLayout(
    sidebarPanel(
      selectizeInput(
        "states", "States",
        choices = STATE_CHOICES, selected = DEFAULT_STATES, multiple = TRUE,
        options = list(maxItems = MAX_STATES, placeholder = "Pick up to 8 states")
      ),
      sliderInput("years", "Years", min = 2015, max = 2025, value = c(2015, 2025),
                  step = 1, sep = ""),
      radioButtons(
        "view", "Show",
        choices = c("Monthly price" = "monthly", "Annual average price" = "annual"),
        selected = "monthly"
      ),
      helpText(
        "Annual average = total revenue / total sales for the year (EIA's method),",
        "not the mean of the 12 monthly prices."
      ),
      width = 3
    ),
    mainPanel(
      plotOutput("trend", height = "460px"),
      h4(textOutput("change_title")),
      tableOutput("change"),
      tags$small(textOutput("source")),
      width = 9
    )
  )
)

server <- function(input, output, session) {
  # Read the data once when someone opens the page.
  prices <- tryCatch(fetch_prices(), error = function(e) {
    message("Database error: ", conditionMessage(e))
    data.frame()
  })
  annual <- annual_prices(prices)

  # If the pipeline has loaded months beyond 2025, let the slider reach them.
  if (nrow(prices) > 0) {
    yrs <- range(prices$year)
    updateSliderInput(session, "years", min = yrs[1], max = yrs[2], value = yrs)
  }

  no_data_msg <- paste(
    "No data yet. Run the pipeline first (README, Quick start step 4),",
    "then reload this page."
  )

  selected <- reactive({
    validate(need(nrow(prices) > 0, no_data_msg))
    validate(need(length(input$states) > 0, "Pick at least one state."))
    input$states
  })

  output$trend <- renderPlot({
    states <- selected()
    yr <- input$years
    if (input$view == "monthly") {
      d <- prices[prices$state_id %in% states & prices$year >= yr[1] & prices$year <= yr[2], ]
      d$price <- d$price_cents_per_kwh
      title <- "Average residential price, monthly"
    } else {
      d <- annual[annual$state_id %in% states & annual$year >= yr[1] & annual$year <= yr[2], ]
      title <- "Average residential price, annual (revenue / sales)"
    }
    if (input$view == "monthly") {
      p <- ggplot(d, aes(date, price, colour = state_name)) +
        geom_line(linewidth = 0.8, na.rm = TRUE) +
        scale_x_date(date_breaks = "1 year", date_labels = "%Y")
    } else {
      p <- ggplot(d, aes(year, price, colour = state_name)) +
        geom_line(linewidth = 0.8, na.rm = TRUE) +
        geom_point(size = 2, na.rm = TRUE) +
        scale_x_continuous(breaks = seq(yr[1], yr[2]))
    }
    p +
      labs(title = title, x = NULL, y = "cents per kWh", colour = NULL) +
      theme_minimal(base_size = 14) +
      theme(legend.position = "bottom", panel.grid.minor = element_blank())
  })

  output$change_title <- renderText({
    selected()
    sprintf("Change in annual average price, %d to %d", input$years[1], input$years[2])
  })

  output$change <- renderTable({
    states <- selected()
    yr <- input$years
    rows <- lapply(states, function(s) {
      a <- annual[annual$state_id == s, ]
      first <- a$price[a$year == yr[1]]
      last <- a$price[a$year == yr[2]]
      first <- if (length(first)) first else NA_real_
      last <- if (length(last)) last else NA_real_
      data.frame(
        State = names(STATE_CHOICES)[STATE_CHOICES == s],
        start = first,
        end = last,
        change = 100 * (last - first) / first
      )
    })
    out <- do.call(rbind, rows)
    out <- out[order(-out$change, na.last = TRUE), ]
    names(out) <- c("State",
                    sprintf("%d (cents/kWh)", yr[1]),
                    sprintf("%d (cents/kWh)", yr[2]),
                    "Change (%)")
    out
  }, digits = 2, na = "n/a")

  output$source <- renderText({
    if (nrow(prices) == 0) return("")
    sprintf(
      "Source: U.S. EIA, electricity/retail-sales, residential sector. Data loaded %s UTC. Missing values (e.g. Alaska 2016) show as gaps or n/a.",
      format(max(as.POSIXct(prices$retrieved_at, tz = "UTC")), "%Y-%m-%d %H:%M")
    )
  })
}

shinyApp(ui, server)
