# ArXiv-Pipeline

Wakes up every morning, picks the 3 best new arXiv papers in AI / NLP / LLMs,
and emails them to you.

## What it does

- Pulls candidate papers from `cs.AI`, `cs.CL`, `cs.LG` via the arXiv API.
- Looks up citation counts and TLDRs from Semantic Scholar.
- Scores each paper as `recency + citations + influential_citations + keyword_match`,
  with **recency weighted by an exponential decay** (default half-life: 14 days).
  Newer wins, but a recent influential paper can beat a brand-new uncited one.
- De-dupes against papers already sent (DynamoDB, 90-day TTL).
- Emails the top N via SES.

## Architecture

```
        EventBridge (hourly)
                |
                v
        DigestFn (Lambda) ---> arXiv API
                |          \-> Semantic Scholar
                v
        SES --(email)--> you

  you --(browser)--> S3/CloudFront (static frontend)
                         |
                         v
                     HttpApi --> ApiFn (Lambda) --> DynamoDB
```

- **DigestFn** runs every hour. For each active user whose `send_hour_utc`
  matches, it builds and sends a digest.
- **ApiFn** powers `subscribe`, `confirm`, `unsubscribe`, `preferences` — all
  with HMAC-signed stateless tokens. Double-opt-in by default.
- **Frontend** is a single vanilla HTML/CSS/JS page (monospace, no framework).

## Repo layout

```
src/arxiv_digest/
  arxiv_client.py       # Atom-feed client
  semantic_scholar.py   # citation + TLDR lookup
  scoring.py            # the scoring formula
  storage.py            # DynamoDB
  email_sender.py       # SES + HTML/text templates
  tokens.py             # HMAC signed links
  config.py             # env-driven settings
  digest_handler.py     # daily Lambda
  api_handler.py        # management Lambda
  local.py              # CLI for dry-run preview
frontend/index.html     # static settings page
template.yaml           # AWS SAM (one stack)
deploy.md               # how to ship it
```

## Try it locally (no AWS)

```bash
pip install -r requirements.txt
python -m arxiv_digest.local --topics ai,nlp,llm --keywords "rlhf, agents"
```

## Deploy

See [`deploy.md`](deploy.md). Roughly: `sam deploy --guided`, then upload
`frontend/index.html` to S3.
