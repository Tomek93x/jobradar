# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/Tomek93x/jobradar/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                       |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/jobradar/\_\_init\_\_.py               |        1 |        0 |        0 |        0 |    100% |           |
| src/jobradar/api/\_\_init\_\_.py           |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/api/health.py                 |       19 |        1 |        0 |        0 |     95% |        31 |
| src/jobradar/api/matches.py                |       53 |       17 |        8 |        0 |     62% |57-60, 65, 76-77, 108-115, 124-140 |
| src/jobradar/api/metrics.py                |       15 |        0 |        6 |        0 |    100% |           |
| src/jobradar/api/offers.py                 |       62 |       21 |       12 |        2 |     58% |30-32, 41, 57, 72, 80-81, 89-99, 106-107, 109-111, 118 |
| src/jobradar/auth.py                       |       47 |        0 |       14 |        0 |    100% |           |
| src/jobradar/cli.py                        |      166 |       94 |       32 |        3 |     42% |41-46, 50-55, 59-67, 71-77, 81-89, 98-105, 109-121, 129-155, 159-165, 169-174, 238, 246-252, 256 |
| src/jobradar/config.py                     |       55 |        0 |        0 |        0 |    100% |           |
| src/jobradar/cv\_input.py                  |       69 |        1 |       22 |        1 |     98% |        92 |
| src/jobradar/db/\_\_init\_\_.py            |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/db/base.py                    |        9 |        0 |        0 |        0 |    100% |           |
| src/jobradar/db/readiness.py               |       47 |        5 |       12 |        3 |     86% |28, 32, 41, 48, 67 |
| src/jobradar/db/session.py                 |       13 |        4 |        0 |        0 |     69% |16, 21, 26-27 |
| src/jobradar/embeddings/\_\_init\_\_.py    |        5 |        0 |        0 |        0 |    100% |           |
| src/jobradar/embeddings/base.py            |       15 |        0 |        2 |        0 |    100% |           |
| src/jobradar/embeddings/factory.py         |       10 |        0 |        4 |        0 |    100% |           |
| src/jobradar/embeddings/fake.py            |       28 |        1 |        4 |        0 |     97% |        42 |
| src/jobradar/embeddings/gemini.py          |       46 |        1 |       10 |        0 |     98% |        41 |
| src/jobradar/embeddings/indexing.py        |       53 |        0 |       14 |        0 |    100% |           |
| src/jobradar/llm/\_\_init\_\_.py           |       11 |        0 |        4 |        0 |    100% |           |
| src/jobradar/llm/base.py                   |       18 |        0 |        0 |        0 |    100% |           |
| src/jobradar/llm/fake.py                   |       22 |        1 |        0 |        0 |     95% |        74 |
| src/jobradar/llm/gemini.py                 |       65 |        6 |       12 |        2 |     90% |33, 67-68, 77-78, 110 |
| src/jobradar/llm/gemini\_json.py           |       57 |       15 |       12 |        5 |     68% |39, 55-\>57, 68-69, 71-72, 80, 83-86, 102-106 |
| src/jobradar/llm/interview.py              |       57 |       10 |        4 |        0 |     77% |117, 126, 144, 149-150, 154-158 |
| src/jobradar/llm/prompt.py                 |        6 |        0 |        0 |        0 |    100% |           |
| src/jobradar/main.py                       |       78 |       15 |        6 |        0 |     80% |     41-56 |
| src/jobradar/matching\_scale.py            |       14 |        1 |        6 |        1 |     90% |        36 |
| src/jobradar/models/\_\_init\_\_.py        |       16 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/application.py         |       35 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/company.py             |       10 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/cv.py                  |       14 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/exchange\_rate.py      |       11 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/fetch\_run.py          |       21 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/interview.py           |       17 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/llm\_usage.py          |       14 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/match.py               |       22 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/offer.py               |       46 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/offer\_link.py         |       14 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/relevance.py           |       17 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/report.py              |       17 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/tech\_alias.py         |       10 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/user.py                |       17 |        0 |        0 |        0 |    100% |           |
| src/jobradar/models/vector.py              |        4 |        0 |        0 |        0 |    100% |           |
| src/jobradar/observability/\_\_init\_\_.py |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/observability/instrumented.py |       79 |        8 |        0 |        0 |     90% |69, 85-87, 95, 126, 134-135 |
| src/jobradar/observability/logs.py         |       41 |        2 |       12 |        0 |     96% |     43-44 |
| src/jobradar/observability/metrics.py      |       19 |        0 |        0 |        0 |    100% |           |
| src/jobradar/observability/middleware.py   |       38 |        2 |        6 |        1 |     93% |     26-27 |
| src/jobradar/queue.py                      |       38 |        4 |        4 |        0 |     90% |54-55, 61-62 |
| src/jobradar/repositories/\_\_init\_\_.py  |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/repositories/fetch\_stats.py  |       34 |        5 |        0 |        0 |     85% |42, 63-66, 73-74 |
| src/jobradar/repositories/insights.py      |       25 |        0 |        2 |        0 |    100% |           |
| src/jobradar/repositories/market.py        |       68 |        0 |        2 |        0 |    100% |           |
| src/jobradar/repositories/matching.py      |       28 |        3 |        4 |        0 |     84% |     22-24 |
| src/jobradar/repositories/offer\_browse.py |       76 |        1 |       16 |        1 |     98% |        99 |
| src/jobradar/repositories/offers.py        |       48 |        5 |       10 |        0 |     91% |45-48, 54, 75-76 |
| src/jobradar/repositories/search.py        |       71 |        1 |       16 |        2 |     97% |80, 91-\>93 |
| src/jobradar/schemas/\_\_init\_\_.py       |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/schemas/assessment.py         |        7 |        0 |        0 |        0 |    100% |           |
| src/jobradar/schemas/match.py              |        5 |        0 |        0 |        0 |    100% |           |
| src/jobradar/schemas/offer.py              |       51 |        0 |        8 |        0 |    100% |           |
| src/jobradar/seed/\_\_init\_\_.py          |        3 |        0 |        0 |        0 |    100% |           |
| src/jobradar/seed/loader.py                |       43 |        1 |        6 |        1 |     96% |        91 |
| src/jobradar/seed/runner.py                |       75 |        3 |       22 |        2 |     95% |91-92, 103 |
| src/jobradar/services/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/services/assessment.py        |      146 |        8 |       28 |        4 |     92% |130-131, 217, 222-\>262, 226, 257-260, 282-\>284 |
| src/jobradar/services/evaluation.py        |      119 |        3 |       30 |        6 |     94% |109, 122, 200, 217-\>215, 219-\>197, 240-\>238 |
| src/jobradar/services/fx.py                |       79 |        1 |        8 |        0 |     99% |       113 |
| src/jobradar/services/guests.py            |       42 |       12 |        6 |        1 |     65% |45-48, 52, 55-56, 58-66, 68, 77 |
| src/jobradar/services/ingest.py            |      180 |       11 |       26 |        1 |     94% |125-\>exit, 291-293, 295, 301-302, 307-310, 331 |
| src/jobradar/services/interview.py         |       57 |        5 |        8 |        3 |     88% |56, 74-75, 78-79 |
| src/jobradar/services/query\_embedding.py  |       31 |        3 |        6 |        0 |     92% | 43, 48-49 |
| src/jobradar/services/report.py            |      157 |        6 |       26 |        3 |     95% |149, 181-\>183, 183-\>185, 234-235, 253-255 |
| src/jobradar/services/tracker.py           |       72 |        2 |       16 |        1 |     97% |  168, 174 |
| src/jobradar/skills/\_\_init\_\_.py        |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/skills/dictionary.py          |       27 |        1 |        6 |        0 |     97% |       254 |
| src/jobradar/skills/extraction.py          |       84 |        0 |       22 |        0 |    100% |           |
| src/jobradar/skills/normalizer.py          |       46 |        8 |        6 |        0 |     77% |63, 68, 77, 96-100 |
| src/jobradar/sources/\_\_init\_\_.py       |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/sources/adapters.py           |      146 |        3 |       58 |        7 |     95% |69-\>60, 86-87, 127-\>exit, 246-\>exit, 251-\>249, 253-\>246, 261 |
| src/jobradar/sources/base.py               |       42 |        3 |        4 |        0 |     93% |74, 103, 107 |
| src/jobradar/sources/catalog.py            |       16 |        0 |        2 |        0 |    100% |           |
| src/jobradar/sources/http.py               |      103 |        5 |       26 |        1 |     95% |116-117, 130, 167-168 |
| src/jobradar/sources/jsonld.py             |       64 |       10 |       22 |        6 |     81% |33-\>exit, 43-44, 56, 63, 70-71, 78-79, 92, 97 |
| src/jobradar/sources/normalize.py          |       91 |        8 |       40 |        8 |     88% |42, 51, 65, 75, 102, 113-114, 125, 134-\>140, 138-\>135 |
| src/jobradar/sources/registry.py           |       32 |        0 |        8 |        0 |    100% |           |
| src/jobradar/sources/robots.py             |       62 |        0 |       28 |        1 |     99% |   63-\>43 |
| src/jobradar/web/\_\_init\_\_.py           |        0 |        0 |        0 |        0 |    100% |           |
| src/jobradar/web/evaluation.py             |       57 |       18 |        8 |        0 |     63% |56-59, 67-76, 98, 128-139, 149 |
| src/jobradar/web/insights.py               |       34 |        0 |        0 |        0 |    100% |           |
| src/jobradar/web/interview.py              |       45 |       23 |       10 |        0 |     40% |52, 54-58, 60-70, 91, 93-104 |
| src/jobradar/web/reports.py                |       33 |        4 |        2 |        1 |     86% |37, 59, 69, 79 |
| src/jobradar/web/routes.py                 |      217 |       50 |       40 |        0 |     72% |132-138, 163-164, 173-177, 203, 213, 230-231, 271-273, 293-295, 297-301, 303-308, 311-318, 339, 342-354, 435-436, 438-450, 538-539, 549-551 |
| src/jobradar/web/templating.py             |       49 |        1 |       16 |        1 |     97% |        67 |
| src/jobradar/web/tracker.py                |       77 |       22 |        8 |        1 |     66% |47-49, 58, 61, 69-70, 80-84, 102-103, 125, 141, 143-150, 162 |
| src/jobradar/worker.py                     |      103 |       25 |        8 |        1 |     73% |41-49, 53-57, 122-\>124, 130-132, 145-149, 155-157 |
| **TOTAL**                                  | **4286** |  **460** |  **760** |   **70** | **88%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/Tomek93x/jobradar/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/Tomek93x/jobradar/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Tomek93x/jobradar/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/Tomek93x/jobradar/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2FTomek93x%2Fjobradar%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/Tomek93x/jobradar/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.