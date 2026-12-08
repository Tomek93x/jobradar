"""Technology dictionary: canonical names, synonyms, and what is *not* a technology.

Portals tag offers inconsistently ("Postgres", "PostgreSQL", "postgresql 15", "K8s"); one
canonical name per technology makes counting and comparing with a CV meaningful.
"""

import re
from collections.abc import Iterable

# canonical name -> aliases (lowercase; the canonical name itself is implied)
TECHNOLOGIES: dict[str, tuple[str, ...]] = {
    # languages
    "Python": ("python3", "python 3", "py"),
    "Java": ("java 8", "java 11", "java 17", "java 21", "java se", "core java"),
    "Kotlin": (),
    "Scala": (),
    "JavaScript": ("js", "java script", "ecmascript", "es6", "vanilla js"),
    "TypeScript": ("ts",),
    "Go": ("golang", "go lang"),
    "Rust": (),
    "C": ("ansi c",),
    "C++": ("cpp", "c plus plus", "modern c++", "c++17", "c++20"),
    "C#": ("csharp", "c sharp"),
    "PHP": ("php8", "php 8", "php7"),
    "Ruby": (),
    "Swift": (),
    "Objective-C": ("objective c", "objc"),
    "Dart": (),
    "R": (),
    "SQL": ("t-sql", "tsql", "pl/sql", "plsql", "ansi sql"),
    "Bash": ("shell", "shell scripting", "bash scripting", "sh"),
    "PowerShell": (),
    "Elixir": (),
    "Haskell": (),
    "Clojure": (),
    "Perl": (),
    "Groovy": (),
    "Lua": (),
    "Solidity": (),
    "ABAP": ("sap abap",),
    "COBOL": (),
    "Matlab": (),
    # backend frameworks
    "Django": ("django rest framework", "drf", "django orm"),
    "FastAPI": ("fast api",),
    "Flask": (),
    "Spring": ("spring framework", "spring mvc"),
    "Spring Boot": ("springboot", "spring-boot"),
    "Hibernate": ("jpa", "hibernate orm"),
    ".NET": (
        "dotnet",
        "dot net",
        ".net core",
        "asp.net",
        "asp.net core",
        ".net framework",
        "net core",
    ),
    "Node.js": ("node", "nodejs", "node js"),
    "Express": ("express.js", "expressjs"),
    "NestJS": ("nest.js", "nest"),
    "Laravel": (),
    "Symfony": (),
    "Ruby on Rails": ("rails", "ror"),
    "Celery": (),
    "SQLAlchemy": (),
    "Pydantic": (),
    "gRPC": ("grpc",),
    "GraphQL": (),
    "REST": ("rest api", "restful", "rest apis", "restful api"),
    "Microservices": ("microservice", "micro-services", "mikroserwisy"),
    # frontend
    "React": ("react.js", "reactjs", "react js"),
    "React Native": (),
    "Next.js": ("nextjs", "next"),
    "Angular": ("angularjs", "angular 2+"),
    "Vue.js": ("vue", "vuejs", "vue 3", "nuxt", "nuxt.js"),
    "Svelte": (),
    "Redux": (),
    "HTML": ("html5",),
    "CSS": ("css3", "scss", "sass", "less"),
    "Tailwind CSS": ("tailwind",),
    "jQuery": (),
    "Webpack": (),
    "Flutter": (),
    # data stores
    "PostgreSQL": ("postgres", "postgresql 15", "psql", "postgre", "postgresql/postgis"),
    "MySQL": ("mariadb",),
    "Oracle Database": ("oracle", "oracle db"),
    "Microsoft SQL Server": ("mssql", "ms sql", "sql server", "ms sql server"),
    "SQLite": (),
    "MongoDB": ("mongo",),
    "Redis": (),
    "Elasticsearch": ("elastic search", "elastic", "opensearch", "elk"),
    "Cassandra": ("apache cassandra",),
    "DynamoDB": ("aws dynamodb",),
    "Snowflake": (),
    "BigQuery": ("google bigquery",),
    "Redshift": ("aws redshift",),
    "ClickHouse": (),
    "Neo4j": (),
    "pgvector": (),
    # data & ML
    "Apache Kafka": ("kafka",),
    "RabbitMQ": ("rabbit mq", "amqp"),
    "Apache Spark": ("spark", "pyspark"),
    "Apache Airflow": ("airflow",),
    "dbt": ("data build tool",),
    "Databricks": (),
    "Hadoop": ("hdfs",),
    "Pandas": (),
    "NumPy": ("numpy",),
    "scikit-learn": ("sklearn", "scikit learn"),
    "PyTorch": ("torch",),
    "TensorFlow": ("keras",),
    "MLflow": (),
    "AI/ML": (
        "ai",
        "ml",
        "machine learning",
        "artificial intelligence",
        "deep learning",
        "uczenie maszynowe",
        "sztuczna inteligencja",
        "ai/ml",
        "ml/ai",
    ),
    "LLM": (
        "llms",
        "large language models",
        "genai",
        "generative ai",
        "openai",
        "langchain",
        "rag",
    ),
    "Power BI": ("powerbi",),
    "Tableau": (),
    "ETL": ("elt",),
    # cloud & devops
    "AWS": ("amazon web services", "aws lambda", "lambda", "ec2", "s3", "ecs", "eks"),
    "Azure": ("microsoft azure", "azure devops"),
    "GCP": ("google cloud", "google cloud platform"),
    "Docker": ("docker compose", "docker-compose", "containers"),
    "Kubernetes": ("k8s", "k3s", "openshift", "aks", "gke"),
    "Helm": (),
    "Terraform": ("terragrunt",),
    "Ansible": (),
    "Pulumi": (),
    "Linux": ("unix", "ubuntu", "debian", "rhel", "centos"),
    "Git": ("github", "gitlab", "bitbucket"),
    "CI/CD": (
        "ci",
        "cd",
        "ci/cd pipelines",
        "continuous integration",
        "gitlab ci",
        "github actions",
        "jenkins",
        "circleci",
        "argo cd",
        "argocd",
    ),
    "Prometheus": (),
    "Grafana": (),
    "Nginx": (),
    "Kafka Streams": (),
    # testing & quality
    "pytest": (),
    "JUnit": ("junit5", "junit 5"),
    "Selenium": (),
    "Cypress": (),
    "Playwright": (),
    "Jest": (),
    "Postman": (),
    "TDD": ("test driven development",),
    # mobile & other
    "Android": ("android sdk",),
    "iOS": ("ios sdk",),
    "Unity": (),
    "Salesforce": (),
    "SAP": ("sap hana", "s/4hana"),
    "Jira": ("confluence",),
}

