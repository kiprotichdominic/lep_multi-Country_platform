/* Dashboard charts (ApexCharts). Data comes from the page via json_script:
 * no extra requests, and the same numbers as the API (dashboards.services). */
(function () {
  "use strict";

  var source = document.getElementById("dashboard-data");
  if (!source || typeof ApexCharts === "undefined") return;
  var data = JSON.parse(source.textContent);

  var ACCENT = "#0b7a6b";   // teal (brand primary)
  // teal, lime, orange, forest, earth, light teal: one colour per country
  var PALETTE = ["#0b7a6b", "#8cc63f", "#f0932b", "#123d2f", "#8a6a4a", "#2bb3a3"];
  var FONT = "inherit";
  var GRID = "#eef0f4";
  var MUTED = "#6b7280";

  function render(id, options) {
    var el = document.getElementById(id);
    if (!el) return null;
    var chart = new ApexCharts(el, options);
    chart.render();
    return chart;
  }

  /* KPI sparklines */
  document.querySelectorAll("[data-spark]").forEach(function (el) {
    var values = data.sparks[el.dataset.spark] || [];
    var bar = el.dataset.sparkType === "bar";
    new ApexCharts(el, {
      chart: { type: bar ? "bar" : "area", height: 60, width: "100%", sparkline: { enabled: true }, fontFamily: FONT },
      series: [{ name: el.dataset.sparkName || "", data: values }],
      colors: [ACCENT],
      stroke: { width: bar ? 0 : 2, curve: "smooth" },
      fill: bar ? { opacity: 0.85 } : { type: "gradient", gradient: { opacityFrom: 0.35, opacityTo: 0 } },
      plotOptions: { bar: { columnWidth: "55%", borderRadius: 2 } },
      tooltip: { x: { show: false }, y: { title: { formatter: function () { return ""; } } } },
      labels: data.months
    }).render();
  });

  /* Registrations over time, with 3 / 6 / 12 month range buttons */
  var trend = render("trendChart", {
    chart: { type: "area", height: 300, toolbar: { show: false }, fontFamily: FONT, zoom: { enabled: false } },
    series: data.trend,
    colors: PALETTE,
    stroke: { width: 2, curve: "monotoneCubic" }, // smooth without overshooting the data
    fill: { type: "gradient", gradient: { opacityFrom: 0.25, opacityTo: 0 } },
    dataLabels: { enabled: false },
    xaxis: { categories: data.months, labels: { style: { colors: MUTED } }, axisBorder: { show: false } },
    yaxis: { min: 0, forceNiceScale: true, labels: { style: { colors: MUTED }, formatter: function (v) { return Math.round(v); } },
             title: { text: "Registrations", style: { color: MUTED, fontWeight: 500 } } },
    grid: { borderColor: GRID, strokeDashArray: 4 },
    legend: { position: "top", horizontalAlign: "left" }
  });

  document.querySelectorAll("[data-range]").forEach(function (button) {
    button.addEventListener("click", function () {
      var months = parseInt(button.dataset.range, 10);
      document.querySelectorAll("[data-range]").forEach(function (b) {
        b.classList.toggle("active", b === button);
        b.setAttribute("aria-pressed", b === button ? "true" : "false");
      });
      if (!trend) return;
      trend.updateOptions({
        xaxis: { categories: data.months.slice(-months) },
        series: data.trend.map(function (s) { return { name: s.name, data: s.data.slice(-months) }; })
      });
    });
  });

  /* Beneficiaries by status */
  render("statusChart", {
    chart: { type: "bar", height: 300, toolbar: { show: false }, fontFamily: FONT },
    series: [{ name: "Beneficiaries", data: data.status.values }],
    colors: [ACCENT],
    plotOptions: { bar: { borderRadius: 4, columnWidth: "50%", dataLabels: { position: "top" } } },
    dataLabels: { enabled: true, offsetY: -18, style: { colors: [MUTED], fontWeight: 500 } },
    xaxis: { categories: data.status.labels, labels: { style: { colors: MUTED } }, axisBorder: { show: false } },
    yaxis: { labels: { style: { colors: MUTED }, formatter: function (v) { return Math.round(v); } } },
    grid: { borderColor: GRID, strokeDashArray: 4 }
  });

  /* Active share ring */
  var share = data.active.total ? Math.round((data.active.active / data.active.total) * 100) : 0;
  render("activeChart", {
    chart: { type: "radialBar", height: 280, fontFamily: FONT },
    series: [share],
    colors: [ACCENT],
    plotOptions: {
      radialBar: {
        hollow: { size: "68%" },
        track: { background: "#eef6ec" },  // mint
        dataLabels: {
          name: { offsetY: -8, color: MUTED, fontSize: "13px" },
          value: { offsetY: 8, color: "#123d2f", fontSize: "28px", fontWeight: 600, formatter: function (v) { return v + "%"; } }
        }
      }
    },
    labels: ["Active"],
    stroke: { lineCap: "round" }
  });
})();
