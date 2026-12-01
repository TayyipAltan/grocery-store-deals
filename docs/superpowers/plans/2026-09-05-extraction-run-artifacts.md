# Flyer Pipeline — Project Plan

> **Status:** Rewritten 2026-09-06. This file replaces the previous *Extraction Run
> Artifacts* plan (run directories, `manifest.json`, `index.jsonl`, `promoted.json`,
> per-product crops). That design was built for an offline experiment loop. The project is
> now a small deployed service, so **Postgres is the store of record and the run-artifact
> layout is cancelled.** See [Repo cleanup](#repo-cleanup-what-to-delete-change-keep) for
> what that makes dead code. The original plan is recoverable from git history
> (`git show 62f6048:docs/superpowers/plans/2026-09-05-extraction-run-artifacts.md`).
>
> **Updated 2026-09-13: no VPS.** Hosting moved to GitHub's free tier — Actions builds and
> verifies every image, GHCR stores it, and a Codespace runs it on demand behind a public HTTPS
> link. No rented server, no domain, no SSH deploy key, no firewall. See
> [R5](#r5-there-is-no-always-on-server) for what that trades away and how to move to a VPS
> later without rewriting anything.

> **For agentic workers:** REQUIRED SUB-SKILL: use `superpowers:subagent-driven-development`
> or `superpowers:executing-plans` to work this plan task-by-task. Steps use checkbox
> (`- [ ]`) syntax.

---

## Contents

1. [New to this? Read this first](#new-to-this-read-this-first)
2. [Project description](#project-description)
3. [Scope](#scope)
4. [Stack](#stack)
5. [Why these choices, and not the obvious alternatives](#why-these-choices-and-not-the-obvious-alternatives)
6. [**Setting up WSL2**](#setting-up-wsl2-do-this-before-weekend-1) — the 60–90 minute
   first-time setup the rest of the plan assumes
7. [**Before you start: what to settle first**](#before-you-start-what-to-settle-first) — and
   whether Schema and API come before the weekends (they do)
8. [Schema](#schema) — the version to build, with the reason for every column
9. [API](#api) — endpoint contracts
10. [Weekends](#weekends) — each with a step-by-step **How to actually do this**
11. [Optional: per-product crop files](#optional-per-product-crop-files)
12. [The blog post](#the-blog-post)
13. [Plan review: design rationale and known risks](#plan-review-design-rationale-and-known-risks)
14. [Implementation notes](#implementation-notes-that-did-not-fit-anywhere-else)
15. [Learning links](#learning-links) — index; the links also sit inline where they are used
16. [Repo cleanup: what to delete, change, keep](#repo-cleanup-what-to-delete-change-keep)
17. [Definition of done](#definition-of-done)

**Reading order if you are about to start:** sections 1–5 once, then 6, 7, 8 and 9 carefully
before Weekend 1 begins, then work section 10 step by step. Sections 13 and 15 are reference —
consult, do not read through.

---

## New to this? Read this first

If you have never taken a service from a laptop to a public URL before, here is the shape of
it. The previous plan in this file was an offline experiment loop — scripts writing folders
of JSON. This one is a *deployed service*, which is a different discipline: the code has to
survive being restarted by someone else's machine, on a schedule you do not control, against a
database that already has data in it. Almost every design decision below is downstream of
that one difference.

**What you are building.** Three long-running processes talking over a private network — a
Postgres database, a FastAPI process, a Streamlit process — with a fourth (Caddy) in front as
the single entry point. A YAML file declares all four. A GitHub Actions workflow builds your
code into an image, uploads it to a registry, then starts the whole stack *from that image* on
a throwaway runner and fails the build if `/health` does not answer. Running the service
anywhere — your laptop, or a GitHub Codespace with a public HTTPS link — is then one command
that pulls that exact image by its commit SHA. Nothing is edited inside a running container,
ever. That is the whole trick, and it is the thing the blog post is about.

**The one idea to hold onto.** *Deploy an empty app first.* Weekend 1's first four hours ship
a service with one endpoint that returns `{"status": "ok"}` and nothing else. This feels like
procrastination and is the opposite. Every deployment failure you will hit — the missing
secret, the wrong base image, the port that is not published, the registry token without
`read:packages` — is much easier to diagnose when the app is fifteen lines and there is nothing
else to blame. Get the pipeline working while the code is trivial, and every commit for the
next three weekends rides a pipeline that already works.

### The vocabulary, in one paragraph each

- **Image, registry, tag.** An *image* is a frozen filesystem plus a start command — your
  code, its Python, its dependencies, all sealed. A *registry* (here GHCR, GitHub's) is where
  images are stored. A *tag* names one version of an image. You will tag with the git commit
  SHA, so `ghcr.io/you/flyer:a1b2c3d` is exactly the code at that commit. Wherever the
  service runs, nothing gets `git pull`ed and rebuilt; it only pulls images.

- **Multi-stage build.** A Dockerfile with two `FROM` lines. The first stage installs build
  tooling and compiles wheels; the second starts from a slim base and copies over *only* the
  finished packages. The compiler never ships to production. It typically halves the image,
  which matters because image size is deploy time.

- **Non-root user.** By default a container runs as root. If anything escapes the process, it
  escapes as root. `USER app` in the Dockerfile is one line and closes that.

- **Compose.** `compose.yaml` declares the four services, the network between them, the
  volumes that outlive containers, and the environment each gets. `docker compose up -d` is
  your entire production deployment. Services reach each other by service name — the API's
  database URL is `postgresql://…@db:5432/…`, where `db` is literally the service's name in
  the file.

- **Healthcheck.** A command the container runs against itself so Docker knows *alive* from
  *merely started*. Postgres accepts connections several seconds after the container starts;
  without `depends_on: condition: service_healthy` your API boots first, fails to connect,
  and crash-loops. This is the single most common first-Compose bug.

- **Migration.** A numbered, ordered Python script that changes the database schema — "add
  column `geldig_tot`". Alembic keeps them in a chain and records in the database which one it
  is on. `alembic upgrade head` means "apply every migration this database has not seen yet".
  A database is not a file you overwrite; it has data in it, so schema changes must be
  *incremental and ordered*, and that is all a migration is.

- **Service container (in CI).** GitHub Actions can start a real Postgres alongside your test
  job and hand you its address. This is what lets CI run `alembic upgrade head` against a
  genuinely empty database — the one condition your laptop can never reproduce, because your
  laptop's database has been growing one migration at a time for weeks.

- **Codespace and port forwarding.** A Codespace is a Linux VM GitHub runs for you, with your
  repo checked out and Docker available — effectively a free, temporary server (120 core-hours
  a month on a personal account, so ~60 hours on the 2-core machine). Any port a process
  listens on can be *forwarded*; mark it **Public** and GitHub gives it an HTTPS URL like
  `https://<codespace-name>-8080.app.github.dev` that anyone can open. GitHub terminates TLS,
  so you get HTTPS without a domain or a certificate. It stops after ~30 minutes idle, and the
  link only works while it is running.

- **202 + polling.** HTTP status `202 Accepted` means "I have taken your work, it is not done,
  here is a receipt". The client then asks `GET /posts/{id}` every second or two until the
  status changes. Two round trips instead of one, in exchange for never holding a connection
  open across a slow model call.

- **Event loop vs threadpool.** FastAPI runs `async def` handlers on a single event loop
  shared by every request. A blocking call inside one — like the Gemini SDK's — stops *all*
  requests for its duration. A plain `def` handler is instead run on a threadpool, where
  blocking is fine. This is why the extraction function must be `def`. Getting this backwards
  produces a service that appears to work and then freezes under any concurrency at all.

- **Content addressing.** The uploaded image is stored under a filename that *is* the sha256
  of its bytes. Two consequences for free: the same image uploaded twice lands on the same
  path instead of duplicating, and the filename is a checksum you can re-verify at any time.

### How a working session goes

Write the test, watch it fail, write the code, watch it pass, commit. The failure step is not
ceremony — a test you have never seen fail is a test you have no evidence actually checks
anything. Then push; CI runs ruff, mypy, pytest and `alembic upgrade head` on a clean
database; a merge to `main` builds the image and proves it boots. Running the new version is
`TAG=<sha> docker compose pull && docker compose up -d`, and rolling back is the same command
with the previous SHA. You never edit a file inside a running container.

Each weekend below opens with a **First-timer's note** saying what that block of work is
really for, and the section after the stack table explains why each tool was chosen over the
alternative you would otherwise reach for.

---

## Project description

A small LLM extraction service, shipped properly.

You upload a screenshot of a grocery store's Instagram flyer. A FastAPI service stores it,
sends it to Gemini for structured extraction, and returns the deals as JSON. A dashboard
shows current deals across ~15 local stores in Den Haag, sorted by price per unit. The whole
thing is built and verified automatically on push to `main`, and runs for free on GitHub
Codespaces whenever you want a public link.

**Effort:** three weekends, roughly 24 hours. Plus an optional +1.5 to +3 hours for
[per-product crop thumbnails](#optional-per-product-crop-files), which is not counted in the
24 and should only happen if a weekend runs short.

**The point of the project is the pipeline, not the groceries.** The extraction task is
deliberately small so the deployment, API design, and CI/CD get the attention. The groceries
make it concrete and give it a real user — you, before doing your shopping.

---

## Scope

**In:**

- Manual upload of Instagram flyer screenshots (feed posts and Stories both work)
- Gemini vision extraction into a validated schema
- Postgres storage with Alembic migrations
- FastAPI: upload, poll for status, list deals
- Streamlit dashboard: current deals across stores, sorted by price per unit
- **The source flyer shown in the dashboard with Gemini's bounding boxes drawn on it**, so
  every extracted price can be checked against the pixels it came from
- GitHub Actions → GHCR → a deploy check on every merge (Compose on the runner, `/health` must
  answer), and the same images run on demand in a GitHub Codespace — all within GitHub's free
  tier
- A measured cost-and-accuracy table for the blog post (see Weekend 3)

**Optional, only if the three weekends have room:**

- **Per-product crop files** — one JPEG per deal, cut from the flyer using its bounding box,
  so the deals table can show a thumbnail per row. Costs about **3 hours**; a cheaper variant
  gets the same thumbnails for about **1.5**. Fully specified in
  [Optional: per-product crop files](#optional-per-product-crop-files), deliberately kept out
  of the baseline 24.

**Out, deliberately:**

- Instagram scraping of any kind. Manual upload is the entire ingestion story.
- Price history and "is this actually a deal" comparisons. You will not have six months of
  data after three weekends. Say so in the post rather than faking it.
- Product normalisation via embeddings. Lowercase and strip units; that is enough.
- Watchlists, alerts, user accounts, recipe suggestions, national coverage.
- **Scoring the boxes.** They are a display aid, not a measured output. Your ground-truth
  files contain no box labels, and adding them is hours of work for a number the project does
  not need. Say "boxes are shown to make checking easy, and are not part of the accuracy
  table" and mean it.

---

## Stack

| Piece | Choice |
| --- | --- |
| API | FastAPI, SQLAlchemy 2.0, Pydantic v2 |
| Extraction | Gemini Flash-tier, vision with `response_schema` |
| Database | Postgres + Alembic |
| Images | Local volume, content-addressed by sha256 |
| Dashboard | Streamlit, consuming the API |
| Reverse proxy | Caddy — the single entry point, routing to API and dashboard — see [R5](#r5-there-is-no-always-on-server) |
| CI | GitHub Actions — ruff, mypy, pytest, `alembic upgrade head` |
| CD | GHCR image tagged by commit SHA → deploy check on the runner (`compose up`, curl `/health`) |
| Hosting | GitHub Codespaces, on demand, public forwarded port (HTTPS by GitHub) — or locally in WSL2 |

---
----------------------------------------------------------------------------------------------
## Why these choices, and not the obvious alternatives

Every row is a decision someone will ask you about, in an interview or in the blog comments.
Knowing *what you rejected and why* is most of what makes the choice look deliberate rather
than default.

### FastAPI, not Flask or Django

Flask gets you a route decorator and nothing else — request validation, response
serialisation and API docs are three separate extensions you then have to keep compatible.
Django brings an ORM, an admin, templates, auth and a migration system, of which you would
use one; it is the right answer for a content site and the wrong shape for a five-endpoint
JSON service. FastAPI reads your type hints and gives you validation, serialisation and an
OpenAPI page for free, which for a project whose deliverable is *API design* is exactly the
thing you want to be cheap.

### Postgres, not SQLite

SQLite would honestly work at this size, and if the goal were "track my groceries" it would
be the right call — one file, zero services. It is rejected for three reasons specific to
*this* project: a file-backed database inside a container needs a volume and careful handling
across container swaps, exactly the operational subtlety you are trying to learn properly;
CI's service-container pattern (and therefore migration testing on a clean database) has no
SQLite equivalent worth the name; and SQLite has no real `numeric` type, so prices land in
floats. Also, Postgres is what an SME already runs, and this project is a portfolio piece
aimed at SMEs.

### Alembic, not `Base.metadata.create_all()`

`create_all()` creates tables that do not exist and then stops. It will *never* alter a table
that does. So the first time you add a column, your laptop looks fine (fresh database, table
created with the new column) and production silently keeps the old schema until a query
explodes. Alembic stores an ordered chain of diffs and a marker in the database saying which
one it is on. This is also why the tests must build their schema with `alembic upgrade head`
rather than `create_all()` — otherwise the migrations are the one part of the system nothing
ever executes until deploy day.

### 202 + polling, not any of the four alternatives

- **Just block the request.** A 5–10 second HTTP request is above the default timeout of
  several proxies and load balancers, holds a worker for its whole duration, and gives the
  client nothing to show but a spinner. It also means a slow model turns into a *site-wide*
  outage the moment two people upload at once.
- **WebSockets.** Correct if you needed a stream of updates. You need one state change, which
  a client can poll for with three lines of code and no connection lifecycle to manage.
- **Webhooks.** Push the result to the client when it is ready — but that requires the client
  to be a publicly reachable server. Your client is a Streamlit page and, later, your phone.
- **A real queue (Celery / RQ / arq).** This is what production actually does, and it is the
  correct answer above roughly one job a minute. It costs you a broker (Redis) container, a
  worker container, a second deploy target, and its own failure modes. At one upload a day
  that is a weekend spent on infrastructure the project does not need. The honest framing —
  and the one to put in the blog post — is that **202-and-poll is the API contract, and the
  executor behind it is swappable**; you chose the cheapest executor on purpose, and
  [R1](#r1-backgroundtasks-is-the-right-contract-with-the-cheapest-possible-executor) records
  what that costs.

### Docker Compose on GitHub (Actions + Codespaces), not a VPS, Kubernetes, a PaaS, or systemd

- **A VPS** is the conventional home for this stack and was the original plan. It is rejected
  on cost and on lifetime: the project is practice, it will not stay online for months, and
  everything a VPS teaches that matters here — the image, the tag, the compose file, the
  reverse proxy, the health check — is still exercised. What you give up is an always-on URL,
  a real domain and certificate, and the SSH deploy step (see
  [R5](#r5-there-is-no-always-on-server)). Because the unit of deployment is
  `compose.yaml` plus an image tag, moving to a VPS later is an afternoon, not a rewrite.
- **Kubernetes** is a cluster scheduler. You have one machine and three containers.
- **A PaaS (Railway, Render, Fly).** This would genuinely be faster — probably an hour instead
  of four — and for most projects it is the better call. It is rejected here because the
  deployment *is* the project: a PaaS hides the registry, the image tag, the reverse proxy and
  the restart, which are precisely the four things the blog post is about and the four things
  an SME client will need you to understand.
- **systemd + a virtualenv on the box.** Works, and is how this was done for twenty years. But
  there is no image, so there is no tag, so there is no "run the previous version" — rollback
  becomes `git checkout` plus re-installing dependencies and hoping. The image tag is what
  buys you a one-line rollback.

### GHCR, not Docker Hub

Same feature set for your purposes, but GHCR authenticates with the token GitHub Actions
already hands your workflow, keeps private images free, lives next to the repo, and has no
anonymous pull-rate limit to trip over. Docker Hub means a second account and a second secret
for no gain.

### Tag by commit SHA, not `:latest`

`:latest` is not a version, it is a mutable pointer. With it you cannot answer "what code is
running right now", you cannot roll back (there is nothing to roll back *to*), and
`docker compose pull` may or may not fetch anything depending on cache. A SHA tag makes the
running version a fact you can look up, and rollback becomes editing one line. Keep pushing a
`:latest` alongside if you like — but never deploy from it.

### Caddy, not nginx or Traefik — and why keep a proxy at all

In a Codespace, GitHub's port forwarding already terminates HTTPS, so Caddy is not there for
certificates. It is there to be the **one published port**: `/dashboard` goes to Streamlit,
everything else to the API, and nothing else in compose is reachable from outside. Without it
you would forward two ports and the dashboard would need to know the API's public URL.

nginx does the same job with a longer config. Traefik is excellent and configured by container
labels, about an hour of reading. Caddy is five lines in a `Caddyfile` — and on the day you move
to a VPS, replacing `:80` with your domain gets you automatic Let's Encrypt certificates,
renewal included, with no other change. At this size that is the whole argument.

### Streamlit, not React or HTMX

The dashboard is not the point and every hour spent on it is an hour not spent on the
pipeline. Streamlit is roughly a hundred lines for two tabs, a filter and a sortable table,
and you already know it. React would be a day, plus a build step, plus a second image.

### Streamlit talks to the API, never to the database

Two consumers of one schema means two places to change every time a column moves, and it lets
the dashboard quietly compensate for endpoints the API is missing — so the API stays
half-finished and you never notice. Forcing the dashboard through HTTP means every gap shows
up immediately as a missing endpoint, which is the feedback you want.

### Gemini `response_schema`, not "ask for JSON and parse it"

Prompting for JSON gets you JSON *most* of the time, and the rest of the time markdown fences,
a trailing comma, or a chatty preamble — so you write a repair loop, and the repair loop
becomes a permanent part of the codebase. `response_schema` constrains decoding to your
Pydantic model, so a parse failure means something genuinely went wrong rather than the model
having a bad day about punctuation.

### A VLM, not OCR plus a parser

Already settled qualitatively, and Weekend 3 exists to document *why* with three annotated
failures rather than re-litigating it. Short version: flyer text is laid out in multi-column
promotional grids, printed over photographs, in mixed fonts and sizes. OCR returns a bag of
strings with the layout thrown away, and the layout is what tells you which price belongs to
which product.

### Draw in the dashboard, not at extraction time

The annotated flyer could be produced two ways. **Render once at extraction time** — draw the
boxes onto a copy of the image, save it as `overlay.jpg`, store the path — or **store only the
coordinates and draw at display time** in the dashboard.

Draw at display time. Four reasons, in order of weight:

- **It keeps a drawing library out of the API image.** Rendering server-side means Pillow's
  drawing stack (or worse, matplotlib) inside the container that must start fast and stay
  small. The dashboard is a separate image where that cost is already paid.
- **It removes a second artefact that can go stale.** An overlay file is derived data: re-run
  the extraction with a new prompt and every overlay on disk is now a picture of the old
  answer. Coordinates in the row next to the price cannot disagree with the price.
- **It makes the flyer interactive.** With the boxes as data, selecting a deal in the table
  can highlight *that* box and dim the others — which is the version that actually helps you
  check an extraction. A baked-in PNG can only ever show all boxes at once.
- **It is less code.** No overlay path column, no write step, no cleanup when a post is
  deleted.

The cost is redrawing on each page view. That is tens of milliseconds on a phone screenshot,
and `st.cache_data` on the fetch-and-draw makes it once per post per session anyway.

**But still serve the image bytes through the API**, rather than mounting the upload volume
into Caddy and serving it as a static directory. Static serving is faster and is the right
answer at scale, but it puts a second component in charge of deciding what is public, splits
"what the dashboard can see" across two config files, and breaks the rule that the dashboard
talks only to the API. At this size `FileResponse` costs nothing and keeps one boundary.

### sha256 filenames, not UUIDs

A UUID filename means storing the same image twice is invisible. A content hash makes
deduplication a property of the storage layout rather than a feature you have to write, and
the filename doubles as a checksum. The cost is that you cannot tell what a file is by
looking at its name — which is what the database is for.

### `numeric`, not `float`, for prices

Binary floating point cannot represent 0.10 exactly. Sum enough of them and your dashboard
shows €4.299999999999999. `numeric(8,2)` is exact decimal arithmetic, which is what money is.

### ruff, not black + isort + pylint

One binary replaces all three, with the same formatting behaviour as black, a fraction of the
runtime, and a single config block. Three tools means three configs that can disagree, and a
CI step that takes long enough that you start skipping it locally.

---

## Setting up WSL2 (do this before Weekend 1)

**You develop inside WSL2 — Ubuntu running on your Windows machine. This is the setup the rest
of the plan assumes**, so every command from here on is a Linux command typed into an Ubuntu
shell, not PowerShell.

The reason is dev/prod parity, one of the values the plan is built on. Your production target
is Linux, your containers are Linux, and every tool in this plan was written for Linux. Working
in Ubuntu means you are never translating — a command that works in this document works on your
machine, on the CI runner, and in a Codespace. The alternative, developing on native Windows, means
translating shell snippets, fighting line endings and permission bits, and debugging a class of
problem that exists only on your laptop and never in production. That is time spent learning
Windows rather than learning deployment.

**Budget 60–90 minutes, once, before Weekend 1 starts.** None of it counts against the 24.

### Step 1 — Install Ubuntu on WSL2 (15 min)

You already have WSL2, but only the `docker-desktop` distro, which is Docker's internal plumbing
and not somewhere you work. Install a real one. In **PowerShell as Administrator**:

```powershell
wsl --install -d Ubuntu
```

Reboot when prompted. On first launch Ubuntu asks for a UNIX username and password — these are
local to the distro and unrelated to your Windows login. The password is what `sudo` asks for;
choose something you can type often.

Verify, back in PowerShell:

```powershell
wsl -l -v      # expect: Ubuntu, Running, 2
```

If `VERSION` says 1, run `wsl --set-version Ubuntu 2`. Version 2 is required — version 1 cannot
run Docker.

→ [Microsoft: install WSL](https://learn.microsoft.com/en-us/windows/wsl/install) ·
[WSL basic commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)

**From here on, "the terminal" means Ubuntu**, opened from the Windows Terminal dropdown or by
typing `wsl` in PowerShell.

### Step 2 — Update Ubuntu and install the toolchain (15 min)

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl build-essential python3-pip python3-venv postgresql-client
```

`postgresql-client` is what gives you `psql`, which you will want in Weekend 1 to inspect the
schema. Ubuntu 24.04 ships Python 3.12, which is what this project targets — check with
`python3 --version`.

### Step 3 — Point Docker Desktop at Ubuntu (10 min)

Docker Desktop stays a Windows application; you just teach it to expose the `docker` command
inside Ubuntu.

1. Docker Desktop → Settings → General → **Use the WSL 2 based engine** (tick it).
2. Settings → Resources → **WSL Integration** → enable **Ubuntu**.
3. Apply & Restart.

Verify **from the Ubuntu terminal**:

```bash
docker run --rm hello-world
docker compose version
```

If `docker` is not found in Ubuntu, the integration toggle did not take — that is the only thing
that can be wrong here.

→ [Docker Desktop WSL2 backend](https://docs.docker.com/desktop/wsl/)

### Step 4 — Git identity and an SSH key (10 min)

Inside Ubuntu:

```bash
git config --global user.name "Tayyip Altan"
git config --global user.email "tayyip-altan@hotmail.com"
git config --global init.defaultBranch main

ssh-keygen -t ed25519 -C "tayyip-altan@hotmail.com"     # accept the default path
```

This keypair is for pushing to GitHub from Ubuntu. Add the public half to your account —
`cat ~/.ssh/id_ed25519.pub`, then GitHub → **Settings → SSH and GPG keys → New SSH key** — and
check with `ssh -T git@github.com`. The private half never leaves this machine; there is no
server to deploy to, so it does not go into any secret. Copy the public key from the terminal
rather than opening it in a Windows editor, which may rewrite the line endings.

Ubuntu's filesystem has real permissions, so `chmod 600 ~/.ssh/id_ed25519` behaves normally and
the `UNPROTECTED PRIVATE KEY FILE` error you would get on native Windows never appears.

→ [GitHub: generating a new SSH key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/generating-a-new-ssh-key-and-adding-it-to-the-ssh-agent)

### Step 5 — Move the repo into the Linux filesystem (20 min)

**This is the step with the real performance consequence.** Keep the repo at
`~/code/grocery-store-deals` inside Ubuntu, *not* at `/mnt/c/Users/tayyi/...`. Files under
`/mnt/c` are reached through a translation layer, and cross-filesystem I/O is roughly an order
of magnitude slower — the difference between a Docker build that takes 20 seconds and one that
takes four minutes, on every single build.

**Clone fresh rather than copying.** Your Windows checkout was made with `core.autocrlf=true`,
so every text file in it has CRLF line endings; copying it across drags those into Linux. A
fresh clone with Linux Git gives you LF throughout.

First, from Windows, make sure nothing is left behind — commit and push any work in progress.
Then in Ubuntu:

```bash
mkdir -p ~/code && cd ~/code
git clone <your-repo-url> grocery-store-deals
cd grocery-store-deals
```

Then bring across the two things Git does not carry, since `.env` and `data/` are both
gitignored:

```bash
cp /mnt/c/Users/tayyi/AIE/grocery-store-deals/.env .
cp -r /mnt/c/Users/tayyi/AIE/grocery-store-deals/data .
```

Finally set up the environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .            # once pyproject.toml exists; until then: pip install -r requirements.txt
```

Note `source .venv/bin/activate`, not `.venv\Scripts\Activate.ps1` — the Windows `.venv`
currently in the repo is not usable from Linux and should not be copied across. Let the fresh
clone build its own.

### Step 6 — Edit with VS Code over WSL (10 min)

From the Ubuntu terminal, inside the repo:

```bash
code .
```

The first run installs a small server into Ubuntu automatically. VS Code's window runs on
Windows while the files, the terminal, the Python interpreter and the extensions all run in
Linux — the bottom-left corner shows `WSL: Ubuntu` when it is working. Select the interpreter
at `~/code/grocery-store-deals/.venv/bin/python`.

Install the **WSL** extension if prompted. You can also browse the files from Explorer at
`\\wsl$\Ubuntu\home\<you>\code\` — useful occasionally, but do your editing through VS Code so
nothing rewrites line endings behind your back.

→ [VS Code: developing in WSL](https://code.visualstudio.com/docs/remote/wsl)

### Step 7 — Fix line endings for good (5 min)

Even with a fresh clone, add a `.gitattributes` so the repo is correct regardless of who clones
it where. This is the one Windows-origin trap that survives the move to WSL, and the failure is
genuinely baffling when it hits: a shell script with CRLF copied into a Linux image dies with
`exec format error` or `/bin/sh: not found` — errors that point at the shell, the base image or
the shebang, and never at the line endings.

```gitattributes
* text=auto eol=lf
*.sh   text eol=lf
*.yaml text eol=lf
*.yml  text eol=lf
Dockerfile* text eol=lf
Caddyfile   text eol=lf
*.png binary
*.jpg binary
*.jpeg binary
```

```bash
git add .gitattributes
git add --renormalize .
git status                  # expect line-ending-only changes, if any
git commit -m "chore: force LF line endings for container files"
```

### Verify before you start Weekend 1

All of these run in the Ubuntu terminal:

- [ ] `wsl -l -v` (from PowerShell) shows Ubuntu at version 2
- [ ] `docker run --rm hello-world` succeeds **from Ubuntu**
- [ ] `docker compose version` prints v2.x
- [ ] `pwd` inside the repo shows `/home/...`, **not** `/mnt/c/...`
- [ ] `python3 --version` is 3.12
- [ ] `psql --version` works
- [ ] `code .` opens VS Code showing `WSL: Ubuntu` bottom-left
- [ ] `.gitattributes` is committed

### Day-to-day, once you are set up

- **Everything is bash.** Every command in this plan runs as written. No `curl.exe`, no
  `Invoke-RestMethod`, no PowerShell translation — that whole class of friction is what the
  setup bought you.
- **`chmod +x` works and Git records it**, so scripts stay executable in the image.
- **PaddleOCR (Weekend 3) installs normally here**, which it does not on native Windows.
- **Reclaim memory** with `wsl --shutdown` from PowerShell when WSL has been running for days.
  If Docker plus Postgres plus Streamlit strains your RAM, cap WSL in
  `C:\Users\tayyi\.wslconfig` with `[wsl2]` / `memory=8GB`.
- **Windows still owns** Docker Desktop, your browser, and the GitHub web UI. Nothing else.

### What does *not* change

Worth saying plainly, because it is easy to over-correct: the Dockerfile, `compose.yaml`, the
`Caddyfile`, every GitHub Actions workflow, the migrations, the SQL, and all application code
are identical whether you develop on Windows, macOS or Linux. Those files only ever execute on
Linux. Your operating system is a detail of your keyboard, not of the system you are building —
which is itself a decent argument for containers, and worth one sentence in the blog post.

---

## Before you start: what to settle first

**Short answer: settle the schema before Weekend 1, sketch the API and let it evolve.**

The two are not symmetric, and the asymmetry is worth understanding because it is a general
rule, not a quirk of this project.

**The schema must be decided up front**, because Weekend 1 ends by writing the initial
migration, and migrations are an ordered chain you can only append to. Once a migration is
applied to a database that has data in it, changing your mind means a *second* migration that
renames or drops — exactly the non-additive change
[R6](#r6-nobody-runs-alembic-upgrade-head-in-production) warns you off, since it breaks the
"roll the image back and it still runs" property that makes deploys safe. The cost of getting
a column name or a grain wrong is therefore paid later and with interest. Spend the thirty
minutes now.

Concretely, before you write a line of code, decide and write down:

- **Dutch or English for column names and status values** ([R12](#r12-naming-is-half-dutch-and-the-api-contract-is-the-half-that-matters)).
  Whatever you choose, anything crossing the API boundary is English.
- **What `prijs_per_eenheid` means** — sticker price or effective price under the promotion
  ([R3](#r3-prijs_per_eenheid-cannot-be-sorted-as-specified--blocking)). Write it in the
  column comment.
- **The grain of cost and latency** — per post, not per deal
  ([R4](#r4-kosten_eur-on-deal-is-the-wrong-grain-and-makes-the-cost-number-wrong)).
- **What "the same upload twice" means** ([R8](#r8-sha256-unique-globally-is-stricter-than-re-upload-is-a-no-op)).

The section below has all four resolved already; the work is reading it once and agreeing,
not deriving it.

**The API can evolve during Weekend 2**, because adding an endpoint breaks nothing. New routes
are purely additive, no existing client notices, and nothing has to be migrated. What is
genuinely expensive to change later is the *shape of a response* once something consumes it —
so the one API decision to make up front is the 202-and-poll contract, because it determines
how the client is written and it is the one thing the dashboard depends on structurally. Fix
that now; let the query parameters on `GET /deals` grow as the dashboard tells you what it
needs.

**What this means for the weekend plan:** read the Schema and API sections below *before*
Weekend 1, not during it. Weekend 1 hour five is "write the initial migration", and if you are
still deciding what `prijs_per_eenheid` means at that point you have lost the hour.

### Hour zero: prerequisites, done before the first weekend starts

None of these are coding, all of them will block you, and each takes ten minutes when you are
not also debugging something else. Everything here is free. See
[R5](#r5-there-is-no-always-on-server).

- [ ] **Your own machine set up** — [Setting up WSL2](#setting-up-wsl2-do-this-before-weekend-1),
      all seven steps, ending with its verification checklist. 60–90 minutes, and everything
      after it assumes you are typing into Ubuntu.
- [ ] **The repo on GitHub, with Actions enabled.** Public repos get unlimited Actions minutes;
      a private repo gets 2,000 a month, which is plenty. The workflows request
      `permissions: packages: write` themselves, so no token needs creating for CI to push to
      GHCR. — [About billing for GitHub Actions](https://docs.github.com/en/billing/managing-billing-for-github-actions/about-billing-for-github-actions)
- [ ] **A Gemini API key** from [Google AI Studio](https://aistudio.google.com/) → *Get API
      key*. Put it in three places, never in the repo: your local `.env`; a **Codespaces
      secret** named `GEMINI_API_KEY` (github.com → Settings → Codespaces → Secrets, with
      access granted to this repo), which appears as an environment variable in every
      Codespace; and a **repository Actions secret** of the same name, used only by the
      nightly eval workflow. — [Gemini API quickstart](https://ai.google.dev/gemini-api/docs/quickstart) ·
      [Codespaces secrets](https://docs.github.com/en/codespaces/managing-your-codespaces/managing-your-account-specific-secrets-for-github-codespaces) ·
      [Using secrets in GitHub Actions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions)
- [ ] **Codespaces guard rails.** At github.com → Settings → Billing, confirm the Codespaces
      spending limit is **$0** (the default on personal accounts — it means you are stopped at
      the free quota, never charged). At Settings → Codespaces, set the default idle timeout
      (30 min is fine) and the retention period. — [About billing for GitHub Codespaces](https://docs.github.com/en/billing/managing-billing-for-github-codespaces/about-billing-for-github-codespaces)
- [ ] **GHCR pull access from WSL**, so you can run CI's images locally. Reuse the GitHub CLI's
      login instead of creating a token:

      ```bash
      gh auth refresh -h github.com -s read:packages
      gh auth token | docker login ghcr.io -u <your-github-username> --password-stdin
      ```

      — [Working with the Container registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [ ] **GHCR pull access from Codespaces.** Create a *classic* PAT with only `read:packages`
      (Settings → Developer settings → Personal access tokens → Tokens (classic)), give it an
      expiry, and store it as a Codespaces secret named `GHCR_PAT`. Inside a Codespace, log in
      once and the credential persists for that Codespace:
      `echo "$GHCR_PAT" | docker login ghcr.io -u "$GITHUB_USER" --password-stdin`.
      *(Alternative: make the package public after the first push and skip both GHCR steps.)*

**Not needed any more:** a VPS, a domain or DNS record, an SSH deploy key, firewall rules.

---

## Schema

Three tables. No product table in v1 — normalisation is cut.

This is the schema to build. Every non-obvious column below is annotated with *why it exists*,
and the ones that came out of the [plan review](#plan-review-design-rationale-and-known-risks)
link to the finding that put them there.

```sql
create table store (
  id                serial primary key,
  naam              text not null,
  instagram_handle  text
);

create table post (
  id            serial primary key,
  store_id      int not null references store(id) on delete cascade,
  sha256        text not null,
  opslag_pad    text not null,
  status        text not null default 'new'
                check (status in ('new','processed','failed')),
  fout          text,                          -- sanitised: no keys, no URLs, truncated

  geldig_van    date,                          -- flyer validity, nullable
  geldig_tot    date,

  model         text,                          -- per-call provenance lives here, not on deal
  prompt_versie text,
  kosten_eur    numeric(10,6),
  latentie_ms   int,

  aangemaakt    timestamptz not null default now(),

  unique (store_id, sha256, geldig_van)
);

create table deal (
  id                serial primary key,
  post_id           int not null references post(id) on delete cascade,
  product_ruw       text not null,             -- as printed on the flyer
  prijs             numeric(8,2),
  normale_prijs     numeric(8,2),              -- the crossed-out price, if the flyer prints one
  btw_inbegrepen    boolean,
  eenheid           text,                      -- as printed: "500g", "per kg", "1L"
  basis_eenheid     text check (basis_eenheid in ('kg','l','stuk')),
  prijs_per_eenheid numeric(8,2),              -- price per ONE basis_eenheid; NULL is normal
  actie_type        text check (actie_type in
                      ('2e_halve_prijs','x_voor_y','korting_pct','vaste_prijs')),

  -- Gemini's box, 0-1000 scale, resolution-independent. NULL = extracted but not located.
  -- Written already cleaned: sorted, clamped, never zero-area.
  bbox_ymin         smallint check (bbox_ymin between 0 and 1000),
  bbox_xmin         smallint check (bbox_xmin between 0 and 1000),
  bbox_ymax         smallint check (bbox_ymax between 0 and 1000),
  bbox_xmax         smallint check (bbox_xmax between 0 and 1000),
  check (num_nulls(bbox_ymin, bbox_xmin, bbox_ymax, bbox_xmax) in (0, 4)),
  check (bbox_ymax > bbox_ymin and bbox_xmax > bbox_xmin),

  -- crop_pad       text,   -- only for Optional Option A; Option B needs no column
  aangemaakt        timestamptz not null default now()
);

create index on deal (post_id);
create index on post (store_id, geldig_tot);
```

### Why each non-obvious column is there

- **`geldig_van` / `geldig_tot`** — the dashboard's headline feature is *current* deals, and
  `aangemaakt` is when you uploaded, not when the deal runs. Nullable, because plenty of
  Stories state no dates, and the dashboard needs a visible "dates unknown" state rather than
  silently including or excluding them. On `post`, not `deal`, because validity is a property
  of the flyer. ([R2](#r2-there-is-no-way-to-know-which-deals-are-current--blocking))

- **`basis_eenheid` beside `prijs_per_eenheid`** — €/kg and €/stuk cannot be sorted against
  each other. `prijs_per_eenheid` means "price per one `basis_eenheid`", and you sort only
  within one basis. Converting `500g → 0.5 kg` is the only normalisation in v1.
  ([R3](#r3-prijs_per_eenheid-cannot-be-sorted-as-specified--blocking))

- **`model`, `prompt_versie`, `kosten_eur`, `latentie_ms` on `post`** — these describe one API
  call, and one API call is one post. On `deal` they would be duplicated across every line of
  the flyer, so summing them over-counts by 6–12×, which would put a wrong cost number in the
  blog post. ([R4](#r4-kosten_eur-on-deal-is-the-wrong-grain-and-makes-the-cost-number-wrong))

- **`normale_prijs` and `btw_inbegrepen`** — the crossed-out price gives you a real discount
  percentage with no price history at all, which is the project's most interesting cut feature
  bought back for one column. Some local stores print ex-BTW prices, and comparing those
  against incl-BTW ones is a silent 21% error in your headline sort.
  ([R7](#r7-the-15-labelled-screenshots-are-8-and-in-a-third-schema))

- **`unique (store_id, sha256, geldig_van)`** rather than a global unique on `sha256` — the
  same image can legitimately belong to two stores, and a store reposting an identical flyer
  for a new week must be able to record the new validity window.
  ([R8](#r8-sha256-unique-globally-is-stricter-than-re-upload-is-a-no-op))

- **`check` constraints on `status`, `basis_eenheid`, `actie_type`** — free text accepts
  `'verwerked'`, and that row then vanishes from every dashboard filter with no error anywhere.
  ([R10](#r10-status-as-free-text))

- **Four `bbox_*` smallints, not an array or jsonb** — separate columns get per-value check
  constraints, so the database itself enforces half of the box validation regardless of which
  code path inserted the row. `num_nulls(...) in (0, 4)` means a box is all-present or
  all-absent, so nothing anywhere has to handle three-quarters of a rectangle.
  ([R14](#r14-model-supplied-coordinates-are-untrusted-input))

- **English `status` values in an otherwise Dutch column set** — status crosses the API
  boundary and appears in the blog post; `naam` and `buurt` do not.
  ([R12](#r12-naming-is-half-dutch-and-the-api-contract-is-the-half-that-matters))

**Reference:** [PostgreSQL numeric types](https://www.postgresql.org/docs/current/datatype-numeric.html)
(why `numeric`, never `float`, for money) ·
[PostgreSQL constraints](https://www.postgresql.org/docs/current/ddl-constraints.html) ·
[SQLAlchemy 2.0 ORM quick start](https://docs.sqlalchemy.org/en/20/orm/quickstart.html)

---

## API

Six endpoints. Small surface, but it contains the patterns that transfer.

```
GET   /health                 checks the database, not just the process
GET   /stores
POST  /posts                  multipart: image + store_id  →  202 + job id
GET   /posts/{id}             status + extracted deals, each with its bounding box
GET   /posts/{id}/image       the original flyer bytes, for the dashboard to draw on
GET   /deals?store_id=&basis_eenheid=&sort=price_per_unit
```

### The async job pattern is the centrepiece

Gemini takes a few seconds, so `POST /posts` must not block. It validates the upload, writes
the image, creates a `post` row with status `new`, kicks off a `BackgroundTask`, and returns
`202 Accepted` with a job id. The client polls `GET /posts/{id}` until status is `processed`
or `failed`.

Here the latency forces you into the pattern naturally rather than as an exercise, and it is
the single most transferable thing in the project. The honest caveat is that `BackgroundTasks`
is the right *contract* with the cheapest possible *executor* — production uses a queue, and
[R1](#r1-backgroundtasks-is-the-right-contract-with-the-cheapest-possible-executor) records
exactly what choosing the cheap one costs you.

**Reference:** [FastAPI Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/) ·
[MDN 202 Accepted](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/202) ·
[Azure async request-reply pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/async-request-reply) ·
[AIP-151 long-running operations](https://google.aip.dev/151)

### Endpoint contracts

```
POST /posts
    multipart: image + store_id, API key required
    202 + job id                                    on a new upload
    200 + the existing job id + "duplicate": true   on a (store_id, sha256, geldig_van) conflict
    413 over the size cap
    415 on a non-image content type
    401 without the API key
```

The duplicate case is the one people get wrong. A unique violation surfaces as an
`IntegrityError` → 500 unless you catch it explicitly; and do not replace it with a
check-then-insert, which races.

```
GET /posts/{id}
    status + the deals extracted from it
    each deal carries its bbox as {"ymin":..,"xmin":..,"ymax":..,"xmax":..} or null,
    so the dashboard has everything it needs to draw in one call
```

```
GET /posts/{id}/image
    FileResponse of the original bytes
    path read from the post row, NEVER from the URL (a path built from user input is a
      directory-traversal bug)
    Cache-Control: public, max-age=31536000, immutable   (the filename is its own hash)
    404 if the row is missing, and also if the row exists but the file does not
```

This is the only endpoint returning something other than JSON. Serving the bytes through the
API rather than pointing the browser at the volume is deliberate, and
[the alternatives section](#draw-in-the-dashboard-not-at-extraction-time) explains why — along
with why the *drawing* happens in the dashboard rather than here.

```
GET /deals?store_id=&basis_eenheid=kg&sort=price_per_unit&include_undated=false
    defaults to currently-valid only: geldig_tot >= current_date or geldig_tot is null
    sorting is only meaningful within one basis_eenheid, so that param is effectively
      required whenever sort=price_per_unit
    NULLS LAST, always
```

### Four things worth doing properly, since each costs minutes at this size

- **Pydantic response models distinct from the ORM models** — never return ORM objects. An ORM
  object serialises whatever attributes it happens to have, so a new internal column is
  silently published, and touching a lazy relationship inside the serialiser fires surprise
  queries. [FastAPI response models](https://fastapi.tiangolo.com/tutorial/response-model/)
- **Multipart validation** — content type, max size, and the hash computed *server-side*. A
  client-supplied hash verifies nothing.
  [FastAPI request files](https://fastapi.tiangolo.com/tutorial/request-files/)
- **An API key dependency on `POST /posts`** — it is the endpoint that spends money.
  [FastAPI dependencies](https://fastapi.tiangolo.com/tutorial/dependencies/) ·
  [FastAPI security](https://fastapi.tiangolo.com/tutorial/security/)
- **One consistent error envelope** — same JSON shape for every 4xx and 5xx.
  [FastAPI handling errors](https://fastapi.tiangolo.com/tutorial/handling-errors/)

---

## Weekends

### Weekend 1 — Deploy an empty app (8h)

**First-timer's note:** No business logic ships this weekend, and that is deliberate. You are
building the *road*, not the cargo. By Sunday night a stranger can open a public HTTPS link to
your Codespace and get `{"status":"ok"}` back, and that response came from an image built by a
robot from a commit hash — an image CI already started and health-checked before you ever
pulled it. Nothing you write for the rest of the project will be run by any other path. Expect this weekend to feel slow and unrewarding right up until the moment it
works, and expect at least one hour to disappear into a single wrong character in a secret or
a path — that hour is the whole reason you are doing it now, with fifteen lines of code, and
not in week three with a service to debug at the same time.

**First four hours: get a verified image and a public URL with nothing in it.**

- [ ] **FastAPI app with only `GET /health`** — and make it query the database once it exists
      (`select 1`), not just return a constant. A health check that only proves the Python
      process is alive will report healthy while every request 500s on a dead connection pool,
      which is the exact outage it was supposed to catch.
- [ ] **Multi-stage Dockerfile, non-root user** — build wheels in stage one, copy them into a
      slim stage two. Order the layers so `COPY requirements.txt` and the install come *before*
      `COPY src/`, or every one-line code change reinstalls every dependency and your deploy
      takes four minutes instead of forty seconds.
- [ ] **`compose.yaml` with the API behind Caddy** — only Caddy publishes a port to the host
      (`8080:80`). The API listens on the internal network, reachable by service name. A
      Codespace port marked Public is open to anyone with the link, so "publish the API port
      too, just for testing" is how it stays exposed.
- [ ] **GitHub Actions workflow:** build → push to GHCR tagged with the commit SHA → a
      **deploy-check job** that, on a fresh runner, does
      `TAG=<sha> docker compose pull && docker compose up -d`. `pull` is not optional here or
      anywhere you run the stack: without it `up -d` may see a locally cached tag and
      cheerfully restart the old code, producing the most confusing possible bug — a "new
      version" that is the old one.
- [ ] **Verify with a `curl` against `/health` in the deploy-check job** — through Caddy, with
      a short retry loop, since the containers need a few seconds. A job that ends at
      "`up -d` exited 0" is not a check; it tells you the containers were *started*, not that
      anything is serving. Without this you get green CI and an image that crash-loops the
      moment you run it, which is worse than a red build because nothing tells you to look.
- [ ] **Run the released image in a Codespace** with the Caddy port set to Public, and open
      `/health` from your phone.

Doing this before any business logic is the decision that makes the project work. You debug the
missing secret and the wrong base image while the app is fifteen lines, and every commit for
the next three weekends goes through a pipeline that already works.

**Second four hours:**

- [ ] **Postgres service in compose**, with a `healthcheck` (`pg_isready`) and
      `depends_on: condition: service_healthy` on the API. Also a **named volume** for its data
      — without one, `docker compose down` deletes your database, and you will find this out at
      the worst possible time. Postgres accepts TCP connections a few seconds after the
      container starts; the healthcheck is what stops your API from crash-looping in that gap.
- [ ] **Alembic wired up, the three tables in one initial migration.** Generate it with
      `--autogenerate` and then *read the file it produced* — autogenerate is a good first
      draft and a bad final answer; it routinely misses check constraints, index names and
      anything it cannot infer from the models.
- [ ] **`alembic upgrade head` running in CI against a Postgres service container.** This is
      the step that earns its own section in the blog post. Your local database got its schema
      one migration at a time over weeks, so it can hide a migration that is broken from
      scratch — a column referenced before it is added, a chain with two heads. A clean
      database every run is the only way to find that, and CI is the only place you get one for
      free.
- [ ] **Migrations applied on deploy** by a one-shot `migrate` service the API `depends_on`
      with `condition: service_completed_successfully` (see
      [R6](#r6-nobody-runs-alembic-upgrade-head-in-production)). The alternatives are worse:
      running migrations from the API's startup event races between replicas and couples schema
      changes to boot time; running them by hand with `docker compose exec` is the manual step
      the whole pipeline exists to eliminate, and it is the step people forget at 11pm.

**Budget note:** four hours is achievable because there is no server to provision — but only
if the Gemini key, the Codespaces secrets and GHCR pull access are already in place. Do
[Hour zero](#hour-zero-prerequisites-done-before-the-first-weekend-starts) *before* the weekend
starts. See [R5](#r5-there-is-no-always-on-server).

#### How to actually do this — Weekend 1, hours 1–4

Work in this order. Each step is verifiable on its own, so when something breaks you know
which step broke it. Do not move on until the check passes.

**1. The app (20 min).** `pip install fastapi 'uvicorn[standard]'`, then a `main.py` with one
route returning `{"status": "ok"}`. Run `uvicorn flyer.main:app --reload` and curl it.
→ [FastAPI first steps](https://fastapi.tiangolo.com/tutorial/first-steps/)

**2. The package (20 min).** Before Docker, make the code installable: a `pyproject.toml` with
`[project]` and a `src/flyer/` layout, then `pip install -e .`. Doing this now rather than
later is what lets the Dockerfile say `pip install .` instead of fighting `PYTHONPATH`.
→ [Python packaging: pyproject.toml guide](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)

**3. The Dockerfile (40 min).** Two stages. Check with
`docker build -t flyer . && docker run -p 8000:8000 flyer`, then curl `localhost:8000/health`.
→ [Multi-stage builds](https://docs.docker.com/build/building/multi-stage/) ·
[Dockerfile best practices](https://docs.docker.com/build/building/best-practices/)

If the build is slow on every code change, your layer order is wrong: `COPY pyproject.toml`
and the install must come *before* `COPY src/`.

**4. Compose, locally (30 min).** `compose.yaml` with `api` and `caddy`. Only Caddy publishes
a port: `ports: ["8080:80"]`. The `api` service gets both `build: .` and
`image: ghcr.io/<you>/flyer:${TAG:-dev}`, so the same file builds locally and pulls CI's image
by SHA. The `Caddyfile` for now:

```caddy
:80 {
    reverse_proxy api:8000
}
```

`:80` rather than a domain means plain HTTP inside the stack and no certificate attempt —
HTTPS comes from Codespaces' port forwarding. Test with `docker compose up --build` and
`curl localhost:8080/health`.
→ [Compose file reference](https://docs.docker.com/reference/compose-file/) ·
[Caddy reverse proxy quick-start](https://caddyserver.com/docs/quick-starts/reverse-proxy)

**5. Run it in a Codespace by hand, once (30 min).** Add `.devcontainer/devcontainer.json`
so every Codespace has Docker and knows about the port:

```json
{
  "image": "mcr.microsoft.com/devcontainers/python:3.12",
  "features": { "ghcr.io/devcontainers/features/docker-in-docker:2": {} },
  "forwardPorts": [8080],
  "portsAttributes": { "8080": { "label": "caddy" } }
}
```

Push it, then on GitHub: **Code → Codespaces → Create codespace on main** (2-core). In its
terminal, `docker compose up -d --build`. Open the **Ports** tab, right-click 8080 →
**Port visibility → Public**, and open `https://<codespace-name>-8080.app.github.dev/health`
from your phone. *(If a container exits instantly with `exec format error` or `not found`,
that is CRLF line endings, not a broken image — see
[step 7 of the WSL setup](#step-7--fix-line-endings-for-good-5-min).)*
**Do this manually before automating it.** If you automate first, a failure could be the
workflow, the registry auth, the compose file, the image or the port forwarding, and you will
not know which. Doing it by hand once eliminates most of those.
→ [Introduction to dev containers](https://docs.github.com/en/codespaces/setting-up-your-project-for-codespaces/adding-a-dev-container-configuration/introduction-to-dev-containers) ·
[Forwarding ports in your codespace](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace) ·
[docker-in-docker feature](https://github.com/devcontainers/features/tree/main/src/docker-in-docker)

**6. Build and push in CI (45 min).** A workflow on push to `main` with
`permissions: {contents: read, packages: write}`, using `docker/login-action` (with
`${{ secrets.GITHUB_TOKEN }}` — no PAT needed in CI) → `docker/metadata-action` →
`docker/build-push-action`. Tag with `type=sha,format=long,prefix=` so the tag is exactly
`github.sha`; the default `type=sha` produces `sha-a1b2c3d`, which will not match the `TAG` you
pass later. Check the package appears under the repo's Packages tab.
→ [build-push-action](https://github.com/docker/build-push-action) ·
[metadata-action](https://github.com/docker/metadata-action) ·
[GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

**7. The deploy-check job (45 min).** A second job with `needs: build`, on `ubuntu-latest`
(Docker and Compose are preinstalled). Log in to GHCR again, then:

```bash
export TAG=${{ github.sha }}
docker compose pull
docker compose up -d --no-build
```

`--no-build` matters: without it a missing image would silently be rebuilt from source and
the check would prove nothing about what is in the registry. Any variable compose requires —
`GEMINI_API_KEY` included — set in the job's `env:` with a dummy value; `/health` must not
need a real key.
→ [Compose variable interpolation](https://docs.docker.com/reference/compose-file/interpolation/)

**8. Verify in the deploy-check job (20 min).** After `up -d`, a retry loop through Caddy:

```bash
for i in $(seq 1 10); do
  curl -fsS http://localhost:8080/health && exit 0
  sleep 3
done
docker compose logs     # so a red run shows *why*
exit 1
```

Then deliberately break something — return a 500 from `/health` — and confirm the workflow
goes red. A check you have never seen fail is not a check.

**Running a released version**, from now on, locally or in a Codespace, is always the same:

```bash
git pull
export TAG=$(git rev-parse HEAD)     # only once that commit's workflow is green
docker compose pull
docker compose up -d --no-build
```

and rollback is the same with `export TAG=<previous green SHA>`.

#### How to actually do this — Weekend 1, hours 5–8

**9. Postgres in compose (30 min).** Add the `db` service with a **named volume** and a
`healthcheck` running `pg_isready`, and `depends_on: {db: {condition: service_healthy}}` on the
API. Verify by `docker compose down && docker compose up` twice and confirming data survives.
→ [depends_on conditions](https://docs.docker.com/reference/compose-file/services/#depends_on) ·
[postgres image docs](https://hub.docker.com/_/postgres)

**10. Models, then Alembic (60 min).** Write the SQLAlchemy models matching
[the schema](#schema), then `alembic init`, point `sqlalchemy.url` at the environment, set
`target_metadata`, and `alembic revision --autogenerate -m "initial"`. **Read the generated
file before applying it** — autogenerate misses check constraints, which is most of what makes
this schema correct. Apply with `alembic upgrade head`, then verify with `\d deal` in psql — you installed
`postgresql-client` in WSL setup step 2, or use `docker compose exec db psql -U flyer -d flyer`.
→ [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html) ·
[autogenerate](https://alembic.sqlalchemy.org/en/latest/autogenerate.html) ·
[SQLAlchemy ORM quick start](https://docs.sqlalchemy.org/en/20/orm/quickstart.html)

**11. `/health` actually checks the database (10 min).** `session.execute(text("select 1"))`.
Stop the `db` container and confirm `/health` goes red.

**12. Migrations in CI (40 min).** A workflow with a `postgres` service container that runs
`alembic upgrade head` against it. This runs on a genuinely empty database every time, which
your laptop can never be.
→ [Creating PostgreSQL service containers](https://docs.github.com/en/actions/using-containerized-services/creating-postgresql-service-containers)

**13. Migrations on deploy (30 min).** A one-shot `migrate` service in compose:
`restart: "no"`, command `alembic upgrade head`, and on the API
`depends_on: {migrate: {condition: service_completed_successfully}}`. The deploy-check job now
exercises it on an empty database every run. Verify it against a database *with data in it* by
adding a throwaway nullable column, pushing, waiting for green, then running the new SHA in
your Codespace (the release command above) and confirming the column appears without you
touching psql. Then remove it in a second migration — that round trip is the whole skill.

### Weekend 2 — The actual service (8h)

**First-timer's note:** Now you put cargo on the road. The interesting part is not the Gemini
call — that already works in `notebooks/4_gemini_extraction.ipynb` — it is everything wrapped
around it: what the API promises a caller while a slow model runs, what it stores, and what it
does when the model fails. A model call is the one part of your system guaranteed to be slow
and *allowed to fail*, and designing around that honestly is the transferable skill. The rule
of thumb for the whole weekend: the request handler does only fast, deterministic work
(validate, hash, write the file, insert a row, return a receipt); anything that talks to Gemini
happens after the response has already been sent.

- [ ] **`POST /posts` with the 202-and-poll pattern.** The handler validates content type and
      size, hashes the bytes *server-side* (never trust a hash from the client — it is the one
      thing that makes the file self-verifying, and a client-supplied one verifies nothing),
      writes the image, inserts a `post` row with status `new`, registers the background job,
      and returns 202 with the id. Nothing else. **The background function is `def`, not
      `async def`** — see the event-loop note above; this single keyword is the difference
      between a service that degrades and one that freezes.
- [ ] **Gemini extraction with `response_schema`**, prompt read from the versioned file, with
      the 503 retry loop from `run.py` folded into the client. Capture `usage_metadata` on the
      response and write `kosten_eur` and `latentie_ms` onto the `post` row *in the same
      transaction as the deals*. You cannot backfill token counts later; a call you did not
      measure is a call that is missing from Weekend 3's table forever.
- [ ] **Store each deal's bounding box**, clamped. Gemini returns `[ymin, xmin, ymax, xmax]` on
      a 0–1000 scale; write it to the four `bbox_*` columns after passing it through a
      validator that sorts reversed pairs, clamps to 0–1000, and stores NULL when the result
      has no area. Do not skip the validator because the boxes "look fine" — see
      [R14](#r14-model-supplied-coordinates-are-untrusted-input).
- [ ] **`GET /posts/{id}/image`** — `FileResponse` on the path from the post row, with a long
      `Cache-Control`. Ten lines. Resolve the path from the database, never from the URL.
- [ ] **`GET /posts/{id}`, `GET /deals`, `GET /stores`.** Return Pydantic response models, not
      ORM objects. The reason is not style: an ORM object serialises whatever attributes it
      happens to have, so adding an internal column silently publishes it, and touching a lazy
      relationship inside the serialiser fires surprise queries. An explicit response model is
      a contract that only changes when you change it.
- [ ] **Seed script for your 15 stores** — a script, checked in, idempotent (upsert on
      `instagram_handle`), not fifteen INSERTs typed into psql. When you rebuild the database
      you want one command, and the script is also the documentation of what a store record
      contains.
- [ ] **`tests/test_api.py` against the real Postgres service container** with the Gemini call
      mocked. Two separate decisions, each deliberate: a *real Postgres* because SQLite would
      accept schema and SQL that Postgres rejects, so the test would pass and production would
      not; a *mocked Gemini* because a test that spends money and depends on someone else's
      uptime cannot run on every push. Build the schema with `alembic upgrade head`, **not**
      `Base.metadata.create_all` — otherwise the migrations are the one thing never executed
      until deploy.
- [ ] **`tests/test_extract.py` marked `external`**, running the labelled screenshots against
      the real API. This is the one test that *must* hit Gemini, because what it measures is
      the model's behaviour. Keep it off the push path with `addopts = "-m 'not external'"`,
      run it nightly and whenever a prompt file changes. It is a *regression* test for prompt
      edits and, come Weekend 3, it is also your accuracy measurement — the same fixture pays
      for itself twice.

**Unbudgeted work hiding here:** you have **8** labelled examples in `data/ground_truth/`, not
15, and their JSON shape matches neither the Gemini schema nor the SQL tables. Labelling seven
more and writing the field mapping is ~2–3 hours this weekend does not currently contain. See
[R7](#r7-the-15-labelled-screenshots-are-8-and-in-a-third-schema).

#### How to actually do this — Weekend 2

**1. Response models first (30 min).** Before any endpoint, write the Pydantic models for what
comes *out*: `StoreOut`, `PostOut`, `DealOut` (with the nested bbox). Writing these first fixes
the API contract while it is still free to change, and gives the dashboard something to code
against before the endpoints exist. Set `model_config = ConfigDict(from_attributes=True)` so
they can be built from ORM rows.
→ [FastAPI response models](https://fastapi.tiangolo.com/tutorial/response-model/) ·
[Pydantic models / from_attributes](https://docs.pydantic.dev/latest/concepts/models/)

**2. `GET /stores` (20 min).** The trivial one, done first because it exercises the whole
session → query → response-model path with nothing else in the way. Once this works, every
other read endpoint is the same shape.
→ [FastAPI SQL databases](https://fastapi.tiangolo.com/tutorial/sql-databases/)

**3. `clean_bbox` and `to_basis_eenheid` (40 min).** Two pure functions, test-first, no
database and no network. `clean_bbox` gets the four cases from
[R14](#r14-model-supplied-coordinates-are-untrusted-input); `to_basis_eenheid("500g") ->
("kg", 0.5)` gets a table of the unit strings your flyers actually use. Do these before the
endpoints that need them — they are the cheapest possible place to be wrong.
→ [pytest getting started](https://docs.pytest.org/en/stable/getting-started.html) ·
[pytest parametrize](https://docs.pytest.org/en/stable/how-to/parametrize.html)

**4. The extraction function, still offline (45 min).** A plain `def extract(post_id)` that
loads the image, calls Gemini with `response_schema`, maps the result onto `deal` rows through
the two functions above, and writes cost, latency, model and prompt version onto the post.
Test it by calling it directly from a script — no API, no background task. Fold in the 503
retry loop from the old `run.py`.
→ [Gemini structured output](https://ai.google.dev/gemini-api/docs/structured-output) ·
[Gemini image understanding](https://ai.google.dev/gemini-api/docs/image-understanding)

**5. `POST /posts` (45 min).** Validate content type and size, read the bytes, hash them
server-side, write the file, insert the post, register the background task, return 202. Catch
`IntegrityError` for the duplicate case and return 200 with the existing id.
→ [FastAPI request files](https://fastapi.tiangolo.com/tutorial/request-files/) ·
[Background tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/) ·
[SQLAlchemy error handling](https://docs.sqlalchemy.org/en/20/core/exceptions.html)

**Check it is really non-blocking:** `curl` an upload and, without waiting, curl `/health` in
another terminal. If `/health` hangs until extraction finishes, your background function is
`async def` and is sitting on the event loop. This is the bug to catch here, not in production.

**6. `GET /posts/{id}` and `/image` (30 min).**
→ [FastAPI custom response / FileResponse](https://fastapi.tiangolo.com/advanced/custom-response/)

**7. `GET /deals` (40 min).** The filtering and sorting endpoint. Currently-valid by default,
`NULLS LAST` on the sort.
→ [SQLAlchemy ORDER BY / nulls_last](https://docs.sqlalchemy.org/en/20/core/sqlelement.html#sqlalchemy.sql.expression.nulls_last) ·
[FastAPI query parameters](https://fastapi.tiangolo.com/tutorial/query-params/)

**8. The API key dependency (20 min).** One `Depends` on `POST /posts`, comparing against an
environment variable with `hmac.compare_digest`.
→ [FastAPI dependencies](https://fastapi.tiangolo.com/tutorial/dependencies/) ·
[FastAPI security](https://fastapi.tiangolo.com/tutorial/security/)

**9. Tests (60 min).** `tests/test_api.py` with a fixture that runs `alembic upgrade head`
against the CI Postgres and a fixture that monkeypatches the Gemini call. Use FastAPI's
`TestClient`. Then add the Postgres service container to the CI workflow so these run on every
push.
→ [FastAPI testing](https://fastapi.tiangolo.com/tutorial/testing/) ·
[Running Alembic programmatically](https://alembic.sqlalchemy.org/en/latest/api/commands.html) ·
[pytest fixtures](https://docs.pytest.org/en/stable/how-to/fixtures.html)

**10. The seed script and the external test (40 min).** `scripts/seed_stores.py`, idempotent.
Then `tests/test_extract.py` marked `@pytest.mark.external`, with
`addopts = "-m 'not external'"` in `pyproject.toml` so it never runs by accident, plus a
scheduled workflow that runs it with `-m external`.
→ [pytest markers](https://docs.pytest.org/en/stable/example/markers.html) ·
[Scheduled workflows](https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows#schedule)

### Weekend 3 — Dashboard, measurement, post (8h)

**First-timer's note:** This weekend converts work into evidence. The dashboard is the
screenshot; the measurement table is the argument. Resist the pull to keep improving
extraction accuracy instead — an accuracy number you *measured and reported honestly*, even a
mediocre one, is worth far more to a reader than a better number you never wrote down. The
measurement is also nearly free by now: you have been logging cost and latency on every call
since Weekend 2, and the labelled fixture already exists as a test. Almost all of the three
hours is querying and writing, not building.

**Dashboard (4.5h).** Streamlit, consuming the API only — never the database directly. Three
tabs:

- [ ] **Deals** — current deals across stores, store filter, price-per-unit sorting within one
      `basis_eenheid`, nulls last. Each row links through to its source post.
- [ ] **Flyer** — pick a post; the original image renders with Gemini's boxes drawn on it,
      beside the table of what was extracted from it. Selecting a row highlights that box and
      dims the rest. This is the tab that makes an extraction *checkable*: a wrong price is
      obvious the moment you can see the cell it was read from. It is also the screenshot the
      blog post's dashboard section should lead with — "here is the model's answer, and here is
      exactly where it came from" is a much stronger image than a table of numbers.
- [ ] **System** — uploads, failures with their error text, Gemini spend to date.

**How the flyer tab works.** Fetch the bytes from `GET /posts/{id}/image` into a `PIL.Image`,
fetch the deals from `GET /posts/{id}`, then for each box scale the 0–1000 coordinates by the
image's own width and height and draw a rectangle plus a label with `PIL.ImageDraw`. Hand the
result to `st.image`. Wrap fetch-and-draw in `st.cache_data`, keyed on the post id and the
selected row — Streamlit re-runs the entire script top to bottom on every interaction, so
without caching you re-download and re-render the flyer on each click.

Three details that are each five minutes and each visible in the screenshot: draw the label
*inside* the box when the box is near the top edge, or it renders off-canvas; scale line width
with image size, or a 2px rectangle disappears on a 3000px story screenshot; and show deals
whose box came back NULL in a list beside the image rather than dropping them silently —
"extracted but not located" is information, and hiding it makes extraction look worse than it
is.

**Why 0–1000 and not pixels:** the coordinates are resolution-independent, so one stored box
draws correctly on a thumbnail and on the full image. That is why nothing needs to store the
original dimensions.

**Do not expose the system tab publicly** — it shows your spend and raw error strings. Put it
behind a password or ship it as a local-only page. See
[R11](#r11-the-system-tab-leaks-spend-and-error-strings).

**The numbers (3h).** The blog post needs at least one real measurement in it, and almost all
of the work is already done.

*Cost is free.* You are logging `kosten_eur` and latency on every extraction already. Query
the **`post`** table — not `deal`, see
[R4](#r4-kosten_eur-on-deal-is-the-wrong-grain-and-makes-the-cost-number-wrong) — divide, and
you have euros per thousand extractions from real usage rather than from a pricing page.

*Accuracy comes from the CI fixture.* Your labelled screenshots already exist as a regression
test. Report price exact-match, product recall, and hallucinated-deal count against them.

*The OCR arm is a short contrast, not a second pipeline.* You have already ruled PaddleOCR out
qualitatively, so do not build a parser and a routing layer to re-establish that. Run
PaddleOCR over the same images, put its raw output next to three of the worst cases, and
describe what breaks — price digits misread, multi-column flyer layouts collapsing,
promotional text rendered over photographs. Two hours, and three annotated failure images are
more convincing to a reader than a table row would be.

**Run PaddleOCR locally in its own virtualenv. It must never enter the Docker image** —
`paddlepaddle` plus `opencv-python` add hundreds of megabytes to an image whose whole point is
that it deploys fast.

| Method | Price exact match (n=15) | € / 1000 extractions | Latency p50 |
| --- | --- | --- | --- |
| PaddleOCR + naive parser |  | ~0 (self-hosted) |  |
| Gemini Flash-tier |  |  |  |
| Gemini Flash-tier, Batch API |  |  |  |

**Report n and call it a spot check, not a benchmark.** Fifteen examples on a three-way
comparison is a wide confidence interval, and saying so is what makes the rest of the post
credible. A reader who spots an overclaimed number stops trusting the whole piece; a reader
who sees the limitation stated up front trusts everything else in it.

#### How to actually do this — Weekend 3

**1. The API client (20 min).** One module in the dashboard package wrapping `httpx` calls to
your endpoints, each wrapped in `st.cache_data`. Everything else in the dashboard goes through
it, so the base URL and the caching policy live in one place.
→ [httpx quickstart](https://www.python-httpx.org/quickstart/) ·
[st.cache_data](https://docs.streamlit.io/develop/concepts/architecture/caching)

**2. The deals tab (60 min).** `st.dataframe` with a store filter and a `basis_eenheid`
selector. Use `column_config` to format the price columns.
→ [st.dataframe](https://docs.streamlit.io/develop/api-reference/data/st.dataframe) ·
[column configuration](https://docs.streamlit.io/develop/api-reference/data/st.column_config)

**3. The flyer tab (90 min).** Post selector → fetch image bytes → `Image.open(BytesIO(...))`
→ for each deal, scale the 0–1000 box by `img.width` / `img.height` and
`ImageDraw.rectangle` + `ImageDraw.text` → `st.image`. Then wire row selection
(`on_select="rerun"` on the dataframe) to highlight one box.
→ [Pillow ImageDraw](https://pillow.readthedocs.io/en/stable/reference/ImageDraw.html) ·
[st.image](https://docs.streamlit.io/develop/api-reference/media/st.image) ·
[dataframe row selection](https://docs.streamlit.io/develop/api-reference/data/st.dataframe)

**4. The system tab, gated (30 min).** Spend, failures, upload counts. Behind a password from
the environment, or cut it.
→ [Streamlit secrets management](https://docs.streamlit.io/develop/concepts/connections/secrets-management)

**5. Dashboard into compose (30 min).** A second Dockerfile and service, pushed to GHCR and
started by the deploy-check job like the API. Caddy routes a subpath to it — a Codespace gives
you one URL per port, and only Caddy's is forwarded, so subdomains are not available:

```caddy
:80 {
    handle /dashboard* {
        reverse_proxy dashboard:8501
    }
    handle {
        reverse_proxy api:8000
    }
}
```

Start Streamlit with `--server.baseUrlPath=dashboard` so its asset and websocket URLs match;
Caddy proxies the websocket without extra config. The API stays at the root, so `/health` and
the deploy check do not move. The dashboard reaches the API by service name over the internal
network, so its base URL is `http://api:8000`, not the Codespace URL.

**6. The numbers (3h).** Two SQL queries against `post` for cost and latency; run the external
test and count price exact-match, product recall, and hallucinated deals against the labels;
then PaddleOCR in a *separate local venv* over the same images, saving three annotated failure
screenshots.
→ [PaddleOCR quick start](https://github.com/PaddlePaddle/PaddleOCR)

**Write the post (1h).**

---

## Optional: per-product crop files

**Not part of the 24 hours.** Do this only if a weekend finishes early, or afterwards as a
follow-up. It is written up properly here so that "we decided not to" is a decision on record
rather than something forgotten.

### What they are for

Be clear-eyed about this, because the obvious justification no longer holds. Crops were
originally for *checking an extraction* — but the annotated flyer already does that, better:
you see the price in the context of the cell it was read from. A crop shown on its own is
strictly less information.

What crops actually buy you is **a thumbnail per row in the Deals tab**. That tab is
cross-store, so it cannot show a whole flyer per row, and a table of Dutch product strings —
`KIPFILET NATUREL`, `H-melk 1L` — is genuinely harder to scan than the same table with a
120px picture beside each row. That is a real improvement to the one screen you will use
before shopping, and it is the honest reason to build this.

Two secondary benefits, both real but neither sufficient on their own: crops are the natural
input to the product-normalisation work that v2 might do (matching the same product across
stores by image rather than by string), and they make better blog-post figures than a table.

### Option A — write crop files at extraction time (what "crop files" means)

One JPEG per deal on disk, written during extraction, path stored on the row.

**Work involved, and where the hours go:**

| Step | Estimate |
| --- | --- |
| Migration adding `crop_pad text` to `deal` | 15 min |
| Crop-and-save in the extraction path — loop the products, use the already-cleaned bbox, `img.crop()`, save JPEG | 30 min |
| Path layout and naming (content-addressed: `crops/<post sha256>/<deal index>.jpg`) | 15 min |
| `GET /deals/{id}/crop` endpoint — `FileResponse`, same path-from-the-row rule as the flyer image | 20 min |
| **Cleanup when a post is deleted or re-extracted** | 30 min |
| Thumbnail column in the Streamlit deals table (`st.column_config.ImageColumn`) | 30 min |
| Tests: crop written, path stored, endpoint 200 and 404, cleanup actually removes files | 30 min |

**≈ 2.5 hours if nothing surprises you; budget 3.**

The row in bold is the one people forget and the one that actually bites. `on delete cascade`
removes database rows; it does not remove files. So deleting a post orphans its crops forever,
and **re-running extraction with a new prompt orphans every crop from the old run** while the
new deals have none until you regenerate. This is exactly the derived-data staleness problem
that the [draw-in-the-dashboard](#draw-in-the-dashboard-not-at-extraction-time) decision
avoided for overlays, arriving through a different door. If you build Option A, write the
cleanup in the same sitting — deferring it is how a volume fills up six months later.

Storage itself is a non-issue: 15 flyers × ~8 products × ~40KB is about 5MB. Disk is not the
argument here; lifecycle is.

### Option B — crop on the fly, no files (cheaper, same screen)

`GET /deals/{id}/crop` opens the original flyer, crops with the stored bbox, and returns the
bytes. No column, no files, no cleanup, nothing to go stale.

| Step | Estimate |
| --- | --- |
| The endpoint (open, crop, return, with immutable cache headers) | 30 min |
| Thumbnail column in the Streamlit deals table | 30 min |
| Tests: correct crop region, 404 when the deal has no bbox | 20 min |

**≈ 1.5 hours.**

The cost is decoding the flyer once per crop request instead of once at extraction. For a phone
screenshot that is tens of milliseconds, the response is immutable so it caches at the browser,
and `st.cache_data` in the dashboard means a given thumbnail is fetched once per session
anyway. At fifteen flyers this is not a real cost.

### Which to build

**Option B, unless you have a reason for the files themselves.** It is half the time, produces
the identical dashboard, and cannot drift out of sync with the extraction that produced it.
Option A earns its extra 1.5 hours only if you want the crops as a *dataset* — durable files
you can point another process at, which is the case if the v2 normalisation work is something
you actually intend to do.

Either way the deals table gets thumbnails, which is the point.

**A note either way:** a crop is only as good as the box, and boxes are not scored (see
[Scope](#scope)). Expect some thumbnails to be off-centre or to clip a product. That is fine
for a table you are scanning — but it is a reason not to put crops in the blog post as evidence
of accuracy. The annotated flyer is the honest figure; crops are a convenience.

---

## The blog post

**Do not write "I built a grocery price tracker."** That post exists a hundred times over and
it is about the wrong thing.

Write: *shipping a small LLM extraction service with a real build-and-verify pipeline — on
GitHub's free tier.* The groceries
are the example, not the subject. Rough shape:

1. The problem in two paragraphs — local stores post deals to Instagram, aggregators only
   cover the big chains
2. **What it costs and how well it works** — the table, with n stated plainly. Lead with this.
   It is the only part a reader cannot get from a tutorial.
3. **Why OCR didn't survive contact with these images** — three annotated failures, and what
   that implies about when a VLM is worth its price
4. **The 202-and-poll pattern**, and why a slow model call should never block a request —
   including the honest note that the executor here is a threadpool, not a queue, and what
   that costs you
5. **Why `alembic upgrade head` belongs in CI** — the migration that works locally and breaks
   on a clean database
6. **Tagging images by commit SHA**, so rollback is changing one variable — and why that
   only holds if your migrations are additive. Say plainly that it runs on demand in a
   Codespace, not 24/7, and that moving it to a VPS changes a few lines in three files, not the design
7. What got cut and why: no scraping, no price history yet, no normalisation
8. **Screenshot of the annotated flyer** — the model's answer beside the pixels it read it
   from. This is the strongest single image the project produces, and it does more for the
   "how well does it work" argument than the table alone: a reader can audit one extraction
   with their own eyes in two seconds. Note in the caption that boxes are shown, not scored.
9. Link to the repo

That is the version that markets you to SMEs, because deployment discipline is what they are
actually missing, and it is short enough that you will finish it.

---

## Plan review: design rationale and known risks

**This section is the reasoning, not the work.** Everything marked **[folded in]** below has
already been applied to the [Schema](#schema) and [API](#api) sections above — you do not need
to act on it, and the DDL is not repeated here. It is kept because *why* a column exists is the
part that decays first, and because several of these findings are the interesting content in
the blog post. Everything marked **[live risk]** is something to stay aware of while building;
nothing in the plan removes it.

**The original verdict, for the record:** the shape was right and the schema was not. The
sequencing decision — deploy an empty app first — is the strongest thing in the plan and was
not touched. But three findings were *correctness* problems that would have produced a
dashboard which is quietly wrong, and one made the headline feature impossible.

| Finding | Status |
| --- | --- |
| R2 deal validity dates | **[folded in]** — `geldig_van` / `geldig_tot` on `post` |
| R3 unsortable price per unit | **[folded in]** — `basis_eenheid` |
| R4 cost at the wrong grain | **[folded in]** — provenance moved to `post` |
| R7 ground-truth mismatch | **[folded in]** — `normale_prijs`, `btw_inbegrepen`; labelling still to do |
| R8 global sha256 unique | **[folded in]** — `unique (store_id, sha256, geldig_van)` |
| R9 bounding boxes | **[folded in]** — kept, cell classification dropped |
| R10 status as free text | **[folded in]** — check constraints |
| R12 half-Dutch naming | **[folded in]** — English across the API boundary |
| R14 untrusted coordinates | **[folded in]** — `clean_bbox` at write time + DB constraints |
| R1 BackgroundTasks executor | **[live risk]** — jobs die on deploy; sweeper required |
| R5 no always-on server | **[live risk]** — Codespace idles, link is temporary, data lives in one Codespace |
| R6 migrations in production | **[live risk]** — the `migrate` service; additive migrations only |
| R11 system tab leaks | **[live risk]** — sanitise `fout`, gate the tab |
| R13 no slack in 24h | **[live risk]** — the pre-committed cut order |

Ranked below by cost of ignoring.

### R2. There is no way to know which deals are current — **blocking**

The dashboard's headline feature is "current deals across stores". Nothing in the schema
records when a deal is valid. `post.aangemaakt` is when *you uploaded*, which is not the same
thing: you upload Sunday's flyer on Friday, and last week's flyer looks identical to this
week's.

The extraction schema already produces `deal_start_date` / `deal_end_date`, and the ground
truth files already carry `valid_from` / `valid_until`. The data exists; the tables drop it.

**Fix:** `geldig_van date` and `geldig_tot date` on `post` — validity is a property of the
flyer, not of each line on it. `GET /deals` filters `geldig_tot >= current_date or geldig_tot
is null`. Nullable, because plenty of Stories state no dates — and the dashboard needs a
visible "dates unknown" state rather than silently including or excluding them.

### R3. `prijs_per_eenheid` cannot be sorted as specified — **blocking**

One `numeric(8,2)` column populated from `kg`, `stuk`, `liter` and `500g`, then sorted.
€2.75/kg chicken wings and €3.99/stuk whole chicken sort against each other as 2.75 < 3.99,
which is meaningless. The comment in the DDL — *"computed, so sorting compares fairly"* — is
the opposite of what the column does.

Two further ambiguities in the same column:

- **Sticker price or effective price?** With `actie_type = '2e_halve_prijs'` the per-unit price
  depends on buying two. Pick one, write it in the column comment, and state it on the
  dashboard.
- **It will be NULL often.** "2 voor €5" with no weight given yields no per-unit price at all.
  Sorting must put nulls last, and the dashboard must not imply those rows are the cheapest or
  the dearest.

**Fix:** add `basis_eenheid text` (`kg` | `l` | `stuk`) and make `prijs_per_eenheid` mean
"price per one `basis_eenheid`". Sort and compare only within a single `basis_eenheid`; the
dashboard gets a basis selector, not a mixed list. Normalising `500g → 0.5 kg` is a ten-line
function; it is the only "normalisation" v1 needs, and it is not the embedding work you cut.

### R4. `kosten_eur` on `deal` is the wrong grain, and makes the cost number wrong

Cost, latency, model and prompt version are properties of **one API call**, which is one
`post`. Storing them on `deal` duplicates them across every line the flyer contained, so
`select sum(kosten_eur) from deal` over-counts by the number of deals per post — typically
6–12×. Weekend 3 says "query the `deal` table, divide"; as written that produces a headline
cost number roughly an order of magnitude too high, in the blog post, in the section you told
the reader to trust most.

**Fix:** move `model`, `prompt_versie`, `kosten_eur` and a new `latentie_ms int` to `post`.
Nothing is lost — `deal → post` gives provenance by join, and that join is what `GET /deals`
does anyway.

### R1. `BackgroundTasks` is the right *contract* with the cheapest possible *executor*

The 202-and-poll API contract is correct and genuinely transferable. `BackgroundTasks` as the
thing that runs the job is not what production model serving uses, and the plan overstates it
as "exactly how". Two real consequences:

- **Jobs die with the process.** Running a new tag, or a Codespace stopping after its idle
  timeout, kills any in-flight extraction, and its `post` row stays `nieuw` forever with no retry. At one upload a
  day this is survivable; leaving it undocumented is not.
- **The async footgun.** If you write `async def extract(...)`, FastAPI runs it *on the event
  loop*, and the blocking `google-genai` call freezes the entire app for the several seconds it
  takes — including `/health`, which is what your deploy step curls. Declare the background
  function `def`, not `async def`, so FastAPI runs it in the threadpool.

**Fix:** keep `BackgroundTasks` — a queue is not worth a weekend here — and add (a) one
sentence in the README and the post naming the trade-off, and (b) a ~15-line sweeper at app
startup that marks any `nieuw` post older than 10 minutes as `mislukt` with
`fout = 'verwerking onderbroken'`. That turns an invisible stuck state into a visible failed
one, which is the same argument that justifies the `fout` column in the first place.

### R5. There is no always-on server

*(Originally "Weekend 1's four hours assume a VPS that already exists". The VPS was dropped on
2026-09-13 in favour of GitHub's free tier; this finding now records what that costs.)*

"Deploy" in this plan means two things, and GitHub covers both for free: the **deploy check**
(CI starts the released images on a fresh runner and `/health` must answer) and **running it**
(a Codespace pulls the same images by SHA and exposes Caddy on a public HTTPS link). What is
genuinely lost, and what to do about each:

- **It is only up while a Codespace is running.** It stops after the idle timeout, and the free
  quota is ~60 hours a month on a 2-core machine. Fine for building, demos and the blog-post
  screenshots; not a service anyone can rely on. Say so in the README and the post.
- **The URL is not yours.** It is `<codespace-name>-8080.app.github.dev`, it changes if you
  create a new Codespace, and a Public port is reachable by anyone who has the link. Keep the
  API key on write endpoints, keep the system tab gated (R11), and set the port back to Private
  when you are not demoing.
- **The data lives in one Codespace.** Postgres's volume and the uploaded images sit on that
  Codespace's disk. Stopping keeps them; *deleting* the Codespace — including automatic
  deletion after the retention period — loses them. Before deleting, or once a weekend,
  `docker compose exec db pg_dump -U flyer flyer > backup.sql` and copy it (and the upload
  volume) out. The ground-truth fixtures are in git, so re-uploading the 15 flyers is the
  worst case, not a disaster.
- **No real TLS or DNS practice.** GitHub terminates HTTPS, so you never configure a
  certificate. That is the part of a VPS deploy this plan no longer teaches.
- **GHCR pull auth still matters.** A private image needs `docker login ghcr.io` in each place
  that pulls — in CI via `GITHUB_TOKEN`, locally via `gh auth token`, in a Codespace via the
  `GHCR_PAT` secret. Missing it fails on `pull` in a way that looks like a compose problem.
- **`up -d` without `pull`.** Unchanged: `docker compose up -d` will happily keep running the
  old image if the tag resolves locally. Always `pull` first, and `--no-build`.

**Moving to a VPS later** is additive, because the unit of deployment is already
`compose.yaml` + an image tag: rent a box and install Docker, point a DNS A record at it, change
the Caddyfile's `:80` to your domain and publish `80:80` and `443:443`, and add one job after
the deploy check that SSHes in (`appleboy/ssh-action`) to run the same release command. Nothing
in the application, the images or the compose services changes.

### R6. Nobody runs `alembic upgrade head` in production

CI runs migrations against a service container — good, and rightly called out as valuable. But
the deploy step is `pull && up -d`, and nothing applies migrations to the real database. The
first deploy after a schema change starts an API against a stale database.

**Fix:** a one-shot `migrate` service in compose running `alembic upgrade head` with
`restart: "no"`, and `api.depends_on.migrate.condition: service_completed_successfully`. This
is only safe because you run one replica; note that in the post, since it is exactly the kind
of caveat that shows you know why the real answer is harder.

While there: the rollback claim in blog point 6 — *"rollback is editing one line in compose"* —
is only true for the image. Rolling the image back does not roll a migration back. The honest
version, and the more useful lesson, is: **keep migrations additive** (add nullable columns,
never rename or drop in the same release) so the previous image still runs against the new
schema.

### R7. The "15 labelled screenshots" are 8, and in a third schema

`data/ground_truth/` holds **8** JSON files against 28 images in `data/raw/`. Two consequences:

- Seven more need labelling, unbudgeted (~2h).
- The ground-truth shape is a **third** schema, distinct from both the Gemini `FlyerExtraction`
  and the SQL tables: it uses `name` / `price` / `unit` (not `product_name` / `price` /
  `unit_of_measurement`), `price` is a float where the extraction returns a string, and it
  carries `regular_price`, `vat` and `sale_type`, which nothing downstream has a home for.
  Scoring needs an explicit mapping layer, and every mismatch in that layer shows up as a false
  extraction error.

Also, **`data/` is entirely gitignored**, so CI cannot see the fixtures at all. The `external`
test will pass locally and find zero cases on the runner.

**Fix:** commit the evaluation set — `tests/fixtures/flyers/*.jpg` plus `*.json` — with a
`!tests/fixtures/` carve-out in `.gitignore`. Small JPEGs in git are fine, and it makes the repo
reproducible for a reader, which is a stated goal. Write the mapping as one function with its
own unit test, so a scoring bug stays distinguishable from an extraction bug.

Two ground-truth fields are worth rescuing rather than dropping:

- **`regular_price`** — flyers frequently print the crossed-out old price. That gives a real
  discount percentage *without any price history*, which is the one thing the scope correctly
  says you cannot do yet. A `normale_prijs numeric(8,2)` column is nearly free and buys back the
  project's most interesting cut feature.
- **`vat`** — some local stores print ex-BTW prices. Comparing an ex-BTW price against an
  incl-BTW one across stores is a 21% error in your headline sort. Store `btw_inbegrepen
  boolean` and show it.

### R8. `sha256 unique` globally is stricter than "re-upload is a no-op"

Two behaviours are conflated. Re-uploading the *same file twice* should be idempotent —
correct. But a global unique constraint also means:

- The same flyer image cannot be attributed to two stores (rare, but a hard 500 when it
  happens).
- **A store reposting an identical flyer for a new week is rejected**, so the new validity
  window can never be recorded. Given R2, that is the same bug twice.

Also unspecified: what `POST /posts` *returns* on a duplicate. A unique violation surfaces as an
`IntegrityError` → 500 unless you handle it.

**Fix:** `unique (store_id, sha256, geldig_van)`, and on conflict return `200 OK` with the
existing job id and a `duplicate: true` field — not a 500, and not a fresh extraction. Catch the
`IntegrityError` explicitly; do not rely on check-then-insert, which races.

### R9. Bounding boxes are kept for display only — and that has a price

*Revised: an earlier version of this review said to cut boxes entirely. The annotated flyer
needs them, so they stay. What follows is what keeping them actually costs, so the decision is
made with open eyes rather than by default.*

`schemas.Product` already has `bounding_box`, and `prompts/flyer_extraction/v2.txt` already
asks for 0–1000 coordinates, so the extraction side is largely done. The costs are real but
acceptable:

- **Output tokens.** Four integers per product, on every call, in the cost number you are
  publishing. On a flyer with ten products that is meaningful relative to the rest of the
  payload.
- **A failure mode.** The model can return a malformed box (see
  [R14](#r14-model-supplied-coordinates-are-untrusted-input)). Every one needs handling.
- **Prompt surface.** v2 spends roughly a third of its instructions on grid-cell classification
  and coordinates, which is a third of the prompt to hold in your head when accuracy shifts.

**Fix — keep boxes, drop the cell classification.** Write `prompts/flyer_extraction/v3.txt`
that asks for a box per *product* and deletes the "classify every cell as photo/not-photo,
report non-products with nulls" machinery. Nothing downstream consumes `is_product_photo`: the
service inserts a `deal` row per product and ignores the rest, so the model is being paid to
emit rows you throw away. Drop `is_product_photo` from `Product`, keep `bounding_box`.

Then turn the cost into evidence. You now have three prompts on disk that differ in exactly
one dimension each, which makes a genuinely interesting table for the post:

| Prompt | Boxes | Cell classification | € / 1000 | Price exact match |
| --- | --- | --- | --- | --- |
| v2 | yes | yes | | |
| v3 | yes | no | | |
| v4 (optional) | no | no | | |

That answers "what does the annotated-flyer feature actually cost me per extraction?" with a
measurement instead of a guess — and if v4 turns out much cheaper at equal accuracy, you have a
real decision to write about rather than a preference to defend.

### R14. Model-supplied coordinates are untrusted input

Now that boxes are drawn rather than discarded, a bug class comes back that the previous
(cancelled) plan devoted an entire task to, and it is worth restating because the failure is
silent.

Gemini returns `[ymin, xmin, ymax, xmax]` on a 0–1000 scale. As *model output*, it can and does
come back reversed (`ymax < ymin`), out of range (negative, or above 1000), or describing a box
with zero area. None of these raise anything. Pillow's `crop` pads out-of-bounds regions with
black instead of failing, and `ImageDraw.rectangle` with a reversed pair either draws nothing or
throws deep inside the library with a message that does not mention your data. So a bad box
becomes a flyer that renders slightly wrong, or a blank product, with no error anywhere and
nothing in the logs.

**Fix:** one small pure function, with unit tests, that every consumer goes through:

```python
def clean_bbox(raw: list[int] | None) -> tuple[int, int, int, int] | None:
    """Sort reversed pairs, clamp to 0-1000, return None if there is no area."""
```

Test it against the four cases that actually occur: reversed pairs, out-of-range values, zero
area, and `None`. Run it **at write time**, so the database only ever contains boxes that are
valid by construction and the dashboard needs no defensive code at all. Storing raw model
output and cleaning it on every read means the same bug can reappear in each new consumer.

This is the one piece of the deleted run-artifacts plan worth carrying forward, and it is why
`viz.py` moves out of the delete list in
[Repo cleanup](#repo-cleanup-what-to-delete-change-keep).

### R10. Status as free text

`status text not null default 'nieuw'` accepts `'verwerked'`, and that row then vanishes from
every dashboard filter with no error anywhere. One line prevents it:
`check (status in ('nieuw','verwerkt','mislukt'))`. Same for `basis_eenheid` and `actie_type`.

### R11. The system tab leaks spend and error strings

If Streamlit is publicly reachable — and it must be, for the dashboard to be a link in the blog
post — then the system tab publishes your Gemini spend and raw provider error strings. Provider
errors can contain request URLs; if a key ever lands in one, the `fout` column publishes it.

**Fix:** sanitise and truncate before writing `fout` (store `type(e).__name__` plus a trimmed
message, and strip anything matching a key pattern), and gate the system tab behind a password
read from the environment. If that costs more than twenty minutes, cut the system tab — it is
the most droppable item in the plan.

### R12. Naming is half-Dutch, and the API contract is the half that matters

Tables are English (`store`, `post`, `deal`), columns are Dutch (`naam`, `prijs`, `aangemaakt`),
enum values are Dutch (`nieuw` / `verwerkt` / `mislukt`). Internally this is taste and not worth
a refactor. But `status`, the sort keys and the JSON field names are in the **public API and in
the blog post**, whose audience is international and which is the actual deliverable.

**Fix (cheap, do it now):** English for anything crossing the API boundary — status values
`new` / `processed` / `failed`, `sort=price_per_unit`. Dutch stays fine for store-facing content
(`buurt`) and for internal column names if you prefer it. Decide once, before the first
migration, because renaming a column later is exactly the non-additive migration R6 tells you to
avoid.

### R13. The 24-hour estimate has no slack — name the cut line now

Every hour is allocated, and Weekend 1 is the one most likely to overrun (first build-and-verify
pipeline, GHCR auth in three places, Codespaces, and now the migrate service). Deciding what to drop *while* overrunning is how a
three-weekend project becomes a four-month one.

**Pre-committed cut order**, first to go at the top:

1. The system tab (R11) — the dashboard works without it
2. **Row-to-box highlighting on the flyer tab** — draw all boxes at once and skip the
   selection wiring. The flyer view keeps almost all of its value; the interactivity is the
   half-hour you can give back. Cut the *tab* only if you must, and only after this.
3. The Batch API row in the cost table — a nice-to-have third data point
4. `GET /stores` as an endpoint — hardcode the store list in the dashboard
5. **Never cut:** the build-and-verify pipeline (including the deploy-check job),
   `alembic upgrade head` in CI, or the measurement table.
   Those three are the entire point of the project.

The annotated flyer adds roughly 1.5 hours across Weekends 2 and 3 (box storage and the
validator, the image endpoint, the draw-and-cache code). Weekend 3 has the most slack of the
three, which is why it lands there — but it does make R13 tighter, not looser.

[Per-product crops](#optional-per-product-crop-files) are deliberately *outside* this list
rather than at the bottom of it. Something on a cut list is in the plan until you remove it,
which means it competes for hours and generates guilt when it slips. Crops are not in the plan
at all; they are a thing you may choose to add once the plan is done. That distinction is the
difference between a scoped project and one that quietly grows a fourth weekend.

### What is right and should not be second-guessed

- **Deploy an empty app first.** The single best decision in the plan.
- **Five endpoints.** Small enough to finish, large enough to contain the patterns.
- **Cutting scraping, price history and normalisation.** All three are correctly identified as
  things you cannot honestly do in three weekends.
- **Stating n=15 as a spot check.** This is the credibility of the whole post.
- **Streamlit talking to the API, not the database.** Keeps the API honest, and forces you to
  notice a missing endpoint.
- **Refusing to build the OCR arm as a real pipeline.** Three annotated failures genuinely do
  beat a table row.

---

## Implementation notes that did not fit anywhere else

Three things that are each ten minutes and each prevent a bad afternoon:

- The background extraction function is `def`, never `async def` — see
  [the event loop note](#new-to-this-read-this-first) and
  [R1](#r1-backgroundtasks-is-the-right-contract-with-the-cheapest-possible-executor).
- `to_basis_eenheid("500g") -> ("kg", 0.5)` is one pure function with unit tests. It is the
  only normalisation in v1, and it is where the price sort's correctness lives.
- Tests build their schema with `alembic upgrade head`, so the migration is itself under test.

*(The schema and API that this review produced are no longer repeated here — they are the
[Schema](#schema) and [API](#api) sections above, which are the versions to build.)*

---

## Learning links

**This is the index.** Every link here also appears inline at the step that needs it — in
[Schema](#schema), [API](#api), and each weekend's *How to actually do this* — which is where
you will actually want it. Use this section to find something you half-remember, or to read
ahead of a weekend.

Page titles are given alongside URLs so a moved doc stays findable.

**The async job pattern (Weekend 2's centrepiece)**

- FastAPI, *Background Tasks* — https://fastapi.tiangolo.com/tutorial/background-tasks/
- MDN, *202 Accepted* — https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/202
- Microsoft, *Asynchronous Request-Reply pattern* — https://learn.microsoft.com/en-us/azure/architecture/patterns/async-request-reply
- Google API Improvement Proposals, *AIP-151: Long-running operations* — https://google.aip.dev/151
  (the polling contract formalised — useful for naming your fields)

**FastAPI**

- *Request Files* (multipart uploads) — https://fastapi.tiangolo.com/tutorial/request-files/
- *Dependencies* (the API-key dependency) — https://fastapi.tiangolo.com/tutorial/dependencies/
- *Security* — https://fastapi.tiangolo.com/tutorial/security/
- *Handling Errors* (your one error envelope) — https://fastapi.tiangolo.com/tutorial/handling-errors/
- *SQL (Relational) Databases* — https://fastapi.tiangolo.com/tutorial/sql-databases/
- *Bigger Applications* (routers, for when `main.py` gets long) — https://fastapi.tiangolo.com/tutorial/bigger-applications/
- *Testing* — https://fastapi.tiangolo.com/tutorial/testing/

**SQLAlchemy 2.0 and Pydantic v2**

- SQLAlchemy 2.0, *ORM Quick Start* — https://docs.sqlalchemy.org/en/20/orm/quickstart.html
- SQLAlchemy, *2.0 Migration guide* (for when you hit 1.x-era tutorials) — https://docs.sqlalchemy.org/en/20/changelog/migration_20.html
- Pydantic, *Models* — incl. `from_attributes` for ORM → response models — https://docs.pydantic.dev/latest/concepts/models/
- psycopg 3 — https://www.psycopg.org/psycopg3/docs/
- PostgreSQL, *Numeric Types* (why `numeric`, never `float`, for money) — https://www.postgresql.org/docs/current/datatype-numeric.html

**Alembic**

- *Tutorial* — https://alembic.sqlalchemy.org/en/latest/tutorial.html
- *Auto Generating Migrations* — https://alembic.sqlalchemy.org/en/latest/autogenerate.html
- *Cookbook* — https://alembic.sqlalchemy.org/en/latest/cookbook.html

**Gemini**

- *Structured output* (`response_schema`) — https://ai.google.dev/gemini-api/docs/structured-output
- *Image understanding* — https://ai.google.dev/gemini-api/docs/image-understanding
- *Batch mode* (the third row of your cost table) — https://ai.google.dev/gemini-api/docs/batch-mode
- *Pricing* — https://ai.google.dev/gemini-api/docs/pricing
- Token counts arrive on `response.usage_metadata`; that is what `kosten_eur` and the whole cost
  table are computed from. Log it on every call from day one — you cannot backfill it.

**Docker and Compose**

- *Multi-stage builds* — https://docs.docker.com/build/building/multi-stage/
- *Building best practices* (non-root user, layer caching) — https://docs.docker.com/build/building/best-practices/
- *Compose file reference* — https://docs.docker.com/reference/compose-file/
- *`depends_on` conditions* (`service_healthy`, `service_completed_successfully`) — https://docs.docker.com/reference/compose-file/services/#depends_on
- Caddy, *Reverse proxy quick-start* — https://caddyserver.com/docs/quick-starts/reverse-proxy
- Caddy on Docker Hub — https://hub.docker.com/_/caddy

**CI/CD**

- GitHub Actions, *About service containers* — https://docs.github.com/en/actions/using-containerized-services/about-service-containers
- GitHub Actions, *Creating PostgreSQL service containers* — https://docs.github.com/en/actions/using-containerized-services/creating-postgresql-service-containers
- *Working with the Container registry* (GHCR) — https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry
- `docker/build-push-action` — https://github.com/docker/build-push-action
- `docker/metadata-action` (SHA tagging, done properly) — https://github.com/docker/metadata-action
- *Using secrets in GitHub Actions* — https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions
- *About billing for GitHub Actions* (free minutes) — https://docs.github.com/en/billing/managing-billing-for-github-actions/about-billing-for-github-actions
- `appleboy/ssh-action` (only if you later move to a VPS — see R5) — https://github.com/appleboy/ssh-action

**Codespaces (hosting)**

- *Introduction to dev containers* — https://docs.github.com/en/codespaces/setting-up-your-project-for-codespaces/adding-a-dev-container-configuration/introduction-to-dev-containers
- *Forwarding ports in your codespace* (Public visibility, the `app.github.dev` URL) — https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace
- *Managing your account-specific secrets for GitHub Codespaces* — https://docs.github.com/en/codespaces/managing-your-codespaces/managing-your-account-specific-secrets-for-github-codespaces
- *About billing for GitHub Codespaces* (free quota, spending limit) — https://docs.github.com/en/billing/managing-billing-for-github-codespaces/about-billing-for-github-codespaces
- Dev container feature *docker-in-docker* — https://github.com/devcontainers/features/tree/main/src/docker-in-docker

**Tooling and tests**

- Ruff — https://docs.astral.sh/ruff/
- mypy — https://mypy.readthedocs.io/en/stable/
- uv (fast installs; makes the Docker build noticeably quicker) — https://docs.astral.sh/uv/
- pytest, *Working with custom markers* (the `external` marker) — https://docs.pytest.org/en/stable/example/markers.html

**Dashboard**

- Streamlit docs — https://docs.streamlit.io/
- Streamlit, *Caching* (`st.cache_data` on the API calls) — https://docs.streamlit.io/develop/concepts/architecture/caching
- Streamlit, *`st.image`* (accepts a PIL image directly) — https://docs.streamlit.io/develop/api-reference/media/st.image
- Streamlit, *`st.dataframe` selections* (the row-click that highlights a box) — https://docs.streamlit.io/develop/api-reference/data/st.dataframe

**Drawing the annotated flyer**

- Pillow, *`ImageDraw`* — rectangles and text — https://pillow.readthedocs.io/en/stable/reference/ImageDraw.html
- Pillow, *`Image`* (`open`, `size`, `convert`) — https://pillow.readthedocs.io/en/stable/reference/Image.html
- FastAPI, *Custom Response — `FileResponse`* (serving the image bytes) — https://fastapi.tiangolo.com/advanced/custom-response/
- Gemini, *Image understanding — object detection* (the 0–1000 `[ymin, xmin, ymax, xmax]` convention, which is Gemini-specific and not a general standard) — https://ai.google.dev/gemini-api/docs/image-understanding

**Background reading worth the hour**

- *The Twelve-Factor App*, especially III Config and X Dev/prod parity — https://12factor.net/
- PaddleOCR — https://github.com/PaddlePaddle/PaddleOCR

---

## Repo cleanup: what to delete, change, keep

The repo currently holds an experiment workspace for a much larger product. Most of it is now
dead. Do this cleanup **in its own commit before Weekend 1**, so the first deploy is built from
a repo that matches the plan.

### Delete

| Path | Why |
| --- | --- |
| `src/extraction/paths.py` | The entire run-directory layout — `run_id`, `manifest.json`, `crops/`, `overlays/`, `index.jsonl`, `promoted.json`. Superseded by Postgres. This is the most recent commit's work; deleting it is the correct call, not a sunk cost to defend. |
| `tests/test_paths.py` | Tests for the above. |
| `src/eval/compare.py` | A 5-line stub that does not even import `Path` — it is broken. The eval becomes `tests/test_extract.py`. |
| `src/extraction/run.py` | A `#%%`-cell scratch script with a hardcoded image path. Its two useful parts — prompt formatting and the 503 retry loop — move into the service. |
| `notebooks/2_object_det_yolo.ipynb` | YOLO object detection. Out of scope. |
| `notebooks/3_object_det_florence.ipynb` | Florence object detection. Out of scope. |
| `runs/` (the empty directory) | Nothing writes to it any more. |
| `.pytest_cache/` in the working tree | Already gitignored; just clutter. |

`notebooks/1_basics_and_order.ipynb` is a judgment call. If it is genuinely exploratory scratch,
delete it too — "a repo someone can read in ten minutes" is a stated goal.

### Change

| Path | Change |
| --- | --- |
| `README.md` | **Rewrite completely.** It currently promises alerts, price history, normalisation, an Instagram scraper and an 11-step plan — every one of which is now explicitly out of scope. It is the front door for the blog post; a README describing a product you did not build undoes exactly the credibility the n=15 honesty was meant to buy. New README: what it is, how to run a released version (locally or in a Codespace, and that it is on-demand rather than always up), the cost/accuracy table, `docker compose up`, and the cut list. |
| `requirements.txt` | **Split three ways.** `requirements.txt` (runtime: `fastapi`, `uvicorn[standard]`, `sqlalchemy>=2`, `alembic`, `psycopg[binary]`, `python-multipart`, `pydantic>=2`, `google-genai`, `python-dotenv`, `Pillow`). `requirements-dev.txt` (`pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy`, `ipykernel`). `requirements-ocr.txt` (`paddlepaddle`, `paddleocr`, `opencv-python`) — Weekend 3 only, local venv only, **never in the Docker image** (they install cleanly in WSL, which they do not on native Windows). Drop `black`, `pylint` and `isort` entirely: CI runs ruff, which replaces all three. `streamlit`, `pandas` and `requests`/`httpx` belong to the dashboard image, not the API image — and so does the box *drawing*. `Pillow` is needed in both: the API opens uploads to validate them, the dashboard draws on them. |
| `tests/conftest.py` | The `sys.path.insert` hack goes away. Add a `pyproject.toml` with a real package (`src/flyer/…`, `pip install -e .`) — you need a proper package for the Docker build regardless, so this is not extra work. Imports become `from flyer.extraction import client`, and the bare `from schemas import FlyerExtraction` inside `client.py` stops being a landmine. |
| `pytest.ini` | Fold into `pyproject.toml` under `[tool.pytest.ini_options]`, and register the marker: `markers = ["external: hits the real Gemini API"]` with `addopts = "-m 'not external'"`, so the paid tests never run by accident. |
| `.gitignore` | Add `!tests/fixtures/` so the evaluation images and labels are committed (R7). Drop the now-pointless `runs/` entry once the directory is gone. Keep `data/` ignored. `.env` is already ignored — confirmed, leave it. |
| `src/extraction/client.py` | Keep; move into the package. `GEMINI_MODEL` should be a required env var, not a default string in code, so the deployed model is visible in compose. Fold in the 503 retry loop from `run.py`. Return `usage_metadata` alongside the parsed result — the cost table depends on capturing it from the very first call. |
| `src/extraction/schemas.py` | Keep `FlyerExtraction` and `ProductCategory`. **Keep `bounding_box`** — the annotated flyer needs it — but drop `is_product_photo`, which nothing consumes (R9). Note that `price` is typed `str` while the ground truth uses a float — decide now, and prefer parsing to `Decimal` at the service boundary so the database never sees a string. The 22-value `ProductCategory` enum is defensible (local stores really do sell garden furniture) but every value is tokens on every call; trim it if the cost number matters. |
| `prompts/flyer_extraction/` | Add `v3.txt`: **keep** the bounding box, drop the grid-cell classification, and add an explicit instruction to return the crossed-out regular price and whether prices are BTW-inclusive (R7, R9). Keep `v1.txt` and `v2.txt` — `prompt_versie` exists precisely so old runs stay interpretable, and v2-vs-v3 is a row in the cost table. |
| `data/ground_truth/` + `data/test/` | Promote to `tests/fixtures/flyers/` and commit them (R7). Label 7 more to reach 15. Write the ground-truth ↔ extraction field mapping as one tested function. |
| `src/extraction/helper_functions.py` | Keep `load_prompt`; move into the package and rename the module to say what it does (`prompts.py`). "helper_functions" is where dead code goes to hide. |
| `src/extraction/viz.py` | **Keep — it was on the delete list before the annotated flyer was in scope.** Split it in two. The coordinate maths (`denormalize_bbox`, plus a new `clean_bbox` per R14) is pure, testable, and belongs in the shared package — the API calls `clean_bbox` at write time. The *drawing* moves to the dashboard package and is rewritten in `PIL.ImageDraw` instead of matplotlib: `st.image` takes a PIL image directly, and matplotlib in a Streamlit loop means a figure to close on every re-run or you leak memory until the container dies. **Keep `crop_product`** — it is the whole implementation of the [optional crop feature](#optional-per-product-crop-files), needs only `clean_bbox` in front of it, and is six lines. |

### Add

- **`.gitattributes`** — `* text=auto eol=lf` plus explicit LF for `*.sh`, `*.yaml`,
  `Dockerfile*` and `Caddyfile`. **Add this first, before anything else**: `core.autocrlf` is
  currently `true` in this repo, so every file you create from now on is a CRLF file waiting to
  break a Linux container. See [WSL setup step 7](#step-7--fix-line-endings-for-good-5-min).
- `pyproject.toml` — package metadata plus ruff, mypy and pytest config
- `Dockerfile` (multi-stage, non-root) and `Dockerfile.dashboard`
- `compose.yaml` — `caddy`, `api`, `migrate`, `db`, `dashboard`; only Caddy publishes a port
  (`8080:80`); images named `ghcr.io/<you>/…:${TAG:-dev}`
- `Caddyfile` — `:80`, `/dashboard*` to Streamlit, everything else to the API
- `.devcontainer/devcontainer.json` — Python image, docker-in-docker feature, port 8080 forwarded
- `alembic/` with one initial migration matching the amended schema
- `.github/workflows/ci.yml` — ruff, mypy, pytest, `alembic upgrade head` against a Postgres
  service container
- `.github/workflows/deploy.yml` — build, push to GHCR by full SHA, then a deploy-check job on
  the runner: pull, `up -d --no-build`, curl `/health` through Caddy, dump logs on failure
- `.github/workflows/nightly-eval.yml` — the `external`-marked test, on a schedule and on
  `workflow_dispatch`
- `.env.example` — every variable named, no values. Config is the single thing most likely to
  break the first deploy.
- `scripts/seed_stores.py` — your 15 Den Haag stores

### Keep as-is

`data/raw/` (gitignored, your working image set), `prompts/flyer_extraction/v1.txt` and `v2.txt`,
and `notebooks/0_exp_main.ipynb` plus `notebooks/4_gemini_extraction.ipynb` — the latter is where
the working Gemini call came from and is worth keeping as the record of how the prompt was
arrived at.

---

## Definition of done

- [ ] A push to `main` builds and pushes the images by SHA and runs the deploy check with no
      manual steps, and a failing `/health` fails the workflow
- [ ] In a Codespace, the release command for a green SHA serves
      `https://<codespace-name>-8080.app.github.dev/health` with 200, reporting the database as
      reachable, and `/dashboard` loads over the same link
- [ ] CI is green: ruff, mypy, pytest, `alembic upgrade head` on a clean database
- [ ] 15 flyers uploaded through the API; the dashboard shows current deals per store, sorted
      within one `basis_eenheid`, nulls last
- [ ] The flyer tab renders any post's original image with Gemini's boxes drawn on it, beside
      the deals extracted from it, with un-located deals listed rather than hidden
- [ ] `clean_bbox` has unit tests covering reversed, out-of-range, zero-area and null input,
      and no unclean box can reach the database
- [ ] *(optional)* Crop thumbnails in the deals table — and if Option A was built, deleting a
      post removes its crop files
- [ ] The cost/accuracy table has real numbers in every cell, with n stated
- [ ] Three annotated PaddleOCR failure images exist
- [ ] The README describes what was actually built, including the cut list
- [ ] The post is written
