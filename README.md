# prep

Self-paced interview prep checklist, field news reader and process map. Static site, no build step.

- `index.html` + `checklist.js`: the checklist (progress saved in the browser)
- `news.html` + `news_data.js`: news grouped by field; `news_refresh.py` regenerates the data (GitHub Actions runs it daily)
- `process.html`: job-hunt process map
