# Changelog

All notable changes to **Erasmus with Hasan** are documented here. This project adheres to [Semantic Versioning](https://semver.org/).

## [1.0.0] — 2026-12-25

### Initial Live EU Sync & Application Workstation Release
- **Live Official EACEA Catalogue Sync (`scripts/sync_erasmus.py`):** Zero-dependency Python engine syncing all 200 active EU Erasmus Mundus Joint Masters with official EACEA Duration, Selection Year (`2018–2026`), Field of Study (`31` facets), Participating Country (`63` facets), and EACEA RSS feed metadata.
- **Deep Multi-Layer Biology & Biotechnology Classifier:** Identifies Biotechnology, Bioinformatics & AI, Genetics & Molecular, Medical & Pharma, Agro/Plant/Food, Marine & Ecology, and Industrial Bioeconomy programmes from both official EU taxonomy and live official consortium website descriptions, with transparent relevance scores and keyword evidence.
- **Automated Hourly Sync, Diff Engine & Feeds (`.github/workflows/sync.yml`):** Polls hourly with SHA-256 change detection (commits only on real upstream changes), updates `data/changelog.json`, generates `feed.xml` (RSS 2.0), `deadlines.ics` (RFC 5545 calendar reminders at 60/30/14/7 days and 48 hours), and `llms.txt`.
- **120fps Cosmic Glass Web Hub (`index.html`):** Built on the Hasan Signature Design System (Dark + Light theme, spinning emblem, zero `<feTurbulence>`, zero sticky `backdrop-filter`) with Multi-Axis Filters, Canvas Analytics, 3-Programme Shareable Comparator, Native `<dialog>` 4-Section Detail Modal with SVG Mobility Route, Local Kanban Pipeline, Student-Wide Document Vault with Expiry Alerts, Referee Tracker, Explainable Rule-Based Eligibility Checker, Data-Quality Dashboard, and Report-Error GitHub Issue flow.
- **Automated Unit & Schema Verification CI (`.github/workflows/ci.yml`):** Validates classifier precision, date extraction, diff logic, JSON schemas, RSS XML, and ICS calendar integrity on every commit.
