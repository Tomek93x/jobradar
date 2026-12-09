"""Generates monitoring/grafana/dashboards/jobradar.json (run after changing the panels).

One measure per panel (never two y-axes), stat tiles for the headline numbers, legends on
multi-series panels, Grafana's fixed "classic" categorical palette.
"""

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "monitoring/grafana/dashboards/jobradar.json"
# The Helm chart ships the same dashboard (it can only read files inside the chart).
CHART_COPY = ROOT / "deploy/helm/jobradar/files/grafana-dashboard.json"
DS = {"type": "prometheus", "uid": "prometheus"}
_next_id = iter(range(1, 100))


def target(expr: str, legend: str = "") -> dict[str, Any]:
    return {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": "A"}


def timeseries(
    title: str, exprs: list[tuple[str, str]], unit: str, x: int, y: int, w: int = 12,
    description: str = "", stack: bool = False,
) -> dict[str, Any]:  # fmt: skip
    targets = [target(e, legend) | {"refId": chr(65 + i)} for i, (e, legend) in enumerate(exprs)]
    return {
        "id": next(_next_id), "type": "timeseries", "title": title, "description": description,
        "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": 8}, "targets": targets,
        "fieldConfig": {
            "defaults": {
                "unit": unit, "color": {"mode": "palette-classic"},
                "custom": {"lineWidth": 2, "fillOpacity": 10 if stack else 0, "showPoints": "never",
                           "stacking": {"mode": "normal" if stack else "none"},
                           "axisSoftMin": 0},
            },
            "overrides": [],
        },
        "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
    }  # fmt: skip


def stat(title: str, expr: str, unit: str, x: int, y: int, description: str = "") -> dict[str, Any]:
    return {
        "id": next(_next_id), "type": "stat", "title": title, "description": description,
        "datasource": DS, "gridPos": {"x": x, "y": y, "w": 6, "h": 4}, "targets": [target(expr)],
        "fieldConfig": {"defaults": {"unit": unit, "decimals": 2 if unit == "currencyUSD" else 0,
                                     "color": {"mode": "fixed", "fixedColor": "text"}},
                        "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "none",
                    "graphMode": "area", "textMode": "value"},
    }  # fmt: skip


def row(title: str, y: int) -> dict[str, Any]:
    return {"id": next(_next_id), "type": "row", "title": title, "collapsed": False,
            "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}  # fmt: skip


HTTP = "jobradar_http_request_duration_seconds"
panels = [
    stat("Zapytania HTTP / s", f"sum(rate({HTTP}_count[5m]))", "reqps", 0, 0),
    stat("Błędy 5xx (24 h)", f'sum(increase({HTTP}_count{{status=~"5.."}}[24h]))', "short", 6, 0),
    stat("Wywołania LLM (24 h)", "sum(increase(jobradar_llm_calls_total[24h]))", "short", 12, 0),
    stat(
        "Szacowany koszt LLM (24 h)",
        "sum(increase(jobradar_llm_cost_usd_total[24h]))",
        "currencyUSD",
        18,
        0,
        "Tokeny razy ceny z JOBRADAR_LLM_PRICE_*",
    ),
    row("API", 4),
    timeseries(
        "Czas odpowiedzi p95 per endpoint",
        [
            (
                f"histogram_quantile(0.95, sum by (le, route) (rate({HTTP}_bucket"
                f'{{route!="/metrics"}}[5m])))',
                "{{route}}",
            )
        ],
        "s",
        0,
        5,
    ),
    timeseries(
        "Zapytania / s per status",
        [(f"sum by (status) (rate({HTTP}_count[5m]))", "{{status}}")],
        "reqps",
        12,
        5,
        stack=True,
    ),
    row("Worker", 13),
    timeseries(
        "Zadania workera per wynik (1 h)",
        [
            (
                "sum by (task, status) (increase(jobradar_worker_jobs_total[1h]))",
                "{{task}} · {{status}}",
            )
        ],
        "short",
        0,
        14,
    ),
    timeseries(
        "Czas zadań p95",
        [
            (
                "histogram_quantile(0.95, sum by (le, task) "
                "(rate(jobradar_worker_job_duration_seconds_bucket[30m])))",
                "{{task}}",
            )
        ],
        "s",
        12,
        14,
    ),
    row("LLM i embeddingi", 22),
    timeseries(
        "Wywołania per rodzaj i wynik (1 h)",
        [
            (
                "sum by (kind, status) (increase(jobradar_llm_calls_total[1h]))",
                "{{kind}} · {{status}}",
            )
        ],
        "short",
        0,
        23,
        w=8,
    ),
    timeseries(
        "Tokeny LLM (1 h)",
        [("sum by (direction) (increase(jobradar_llm_tokens_total[1h]))", "{{direction}}")],
        "short",
        8,
        23,
        w=8,
        stack=True,
    ),
    timeseries(
        "Czas wywołania p95",
        [
            (
                "histogram_quantile(0.95, sum by (le, kind) "
                "(rate(jobradar_llm_call_duration_seconds_bucket[30m])))",
                "{{kind}}",
            )
        ],
        "s",
        16,
        23,
        w=8,
    ),
    row("Źródła ofert", 31),
    timeseries(
        "Nowe oferty per źródło (24 h)",
        [
            (
                'sum by (source) (increase(jobradar_fetch_offers_total{outcome="created"}[24h]))',
                "{{source}}",
            )
        ],
        "short",
        0,
        32,
        w=8,
    ),
    timeseries(
        "Uruchomienia per wynik (24 h)",
        [
            (
                "sum by (source, status) (increase(jobradar_fetch_runs_total[24h]))",
                "{{source}} · {{status}}",
            )
        ],
        "short",
        8,
        32,
        w=8,
        description="stopped = blokada (403/429/CAPTCHA), źródło wyłączone do jutra",
    ),
    timeseries(
        "Zapytania HTTP do portali (24 h)",
        [("sum by (source) (increase(jobradar_fetch_requests_total[24h]))", "{{source}}")],
        "short",
        16,
        32,
        w=8,
    ),
]

dashboard = {
    "uid": "jobradar", "title": "JobRadar", "tags": ["jobradar"], "timezone": "browser",
    "schemaVersion": 39, "version": 1, "refresh": "30s",
    "time": {"from": "now-6h", "to": "now"}, "panels": panels,
}  # fmt: skip

if __name__ == "__main__":
    for path in (OUT, CHART_COPY):
        path.write_text(
            json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"wrote {path}")
