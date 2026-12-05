# Knowledge-base samples (Step 15)

**Invented sample content** for development and tests. The fees, dates and approvals are made up
and match the sample programmes NVU-OMBA and NVU-PGC-HRM (sql/03_sample_programmes_for_testing.sql).
Replace them with the client's real fee sheets, brochures and FAQs.

| File | Type | Programme | Valid until |
|---|---|---|---|
| nvu_online_mba_fees_2027.docx | Word, headings + a fee table | NVU-OMBA | 2027-12-31 |
| nvu_online_mba_brochure.pdf | PDF, 2 pages | NVU-OMBA | - |
| admissions_faq.csv | FAQ (Question, Answer), English and Hinglish | general | - |
| nvu_pgc_hrm_overview.md | Markdown | NVU-PGC-HRM | - |
| nvu_online_mba_fees_2025_old.md | Markdown, old fees | NVU-OMBA | 2025-12-31 (expired: never returned) |

Upload them all (settings as in the table): `scripts\kb_upload.ps1 --samples`
