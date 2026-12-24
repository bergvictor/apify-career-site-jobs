# Career Site & ATS Jobs Scraper API: Workday, Greenhouse, Lever, Ashby & 15 More (n8n / MCP)

[![Watch 45s Live Demo on YouTube](https://img.youtube.com/vi/L7b25dU_qEM/maxresdefault.jpg)](https://youtu.be/L7b25dU_qEM)
> **Watch the live walkthrough:** [Scrape 19 ATS Job Boards Automatically (Workday, Greenhouse, Ashby | $2/1k n8n + MCP Demo)](https://youtu.be/L7b25dU_qEM)

**Every open job from company career sites, as clean data, for `$2.00` per 1,000 jobs on Free (down to `$1.40` per 1,000 on Gold — up to 30% off).** Paste a job-board link or simply a company's careers page. The Actor reads the jobs from the company's applicant tracking system (ATS) and returns one normalized record per job: title, company, department, location with ISO country, remote / hybrid / on-site, employment type, seniority, dates, salary where published, and the full description.

> **Try it free in your browser (zero signup):** [ATS Career-Page Job Board Checker](https://vimplement-tools.pages.dev/ats-job-checker/) — inspect live Greenhouse, Lever, Ashby & SmartRecruiters boards instantly. Building a custom Python scraper? Read the [ATS Job Board Scraper Python Guide (Greenhouse, Lever & Ashby APIs)](https://vimplement-tools.pages.dev/guides/ats-job-board-scraper-greenhouse-lever-ashby-python/) or compare stacks in the [B2B Lead Enrichment & RAG API Suite ($1–$4/1k vs Clay & Apollo)](https://vimplement-tools.pages.dev/b2b-lead-enrichment-rag-api/).

### Quickstart: Connect to Claude Code / Cursor (MCP) in 10 Seconds

```bash
# Apify MCP (all 19 ATS + scheduled monitoring):
claude mcp add --transport http vimplement-jobs "https://mcp.apify.com/?actors=vimplement/career-site-jobs" --header "Authorization: Bearer YOUR_APIFY_TOKEN"

# Zero-Auth Remote MCP (15 live tools incl. ats_career_jobs, 0 API keys):
claude mcp add --transport http vimplement-remote "https://vimplement-tools.pages.dev/api/mcp"
```

Prefer a self-hosted local server for Greenhouse, Lever, Ashby, SmartRecruiters, and Recruitee? Use the [Standalone MIT ATS Jobs MCP Server](https://github.com/bergvictor/ats-jobs-mcp-server).

| Solution | Cost Model | Proxies / Browser | Built-in Dedup Alerts |
|---|---|---|---|
| **vimplement/career-site-jobs** | **`$2.00 / 1,000 jobs`** Free (**`$1.40/1k`** Gold — up to 30% off; `$0.00005` start, `$5/mo` free tier, filtered jobs free) | Zero proxies, plain HTTP (`<5s` demo) | Yes (`onlyNewJobs` + `monitoringId`) |
| **Clay / Apollo** | `$59–$800 / mo` fixed seats & credit lock-in | Proprietary / limited ATS coverage | Paid plan tiers |
| **Headless job scrapers** | `$20–$50 / 1,000` + residential proxy burn | Fragile DOM + anti-bot blocks | DIY database required |

### Zero-Auth Remote MCP, x402 Pay-Per-Call & Done-For-You Automation

- **Zero-Auth Remote MCP (`15` live tools, `0` API keys):** Connect Claude Code, Cursor, or any MCP agent directly to [`https://vimplement-tools.pages.dev/api/mcp`](https://vimplement-tools.pages.dev/api/mcp) (includes live `ats_career_jobs` preview + 14 SEC, FDA, CISA, SAM.gov, EU TED & Brreg tools) — or grab 1-click configs at [vimplement-tools.pages.dev/mcp-server/](https://vimplement-tools.pages.dev/mcp-server/).
- **`x402` Base Mainnet USDC Pay-Per-Call (`$0.005–$0.01`, zero signup):** Call live ATS jobs directly at [`/api/x402/jobs`](https://vimplement-tools.pages.dev/api/x402/jobs) (`$0.005/call` for up to 100 jobs, zero API keys) or inspect all 15 endpoints at [vimplement-tools.pages.dev/x402/](https://vimplement-tools.pages.dev/x402/) and [OpenAPI 3.0.3 spec (`/api/x402/openapi.json`)](https://vimplement-tools.pages.dev/api/x402/openapi.json).
- **Done-For-You 48-Hour n8n / Slack / CRM Automation Packages (`$499–$1,499`):** Ship daily hiring-signal alerts, missed-call CRM capture, invoice/EHF nudges, or tender routers in 48 hours to 4 days with full ownership and `$0` retainer at [vimplement-tools.pages.dev/automation-packages/](https://vimplement-tools.pages.dev/automation-packages/) — or start with [22 free MIT n8n workflows](https://vimplement-tools.pages.dev/n8n-templates/) / the lightweight [`$299` async single-Actor hiring-signals setup](https://vimplement-tools.pages.dev/dfy-setup/?preset=b2b).

**19 ATS:** Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable, Personio, BambooHR, Breezy HR, Pinpoint, Rippling, JazzHR, Gem, and the Nordic Teamtailor, EasyCruit, Jobylon, Varbi and ReachMee.

**Built for**

- **Recruiters and sourcers** who watch a list of companies and want only the new openings each morning.
- **Job boards and aggregators** that fill a niche board (remote, data, Nordic tech, academia) straight from the source.
- **Lead generation and sales teams** looking for hiring signals, such as who is hiring data engineers in Oslo this month.
- **Labour-market analysts and researchers** comparing hiring by role, seniority, location, salary and remote policy in one schema.
- **AI agents** that need live job data: the Actor works as a tool through the [Apify MCP server](#use-it-from-an-ai-agent-mcp).

**Why this Actor**

- **No board URL needed.** Paste a company's careers page or website; the Actor finds the job board behind it.
- **One schema for 19 ATS**, so jobs from Workday and Teamtailor land in the same columns.
- **Pay only for matching jobs.** Title, location, remote, date and per-company filters run before anything is saved or charged.
- **Monitoring built in.** Schedule it and get only jobs you have not received before.
- **Fast and polite.** Plain HTTP against public job-board endpoints: no browser, no proxies, no login. Retries with backoff, at most 3 parallel requests per host, and one failing company never fails the run.
- **Privacy by default.** No recruiter or contact fields in the output, and e-mail addresses and phone numbers inside descriptions are removed.

## Supported applicant tracking systems

| ATS | Paste a URL like | Notes |
|---|---|---|
| **Greenhouse** | `https://boards.greenhouse.io/figma`, `https://job-boards.eu.greenhouse.io/jetbrains` | Salary ranges (pay transparency). US and EU boards. |
| **Lever** | `https://jobs.lever.co/spotify`, `https://jobs.eu.lever.co/lever` | Salary ranges. The EU instance is detected automatically. |
| **Ashby** | `https://jobs.ashbyhq.com/linear` | Compensation ranges and summary. |
| **Workday** | `https://adobe.wd5.myworkdayjobs.com/external_experienced` | The largest enterprise ATS. Newest jobs first. One extra request per job. |
| **SmartRecruiters** | `https://careers.smartrecruiters.com/BoschGroup` | Company IDs are case-sensitive. One extra request per job for the description. |
| **Recruitee** | `https://acme.recruitee.com` | Salary ranges. |
| **Workable** | `https://apply.workable.com/acme` | |
| **Personio** | `https://acme.jobs.personio.de` (or `.com`) | |
| **BambooHR** | `https://acme.bamboohr.com/careers` | One extra request per job. |
| **Breezy HR** | `https://acme.breezy.hr` | |
| **Pinpoint** | `https://acme.pinpointhq.com` | One extra request per job for the posting date. |
| **Rippling** | `https://ats.rippling.com/acme/jobs` | One extra request per job. |
| **JazzHR** | `https://acme.applytojob.com/apply` | One extra request per job. |
| **Gem** | `https://jobs.gem.com/acme` | |
| **Teamtailor** | `https://acme.teamtailor.com` or the company's own career domain | Widely used across the Nordics. |
| **EasyCruit** (Visma) | `https://acme.easycruit.com` | Common in Norway. One extra request per job for the description. |
| **Jobylon** | `https://emp.jobylon.com/companies/3142-lkab`, any Jobylon job link, or the company's careers page | Sweden, Finland, the Netherlands. One extra request per job for the date and full ad. |
| **Varbi** | `https://kth.varbi.com` | Swedish universities, agencies and municipalities. One extra request per job for the place and formatted ad. |
| **ReachMee** | The company's careers page, or `https://web103.reachmee.com/ext/I011/853/main?site=6&validator=...` | Swedish universities and government agencies. No posting date is published. One extra request per job. |

You can also paste a **company website or careers page** (e.g. `https://linear.app/careers`). The Actor loads that page and, if needed, the careers link on it (at most 2 page loads) and finds the embedded job board.

## Use cases

- **Daily new-job alerts for a target list.** Monitor 50 companies, run every morning, and push only new jobs to Slack, e-mail, Google Sheets or a webhook.
- **A niche job board.** Remote AI and ML roles at AI companies, or PhD and postdoc positions at Swedish universities, refreshed from the employers' own boards.
- **Hiring signals for B2B sales.** Which companies in Oslo posted data or AI roles in the last 30 days, with department and seniority to qualify the lead.
- **Salary benchmarking.** US product and engineering roles with the pay ranges that companies publish under pay-transparency laws.
- **Labour-market research.** Hiring volume by role, seniority, country and remote policy across hundreds of employers, in one consistent schema.
- **Public-sector and academic jobs in the Nordics.** Varbi, ReachMee and Jobylon cover many Swedish agencies, municipalities and universities that general job portals miss.

## How to use

1. Add **job-board URLs** or **careers pages** to *Job board or careers page URLs*, and/or pick the ATS and type the board name under *Companies by ATS and board name*.
2. Optionally set **filters** (title keywords, locations, remote only, posted within N days, max jobs per company). You only pay for jobs that match.
3. Click **Start**. Download the results as JSON, CSV, Excel or HTML, or use the API and integrations.

### Input examples

Job boards and careers pages, filtered to data and engineering roles in Scandinavia:

```json
{
  "startUrls": [
    { "url": "https://boards.greenhouse.io/figma" },
    { "url": "https://jobs.lever.co/spotify" },
    { "url": "https://linear.app/careers" },
    { "url": "https://tibber.com" }
  ],
  "titleKeywords": ["engineer", "data"],
  "excludeTitleKeywords": ["intern"],
  "locations": ["Norway", "Sweden", "Remote"],
  "postedWithinDays": 30
}
```

Nordic public sector by ATS and board name (Varbi subdomain, ReachMee site id, Jobylon company number):

```json
{
  "companies": [
    { "ats": "varbi", "slug": "migrationsverket" },
    { "ats": "varbi", "slug": "kth" },
    { "ats": "reachmee", "slug": "I011-853-6", "name": "Linköpings universitet" },
    { "ats": "jobylon", "slug": "3142", "name": "LKAB" }
  ],
  "titleKeywords": ["IT", "utvecklare", "developer", "data"]
}
```

Daily monitoring of remote AI roles (save as a task and add a schedule):

```json
{
  "companies": [
    { "ats": "ashby", "slug": "cohere" },
    { "ats": "ashby", "slug": "elevenlabs" },
    { "ats": "ashby", "slug": "langchain" }
  ],
  "titleKeywords": ["AI", "ML", "machine learning", "LLM"],
  "remoteOnly": true,
  "onlyNewJobs": true,
  "monitoringId": "remote-ai-daily"
}
```

### Input fields

| Field | Description |
|---|---|
| `startUrls` | Job-board URLs, careers pages or company websites (one company per line). |
| `companies` | `[{"ats": "greenhouse", "slug": "figma", "name": "Figma"}]`: ATS + board name; `name` is optional. Varbi uses the subdomain (`kth`), Jobylon the company number (`3142`), ReachMee `installation-customer-site` (`I011-853-6`), Workday `tenant.wdN/site`. |
| `descriptionFormat` | `text` (default, readable plain text), `html` (sanitized), `both`, or `none` (fastest). |
| `titleKeywords` / `excludeTitleKeywords` | Keep / drop jobs whose title contains any of the words (case- and accent-insensitive; terms up to 3 characters such as `AI` or `QA` match whole words). |
| `locations` | Keep jobs whose location matches any term: city, region or country, in English or the local language (`Oslo`, `Norway`, `Norge`, `NO`, `Remote`). |
| `remoteOnly` | Only fully remote jobs. |
| `postedWithinDays` | Only jobs posted in the last N days (falls back to the last-updated date; jobs without any date are dropped). |
| `maxJobsPerCompany` | Newest N jobs per company after filters. |
| `onlyNewJobs` + `monitoringId` | Only jobs not delivered in earlier runs of the same monitoring ID. |
| `redactContacts` | Remove e-mail addresses and phone numbers from descriptions (default on). |
| `maxConcurrency` | Parallel requests (default 5; never more than 3 per host). |

## Output

One dataset item per job. Example (description shortened):

```json
{
  "id": "lever:outreach:550bdb6a-59ce-4e8a-941b-17bcfc63b9a3",
  "atsJobId": "550bdb6a-59ce-4e8a-941b-17bcfc63b9a3",
  "ats": "lever",
  "company": "Outreach",
  "companySlug": "outreach",
  "title": "Senior Product Marketing Manager, Platform",
  "department": "Marketing",
  "team": "Product Marketing",
  "location": "United States",
  "locations": ["United States"],
  "country": "US",
  "countries": ["US"],
  "workplaceType": "remote",
  "isRemote": true,
  "employmentType": "full-time",
  "seniority": "senior",
  "postedAt": "2026-10-05T20:24:21Z",
  "updatedAt": null,
  "jobUrl": "https://jobs.lever.co/outreach/550bdb6a-59ce-4e8a-941b-17bcfc63b9a3",
  "applyUrl": "https://jobs.lever.co/outreach/550bdb6a-59ce-4e8a-941b-17bcfc63b9a3/apply",
  "salary": { "min": 135000, "max": 150000, "currency": "USD", "interval": "year", "text": null },
  "description": "About Outreach\n\nOutreach, founded in 2014, is the only complete agentic AI platform for revenue teams. ...",
  "sourceUrl": "https://jobs.lever.co/outreach",
  "scrapedAt": "2026-10-11T07:58:10Z"
}
```

| Field | Description |
|---|---|
| `id` | Stable unique ID `ats:companySlug:atsJobId`. Use it to de-duplicate across runs. |
| `atsJobId`, `ats`, `companySlug` | The job's ID in the ATS, the ATS name and the board name. |
| `company` | Company name as published by the ATS (falls back to the board name, or the name you gave in the input). |
| `title`, `department`, `team` | As published. `team` is filled by Lever, Ashby and Teamtailor. |
| `location`, `locations` | Primary location and all locations. |
| `country`, `countries` | ISO 3166-1 alpha-2 codes, from the ATS or parsed from the location text when unambiguous. |
| `workplaceType`, `isRemote` | `remote` / `hybrid` / `onsite` (from the ATS, else "Remote"/"Hybrid" in the location or title), or `null` when unknown. |
| `employmentType` | `full-time`, `part-time`, `contract`, `temporary`, `internship`, `volunteer` or `null`. |
| `seniority` | `intern`, `junior`, `mid`, `senior`, `lead`, `manager`, `director`, `executive`. A **heuristic**, see FAQ. |
| `postedAt`, `updatedAt` | ISO 8601 UTC, when the ATS provides them. |
| `jobUrl`, `applyUrl` | Public job page and application link. |
| `salary` | `{min, max, currency, interval, text}` when the ATS publishes a range (Greenhouse, Lever, Ashby, Recruitee and others where present), else `null`. |
| `description` | Plain text (paragraphs, `- ` bullets) or sanitized HTML; `descriptionHtml` is added with `both`. |
| `sourceUrl`, `scrapedAt` | The input URL the job came from (or the board URL), and the run time. |

Two dataset views are included: **Overview** and **Details & salary**. A run summary is saved to the **OUTPUT** record of the run's key-value store: companies processed, jobs found / matched / saved per company, errors per company, inputs that could not be resolved and the number of redacted contacts.

## Pricing

**Pay per event:** **`$2.00` per 1,000 jobs** on Free (`$0.002/job`), with automatic Apify plan discounts up to **30% off** (down to **`$1.40` per 1,000 jobs** on Gold), plus `$0.00005` Actor start (`apify-actor-start`, per GB memory, min 1 event).

| Apify Plan Tier | Per Job (`job`, primary) | Per 1,000 Jobs | Volume Discount |
|---|---|---|---|
| **FREE** | `$0.002` | **`$2.00`** | Standard |
| **BRONZE** | `$0.0018` | **`$1.80`** | 10% off |
| **SILVER** | `$0.0016` | **`$1.60`** | 20% off |
| **GOLD / PLATINUM / DIAMOND** | `$0.0014` | **`$1.40`** | **30% off** |

- You pay only for jobs that pass your filters, because filtering happens before saving.
- With *Only new jobs*, jobs you already received are not saved again and not charged.
- Set a **maximum cost per run** when starting the Actor: it stops cleanly at the limit, and with monitoring on, jobs that did not fit are delivered in the next run.

Examples: 100 companies with ~30 open jobs each ≈ 3,000 jobs ≈ **`$6.00`** on Free (or **`$4.20`** on Gold). Monitoring 200 companies daily with ~50 new jobs a day ≈ **`$0.10` per day** on Free (**`$0.07`/day** on Gold).

## Monitoring new jobs (scheduled runs)

1. Turn on **Only new jobs since previous runs** and give the configuration a **Monitoring ID** (e.g. `nordic-data-jobs`).
2. Save the input as a **Task** and add a **Schedule** (e.g. every morning).
3. Connect an integration (webhook, Slack, e-mail, Google Sheets, Zapier, Make) to receive each run's new jobs.

The first run returns all current jobs; later runs return only jobs that were not delivered before. Use a different monitoring ID for each saved configuration. The memory is kept in a named key-value store (`career-site-jobs-monitoring`) in your own Apify account.

## Use it from an AI agent (MCP)

Connect Claude Code, Claude Desktop, Cursor, Windsurf, or any MCP client to the hosted Apify Streamable HTTP MCP server:

**Claude Code CLI (1-liner):**
```bash
claude mcp add --transport http vimplement-jobs "https://mcp.apify.com/?actors=vimplement/career-site-jobs" --header "Authorization: Bearer YOUR_APIFY_TOKEN"
```

**Cursor / Claude Desktop (`mcp.json`):**
```json
{
  "mcpServers": {
    "vimplement-jobs": {
      "url": "https://mcp.apify.com/?actors=vimplement/career-site-jobs",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_TOKEN"
      }
    }
  }
}
```

**n8n / Make / Clay Synchronous API:** `POST https://api.apify.com/v2/acts/vimplement~career-site-jobs/run-sync-get-dataset-items` with header `Authorization: Bearer YOUR_APIFY_TOKEN`.

**Self-hosted Standalone MIT MCP Server:** [github.com/bergvictor/ats-jobs-mcp-server](https://github.com/bergvictor/ats-jobs-mcp-server) — run a local MIT-licensed MCP server directly against public Greenhouse, Lever, Ashby, SmartRecruiters, and Recruitee job boards.

Sign in with OAuth when the client asks, or send your Apify API token as a bearer token. The Actor then shows up as the tool `vimplement--career-site-jobs`; the agent passes the same input as above and reads the jobs from the run's dataset. Ask for example: *"List remote machine-learning roles at Cohere and ElevenLabs posted in the last week, with salary where published."* Agents that use the server's default tools can also find the Actor through Store search without pinning it.

## FAQ

**How do I find a company's job-board URL?** Open the company's careers page and click a job: the address usually shows the ATS (`boards.greenhouse.io/...`, `jobs.lever.co/...`, `jobs.ashbyhq.com/...`, `emp.jobylon.com/...`, `<name>.varbi.com`). Or paste the careers page itself and let the Actor find the board.

**How do I add a ReachMee or Jobylon company?** Paste the company's careers page: the Actor reads the embedded ReachMee job list or Jobylon widget from it. For Jobylon, any job link on `emp.jobylon.com` works too.

**Which Nordic job boards are covered?** Teamtailor, EasyCruit, Jobylon, Varbi and ReachMee, plus Personio, Recruitee, Workable and the EU instances of Greenhouse and Lever, which many Nordic companies use. Webcruiter is not supported: its robots.txt asks every crawler except Google's to stay away, and it has no documented public job feed.

**My careers page was not detected.** Some career pages load jobs with JavaScript from a source the page does not reveal, or use an ATS that is not supported yet. The run summary (OUTPUT) lists such inputs with the reason. Paste the job-board URL instead.

**Why are some fields empty?** The Actor never invents data. Greenhouse and Jobylon boards publish no employment type, ReachMee career sites publish no posting date, and salaries only appear when the company publishes a range.

**Why are ReachMee jobs missing when I filter by date?** ReachMee shows no posting date, and *Posted within the last N days* keeps only jobs with a known date. Leave that filter empty for ReachMee boards, or use *Only new jobs* to get just the new ones.

**How is seniority determined?** By rules on the job title (English plus Norwegian, Swedish, Danish and German terms such as *Senior*, *Lead*, *Head of*, *Praktikant*, *Avdelingsleder*), then the ATS's own experience level when the title has no marker; `mid` means no level was found. Individual-contributor titles such as *Product Manager* or *Account Manager* are not classed as people managers. Treat it as a strong hint, not a fact.

**How fresh is the data?** Live: every run reads the boards at that moment.

**Can I scrape Workday, LinkedIn or Indeed?** Workday career sites, yes: paste the career-site URL. LinkedIn and Indeed, no: this Actor covers public ATS job boards only.

**Is it gentle with the websites?** Yes: it reads the same public endpoints that power the companies' own career pages, with at most 3 parallel requests per host (2 for the full HTML job pages of Varbi, Jobylon and JazzHR), retries with exponential backoff on rate limits, and an identifying User-Agent.

## Limits

- Only the 19 ATS above. Not supported: iCIMS, Taleo, SuccessFactors, Webcruiter, and career pages that load jobs from a source they do not reveal.
- Fields are only as complete as the ATS publishes them (see *Why are some fields empty?*).
- ATS marked "one extra request per job" are slower on large boards. With `descriptionFormat: none` those requests are skipped unless a filter needs a detail.
- A careers page is followed for at most 2 page loads. If a board blocks automated requests or is down, that company is reported as failed in the run summary and the rest of the run continues.
- Contact redaction removes e-mail addresses and phone numbers; names written in the free text of an ad can remain.

## Legal and privacy

This Actor reads **publicly available job postings** from the public job-board endpoints (JSON APIs, RSS and XML feeds, and the job lists that companies embed on their career pages) that the ATS vendors provide for displaying jobs. It does not log in, bypass access controls or use proxies. It does not output personal data fields such as recruiter or hiring-manager names, e-mails or phone numbers, and by default it removes e-mail addresses and phone numbers that appear inside job descriptions (names written in free text can remain). You are responsible for using the data in line with the source websites' terms and applicable laws such as the GDPR. This Actor is not affiliated with or endorsed by any of the ATS vendors; all trademarks belong to their owners.

## Support

Found a board that does not work, or need another ATS? Open an issue on the Actor's **Issues** tab with the URL. Fixes and new ATS are prioritized from user requests.

## Official Global MCP Registry, Remote MCP, x402 & Automation Hubs

Connect this Actor alongside our **Zero-Auth Remote MCP (`15` live tools)**, **`x402` Base USDC agent APIs**, and **22 Zero-Proxy Apify APIs**:

- **Zero-Auth Remote MCP (`15` live tools, `0` API keys):** [`https://vimplement-tools.pages.dev/api/mcp`](https://vimplement-tools.pages.dev/api/mcp) (includes live `ats_career_jobs` tool) & [Interactive MCP Config Generator](https://vimplement-tools.pages.dev/mcp-server/) — 1-click copy configs for Claude Desktop, Cursor, VS Code, Windsurf, and n8n.
- **`x402` Base Mainnet USDC Pay-Per-Call (`$0.005–$0.01`, zero signup):** [vimplement-tools.pages.dev/x402/](https://vimplement-tools.pages.dev/x402/) & [OpenAPI 3.0.3 Spec (`/api/x402/openapi.json`)](https://vimplement-tools.pages.dev/api/x402/openapi.json) — pay `$0.005/call` directly at [`/api/x402/jobs`](https://vimplement-tools.pages.dev/api/x402/jobs) for up to 100 live ATS jobs with zero signup.
- **Done-For-You 48-Hour n8n / Slack / CRM Automation Packages (`$499–$1,499`):** [vimplement-tools.pages.dev/automation-packages/](https://vimplement-tools.pages.dev/automation-packages/) — fixed-price builds delivered in 48 hours to 4 days with full ownership (`$0` retainer), plus optional [`$299` async single-Actor hiring-signals setup](https://vimplement-tools.pages.dev/dfy-setup/?preset=b2b).
- **Free Live ATS Job Board Checker (no signup):** [vimplement-tools.pages.dev/ats-job-checker/](https://vimplement-tools.pages.dev/ats-job-checker/) — test Greenhouse, Lever, Ashby & SmartRecruiters boards in your browser.
- **Python Technical Guide:** [ATS Job Board Scraper Guide (Greenhouse, Lever & Ashby JSON APIs)](https://vimplement-tools.pages.dev/guides/ats-job-board-scraper-greenhouse-lever-ashby-python/) — direct endpoint comparison, pagination & normalization patterns in Python.
- **Standalone MIT MCP Server:** [github.com/bergvictor/ats-jobs-mcp-server](https://github.com/bergvictor/ats-jobs-mcp-server) — open-source MIT MCP server for querying Greenhouse, Lever, Ashby, SmartRecruiters, and Recruitee boards locally.
- **Commercial Pricing Comparison:** [B2B Lead Enrichment & RAG API Suite](https://vimplement-tools.pages.dev/b2b-lead-enrichment-rag-api/) — compare `$1–$4/1k` PPE vs Clay, Apollo, Firecrawl & Unstructured.io.
- **Official Global MCP Registry:** [`io.github.bergvictor/vimplement-mcp-toolkit`](https://registry.modelcontextprotocol.io/v0/servers?search=vimplement) — live listing in the official Model Context Protocol Registry.
- **22 Free Importable n8n Workflows:** [vimplement-tools.pages.dev/n8n-templates/](https://vimplement-tools.pages.dev/n8n-templates/) — 1-click copy or download ready-to-import JSON templates (also on [GitHub](https://github.com/bergvictor/vimplement-mcp-toolkit)).
- **22 Free Live Browser Tools:** [vimplement-tools.pages.dev](https://vimplement-tools.pages.dev) — zero-signup browser checkers for ATS Jobs, LLM Markdown, AI Search GEO, Podcast RSS, Email MX/SPF/DMARC, Shopify, Brreg, SEC Form 8-K/13F/4/D, SAM.gov, USASpending, EU TED & more.

## More Fast Zero-Proxy APIs by vimplement (22 Total)
- [Website Contact, Ad Pixel & Tech Stack Enricher](https://apify.com/vimplement/website-contact-pixel-tech-enricher) — Enrich hiring companies with emails, phones, ad pixels & tech stack (`$2/1k` Free, `$1.20/1k` Gold).
- [B2B Email Verifier: MX, SPF, DMARC & Provider Check](https://apify.com/vimplement/b2b-email-mx-smtp-deliverability-verifier) — Verify recruiter/founder emails before outreach (`$1.50/1k` Free, `$0.90/1k` Gold).
- [AI Search (GEO) & llms.txt Readiness Auditor](https://apify.com/vimplement/ai-search-geo-llms-txt-readiness-auditor) — Audit `robots.txt` AI bots (`GPTBot`, `ClaudeBot`, `PerplexityBot`), `/llms.txt`, `sitemap.xml`, Schema.org & 0–100 GEO score (`$2/1k` Free, `$1.20/1k` Gold).
- [Podcast Host Email, RSS Feed & Episode Scraper](https://apify.com/vimplement/podcast-rss-host-email-episode-scraper) — Zero-proxy Apple Podcasts & RSS host `<itunes:email>`, active status, sponsors, MP3 & transcripts (`$2/1k` Free, `$1.20/1k` Gold).
- [Browse all 22 Zero-Proxy Apify APIs](https://apify.com/vimplement) — ATS jobs, PDF/OCR Markdown, SEC Form 13F/4/D, USASpending, SAM.gov, Federal Register, OpenFDA, EU TED, ClinicalTrials & more.
