// "Rynek" charts (Chart.js). Colours: reference palette slot 1 (blue) for the quartile bars
// and the weekly series, slot 2 (orange) for the moving average; text inks for labels.
(() => {
  const data = JSON.parse(document.getElementById("market-data").textContent);
  const SERIES_1 = "#257de0";
  const SERIES_2 = "#f47230";
  const TEXT = "#191919";
  const MUTED = "#666666";
  const GRID = "#e5e7eb";
  const pln = new Intl.NumberFormat("pl-PL", { maximumFractionDigits: 0 });
  const money = (v) => `${pln.format(v)} PLN`;

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = MUTED;

  const axis = (extra = {}) => ({
    grid: { color: GRID }, border: { display: false }, ticks: { color: MUTED }, ...extra,
  });

  // Quartile chart: horizontal floating bar Q1..Q3 plus a median tick, one measure (PLN).
  document.querySelectorAll("canvas[data-quartiles]").forEach((canvas) => {
    const chart = data.charts[canvas.dataset.quartiles];
    new Chart(canvas, {
      data: {
        labels: chart.labels,
        datasets: [
          {
            type: "bar", label: "Q1–Q3", data: chart.rows.map((r) => [r.q1, r.q3]),
            backgroundColor: SERIES_1, borderRadius: 4, borderSkipped: false,
            barPercentage: 0.55, categoryPercentage: 0.9, order: 1,
          },
          {
            type: "scatter", label: "Mediana",
            data: chart.rows.map((r, i) => ({ x: r.median, y: chart.labels[i] })),
            pointStyle: "line", rotation: 90, radius: 11, borderWidth: 3, hoverRadius: 13,
            borderColor: TEXT, backgroundColor: TEXT,
            order: 0, // lower order is drawn on top: the median tick over the bar
          },
        ],
      },
      options: {
        indexAxis: "y", maintainAspectRatio: false, animation: false,
        scales: {
          x: axis({ ticks: { color: MUTED, callback: (v) => pln.format(v) } }),
          y: { type: "category", grid: { display: false }, border: { display: false },
               ticks: { color: TEXT } },
        },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, color: TEXT } },
          tooltip: {
            callbacks: {
              title: (items) => chart.labels[items[0].dataIndex],
              label: (item) => {
                const r = chart.rows[item.dataIndex];
                return [`mediana ${money(r.median)}`, `Q1–Q3 ${money(r.q1)} – ${money(r.q3)}`,
                        `${r.offers} ofert`];
              },
            },
          },
        },
      },
    });
  });

  const trend = data.trend;
  const salaryCanvas = document.querySelector('canvas[data-trend="salary"]');
  if (salaryCanvas) {
    new Chart(salaryCanvas, {
      type: "line",
      data: {
        labels: trend.labels,
        datasets: [
          { label: "Mediana tygodnia", data: trend.median, borderColor: SERIES_1,
            backgroundColor: SERIES_1, borderWidth: 2, pointRadius: 4, spanGaps: true },
          { label: "Średnia 4 tygodni", data: trend.median_4w, borderColor: SERIES_2,
            backgroundColor: SERIES_2, borderWidth: 2, borderDash: [6, 4], pointRadius: 0,
            spanGaps: true },
        ],
      },
      options: {
        maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false },
        scales: { x: axis({ grid: { display: false } }),
                  y: axis({ ticks: { color: MUTED, callback: (v) => pln.format(v) } }) },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, color: TEXT } },
          tooltip: { callbacks: { label: (i) => `${i.dataset.label}: ${i.raw == null ? "–" : money(i.raw)}` } },
        },
      },
    });
  }
  const offersCanvas = document.querySelector('canvas[data-trend="offers"]');
  if (offersCanvas) {
    new Chart(offersCanvas, {
      type: "bar",
      data: { labels: trend.labels,
              datasets: [{ label: "Nowe oferty", data: trend.offers, backgroundColor: SERIES_1,
                           borderRadius: 4, barPercentage: 0.6 }] },
      options: {
        maintainAspectRatio: false, animation: false,
        scales: { x: axis({ grid: { display: false } }), y: axis({ beginAtZero: true }) },
        plugins: { legend: { display: false } },  // one series: the title says what it is
      },
    });
  }
})();
