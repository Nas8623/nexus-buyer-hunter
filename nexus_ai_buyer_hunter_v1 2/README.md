# NEXUS AI BUYER HUNTER — MVP 1.3

A local-first B2B buyer lead management and qualification app for a worldwide, multi-category China sourcing business.

## What works in v1
- Local Streamlit dashboard
- SQLite database (no server required)
- CSV / Excel import
- Manual lead entry
- Smarter deduplication: company name (ignores GmbH/Ltd/LLC etc.) + country (DE = Germany), or the same website domain. Imports fill blanks only, never overwrite or reset status
- Activity log per buyer (emails, replies, calls, notes, automatic status changes)
- Do-not-contact protection: hidden by default, excluded from CSV export, outreach logging and AI drafts blocked
- Source filter (e.g. Apollo vs RFQ)
- Transparent rule-based lead scoring
- Hot / Warm / Cold prioritization
- Buyer status pipeline
- CSV export
- Optional OpenAI buyer brief and personalized draft email

## What is intentionally not automated yet
Alibaba RFQ, Topease, Tendata, customs-data providers, trade-show databases and email discovery are not connected by scraping. Each requires a permitted API, licensed export, or authorized account access. Upgrading from v1.0: just replace the files; your existing data/nexus.db is migrated automatically on first run.

Connector modules should be added only after confirming the provider's API, pricing, fields, rate limits and usage rights.

## Install

Python 3.11 or 3.12 recommended.

### macOS / Linux
```bash
cd nexus_ai_buyer_hunter_v1
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Windows PowerShell
```powershell
cd nexus_ai_buyer_hunter_v1
py -3.11 -m venv .venv
.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env`: add your OpenAI API key and check SENDER_NAME / COMPANY_NAME (the AI drafts introduce you as "Nas with Nexus Leads Group") to enable AI analysis. Keep `.env` private and never upload it to GitHub.

## Run
```bash
streamlit run app.py
```
The app opens in your browser, usually at http://localhost:8501.
The database is created automatically at `data/nexus.db`.

## Import format
Use the CSV template in the Import leads tab. Supported columns:
- company (required)
- country, website, email, contact_person, buyer_type
- product_interest, hs_code, purchase_activity, last_activity_date
- source, source_url, rfq_text, verified

Dates should use YYYY-MM-DD. `verified` accepts true/false, yes/no or 1/0.

## Lead scoring logic
The score is a transparent heuristic:
- RFQ text: +35
- Purchase activity evidence: +15
- Product interest: +15
- Website: +10
- Business email: +10
- Verified flag: +10
- Importer/distributor/wholesaler: +5
- Recent activity: up to +10
Score is capped at 100. Hot >=70, Warm >=40, otherwise Cold.
This is a triage score, not a probability that the company will buy.

## Next professional milestones
1. Connect one licensed trade-data source (evaluate Topease vs Tendata).
2. Add an RFQ intake connector based on an authorized API/export.
3. Add email verification and company enrichment with consent / legal checks.
4. Add product taxonomy and HS-code mapping.
5. Add CRM activity log, tasks, team users and PostgreSQL migration.
6. Add opt-out suppression and country-specific outreach compliance controls.

## Security and responsible use
- Store only business data you are authorized to process.
- Respect platform terms, privacy laws, marketing rules and opt-outs.
- Keep source URL, retrieval date and license/permission metadata for imported data.
- Do not infer current buying intent from old customs records alone.
- Do not bulk-send outreach from the MVP.

## Web version (free): Streamlit Community Cloud + Neon Postgres
Set these as secrets in Streamlit (Settings > Secrets), never in the code:
```
DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
APP_PASSWORD = "a long password"
OPENAI_API_KEY = "sk-..."
SENDER_NAME = "Nas"
COMPANY_NAME = "Nexus Leads Group"
COMPANY_SITE = "nexusleadsgroup.com"
```
With DATABASE_URL set, leads are stored in Postgres and survive restarts. Without it, the app uses a local SQLite file (local use only).
The backup button then downloads a zip of CSV files (buyers + activity log).