# Common tags that are not technologies (languages, contracts, soft skills, methods).
NOT_TECHNOLOGIES = frozenset({
    "english", "polish", "german", "angielski", "polski", "niemiecki", "b2b", "uop", "uz",
    "agile", "scrum", "kanban", "teamwork", "communication", "remote", "hybrid", "office",
    "senior", "mid", "junior", "regular", "lead", "management", "leadership", "it",
    "software development", "programming", "backend", "frontend", "fullstack", "full stack",
    "devops", "testing", "qa", "data", "analytics", "security", "english b2", "english c1",
    "problem solving",
})  # fmt: skip

# Too ambiguous to look for in free text ("C" in "C-level", "Go" in "go-to", "R" in "R&D");
# still recognised as offer tags, where they are unambiguous.
TEXT_SEARCH_EXCLUDED = frozenset({
    "c", "r", "go", "ci", "cd", "next", "node", "nest", "lambda", "s3", "ts", "js", "sh",
    "shell", "rest", "elastic", "spark", "torch", "unity", "oracle", "py", "less", "ecs",
    "eks", "aks", "gke", "elt", "etl", "containers", "rails", "mongo", "swift", "dart",
    "rag", "ror", "drf", "jpa", "ai", "ml",
    # Polish / English words: "jest" = "is", "express delivery"
    "jest", "express",
})  # fmt: skip

_ALIASES: dict[str, str] = {}
for _canonical, _aliases in TECHNOLOGIES.items():
    for _alias in (_canonical.lower(), *_aliases):
        _ALIASES[_alias] = _canonical

_VERSION = re.compile(r"(?:\s+v?\d+(?:\.\d+)*\+?|\s*\(.*\))$")


def _clean(tag: str) -> str:
    return " ".join(tag.lower().replace("_", " ").split())


def normalize_tag(tag: str) -> str | None:
    """Canonical technology for an offer tag; None when the dictionary does not know it."""
    key = _clean(tag)
    if key in _ALIASES:
        return _ALIASES[key]
    stripped = _VERSION.sub("", key)  # "Python 3.12", "Angular (16+)"
    return _ALIASES.get(stripped)


def is_not_technology(tag: str) -> bool:
    return _clean(tag) in NOT_TECHNOLOGIES


def _alias_pattern(alias: str) -> str:
    # Word boundaries that also work for "c++", "c#", ".net", "node.js".
    return rf"(?<![\w+#.]){re.escape(alias)}(?![\w+#]|\.\w)"


_TEXT_PATTERN = re.compile(
    "|".join(
        _alias_pattern(alias)
        for alias in sorted(_ALIASES, key=len, reverse=True)  # longest first: "spring boot"
        if alias not in TEXT_SEARCH_EXCLUDED
    ),
    re.IGNORECASE,
)


def find_in_text(text: str) -> set[str]:
    """Technologies mentioned in free text (a CV, an offer title or description)."""
    return {_ALIASES[match.group(0).lower()] for match in _TEXT_PATTERN.finditer(text)}


def canonical_set(names: Iterable[str]) -> set[str]:
    """Normalise names already believed to be technologies; unknown ones kept as they are."""
    return {normalize_tag(n) or n.strip() for n in names if n.strip()}
