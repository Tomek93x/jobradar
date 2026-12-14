// Portfolio page: PL/EN switch, light/dark switch, live status of each project.
(function () {
  "use strict";
  var root = document.documentElement;

  var EN = {
    "skip": "Skip to content",
    "nav.label": "Sections",
    "nav.projects": "Projects",
    "nav.about": "About",
    "nav.infra": "Infrastructure",
    "nav.tech": "Tech stack",
    "theme.label": "Dark mode",
    "hero.tagline": "Years in IT infrastructure operations taught me what happens to code after it ships. Today I write that code: Python backends, APIs and LLM-powered systems, designed to run reliably in production.",
    "hero.projects": "See projects",
    "hero.cv": "Download CV",
    "hero.contact": "Contact",
    "stats.apps": "live projects",
    "stats.infra": "years in IT",
    "stats.python": "years of Python backend",
    "projects.eyebrow": "Portfolio",
    "projects.title": "Projects",
    "projects.lead": "Six applications run in production: each one can be opened and tried without signing up. The dot next to the name shows whether the app is responding right now.",
    "tags": "Technologies",
    "code": "Source code",
    "status.checking": "checking",
    "status.ok": "online",
    "status.down": "offline",
    "jobradar.alt": "JobRadar: job offers matched to a CV with a match percentage",
    "jobradar.problem": "Going through hundreds of job offers takes hours. JobRadar points out the ones that really fit your CV, and explains why.",
    "jobradar.b1": "Hybrid search: PostgreSQL full-text search combined with pgvector embeddings",
    "jobradar.b2": "An LLM scores the match, points out gaps in the CV and prepares interview questions",
    "jobradar.b3": "Offer fetching, embeddings and reports run as background jobs (Redis + arq)",
    "airport.alt": "Airport Service: flight search and popular destinations",
    "airport.problem": "Book a flight and pick a seat on the cabin map, with no risk of two people buying the same seat.",
    "airport.b1": "Django REST Framework API: JWT, OpenAPI and ticket sales in a transaction that prevents double booking",
    "airport.b2": "React + TypeScript frontend (Vite, TanStack Query) with types generated from OpenAPI",
    "airport.b3": "Free seats counted in SQL with no N+1 queries, verified in tests",
    "ksef.alt": "KSeF Hub: an invoice read from a PDF with field confidence and a KSeF number",
    "ksef.problem": "Typing invoices into Poland's national e-invoicing system (KSeF) by hand is slow and error-prone. Here a photo or a PDF is enough.",
    "ksef.b1": "OCR and an LLM read the fields with a confidence score; tax ID, totals and VAT rates are validated",
    "ksef.b2": "FA(3) XML checked against the official XSD schema, XAdES signature and submission to the KSeF 2.0 test environment with an official receipt (UPO)",
    "ksef.b3": "Submission through a queue that never sends the same invoice twice",
    "tasks.alt": "Task Manager: dashboard with task counts, team workload and a completed-tasks chart",
    "tasks.problem": "An IT team's tasks scattered across e-mails and chats get lost. Here everything is on one board, with deadlines and reminders.",
    "tasks.b1": "Drag-and-drop Kanban (HTMX), roles and permissions, change history",
    "tasks.b2": "Notifications and deadline reminders sent in the background (Celery + Redis)",
    "tasks.b3": "DRF REST API documented with OpenAPI (Swagger)",
    "orderflow.alt": "OrderFlow: an order passing through four services step by step",
    "orderflow.problem": "When payment or stock fails halfway through an order, the system has to clean up after itself. OrderFlow shows live how it does that.",
    "orderflow.b1": "Four FastAPI microservices talking through events on RabbitMQ",
    "orderflow.b2": "Saga with compensation, transactional outbox, idempotent consumers, retries with backoff and a DLQ",
    "orderflow.b3": "Live event panel (SSE) and switches that break payments, stock or the broker",
    "clipmind.alt": "ClipMind: lecture player with a scrolling, timestamped transcript",
    "clipmind.problem": "Finding one sentence in an hour-long recording is hard. ClipMind lets you search a video and ask questions about it.",
    "clipmind.b1": "Resumable upload straight to S3 (MinIO), a job pipeline with live progress and HLS streaming in three qualities",
    "clipmind.b2": "Timestamped transcription (Whisper or Gemini), chapters, a quiz and semantic search in pgvector",
    "clipmind.b3": "Chat about the video (RAG) with clickable sources and prompt-injection protection",
    "about.eyebrow": "About me",
    "about.title": "From the server room to the backend",
    "about.p1": "For almost two years I looked after systems that must not stop: 24/7 monitoring of banking servers, ITIL incident handling, backups and security patching. Later I administered Linux and Windows servers in the cloud.",
    "about.p2": "Since 2024 I have been writing Python backends. I take every project from the first commit to a running production system: tests, CI/CD, a container image, a Helm chart and backups. I know what happens to an application after deployment, and I design it to be maintainable.",
    "about.cert": "Amazon Web Services certification",
    "about.timeline": "Experience",
    "tl.py.when": "since 2024",
    "tl.py.where": "own projects and contracts",
    "tl.py.what": "APIs in Django and FastAPI, LLM-powered systems (RAG, embeddings, OCR) and their deployment on my own Kubernetes (k3s) server.",
    "tl.agileo.when": "01.2025 – 06.2025",
    "tl.agileo.what": "Rolled out GLPI for help-desk tickets and hardware inventory, supported users and wrote a Python script that automates employee settlements.",
    "tl.statscore.when": "06.2024 – 12.2024",
    "tl.statscore.what": "Technical support for a sports data platform, diagnosing and reporting bugs, working with the development team.",
    "tl.hostersi.when": "01.2024 – 06.2024",
    "tl.hostersi.what": "Administered Linux and Windows servers on AWS, Azure and GCP, monitoring (Nagios, Observium), Python scripts for log analysis.",
    "tl.kyndryl.when": "04.2022 – 12.2023",
    "tl.kyndryl.what": "24/7 monitoring of banking servers, ITIL incidents and changes, backups and security patching on more than 50 servers.",
    "infra.eyebrow": "Infrastructure",
    "infra.title": "One server, six applications",
    "infra.lead": "All projects run on my own Kubernetes (k3s) server, which I set up and maintain myself. Each application has its own namespace, Helm chart, secrets, and a separate PostgreSQL database and role.",
    "infra.svg": "Diagram: GitHub Actions builds images into GHCR; the VPS runs k3s with Traefik and cert-manager, six applications and a shared PostgreSQL and Redis; databases are backed up daily.",
    "d.users": "Users",
    "d.ci": "tests · lint · build",
    "d.images": "container images",
    "d.ingress": "ingress · routing by domain",
    "d.certs": "Let's Encrypt certificates",
    "d.apps": "each app: its own namespace, Helm chart and secrets",
    "d.apps.short": "each app: its own namespace,",
    "d.apps.short2": "Helm chart and secrets",
    "d.pg": "a separate database and role per app",
    "d.redis": "job queues",
    "d.backup": "Backups",
    "d.backup.sub": "daily pg_dump",
    "infra.c1.t": "Traffic and certificates",
    "infra.c1": "Traefik routes traffic by domain and enforces HTTPS; cert-manager renews Let's Encrypt certificates on its own.",
    "infra.c2.t": "Shared data",
    "infra.c2": "One PostgreSQL 17 with pgvector (a separate database and role per app) and one Redis with a separate database number per app.",
    "infra.c3": "GitHub Actions runs tests, the linter and type checks, builds the image and publishes it to GHCR. A deployment is a helm upgrade with the commit tag.",
    "infra.c4.t": "Backups",
    "infra.c4": "A daily pg_dump of every database and the roles, kept on the server for 7 days.",
    "tech.eyebrow": "Tech stack",
    "tech.title": "What I work with",
    "tech.db": "Databases",
    "tech.fts": "full-text search",
    "tech.emb": "embeddings",
    "tech.pi": "prompt-injection protection",
    "footer.made": "A static page (HTML + Tailwind) served by nginx on the same Kubernetes (k3s) server.",
    "footer.top": "Back to top ↑"
  };
  var META = {
    pl: { title: document.title, description: metaContent() },
    en: {
      title: "Tomasz Herman · Python Backend Developer",
      description: "Tomasz Herman: Python backend developer with an IT infrastructure background. APIs, LLM-powered systems and deployments on Kubernetes. Six projects running in production."
    }
  };
  var PL = {};          // original Polish texts, captured from the page
  var lang = root.lang === "en" ? "en" : "pl";
  var statuses = {};    // app -> "checking" | "ok" | "down"

  function metaContent() {
    var m = document.querySelector('meta[name="description"]');
    return m ? m.getAttribute("content") : "";
  }

  function t(key) {
    return lang === "en" && EN[key] !== undefined ? EN[key] : PL[key];
  }

  function capture() {
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var key = el.getAttribute("data-i18n");
      if (!(key in PL)) PL[key] = el.textContent;
    });
    document.querySelectorAll("[data-i18n-attr]").forEach(function (el) {
      el.getAttribute("data-i18n-attr").split(";").forEach(function (pair) {
        var p = pair.split(":"), key = p[1];
        if (!(key in PL)) PL[key] = el.getAttribute(p[0]);
      });
    });
    PL["status.checking"] = PL["status.checking"] || "sprawdzam";
    PL["status.ok"] = "online";
    PL["status.down"] = "niedostępna";
  }

  function apply() {
    root.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      if (el.closest("[data-status]")) return;   // status labels follow the check result
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-attr]").forEach(function (el) {
      el.getAttribute("data-i18n-attr").split(";").forEach(function (pair) {
        var p = pair.split(":");
        el.setAttribute(p[0], t(p[1]));
      });
    });
    document.title = META[lang].title;
    var m = document.querySelector('meta[name="description"]');
    if (m) m.setAttribute("content", META[lang].description);
    var btn = document.getElementById("lang-toggle");
    // Visible code first, so the accessible name contains the visible text (WCAG 2.5.3).
    btn.querySelector("[data-code]").textContent = lang === "en" ? "PL" : "EN";
    btn.querySelector("[data-name]").textContent = lang === "en" ? ": przełącz na polski" : ": switch to English";
    btn.setAttribute("lang", lang === "en" ? "pl" : "en");
    Object.keys(statuses).forEach(render);
    root.classList.remove("i18n-pending");
  }

  function save(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* private mode: not remembered */ }
  }

  // --- status of each project ------------------------------------------------------------
  function render(app) {
    var el = document.querySelector('[data-status="' + app + '"]');
    if (!el) return;
    var state = statuses[app];
    el.setAttribute("data-state", state);
    el.querySelector(".label").textContent = t("status." + state);
  }

  function check(app) {
    statuses[app] = "checking";
    render(app);
    var ctrl = "AbortController" in window ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) ctrl.abort(); }, 8000);
    fetch("/status/" + app, { cache: "no-store", signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) {
        statuses[app] = r.headers.get("X-App-Status") === "up" ? "ok" : "down";
        return r.text();   // read the (tiny) body, or the browser keeps the request open
      })
      .catch(function () { statuses[app] = "down"; })
      .then(function () { clearTimeout(timer); render(app); });
  }

  function checkAll() {
    document.querySelectorAll("[data-status]").forEach(function (el) {
      check(el.getAttribute("data-status"));
    });
  }

  // --- e-mail: assembled only in the browser ---------------------------------------------
  function rev(s) { return s.split("").reverse().join(""); }
  document.querySelectorAll("[data-mail-user]").forEach(function (a) {
    var addr = rev(a.getAttribute("data-mail-user")) + String.fromCharCode(64) + rev(a.getAttribute("data-mail-domain"));
    a.setAttribute("href", "mailto:" + addr);
    a.setAttribute("title", addr);
    var item = a.closest("[data-mail-item]");
    if (item) item.hidden = false;
  });

  // --- wiring ------------------------------------------------------------------------------
  capture();
  document.querySelectorAll("[data-status]").forEach(function (el) {
    statuses[el.getAttribute("data-status")] = "checking";
  });
  apply();

  document.getElementById("lang-toggle").addEventListener("click", function () {
    lang = lang === "en" ? "pl" : "en";
    save("lang", lang);
    apply();
  });

  var themeBtn = document.getElementById("theme-toggle");
  function syncTheme() { themeBtn.setAttribute("aria-pressed", String(root.classList.contains("dark"))); }
  syncTheme();
  themeBtn.addEventListener("click", function () {
    var dark = root.classList.toggle("dark");
    save("theme", dark ? "dark" : "light");
    syncTheme();
  });

  // Status checks never hold up the page: they start once it has loaded and the browser is idle.
  function later() { (window.requestIdleCallback || function (f) { setTimeout(f, 200); })(checkAll); }
  if (document.readyState === "complete") later(); else window.addEventListener("load", later);
})();
