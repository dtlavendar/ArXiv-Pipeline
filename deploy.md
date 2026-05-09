# Deploying

## One-time setup

1. **Verify an SES sender address** (the `From` for digests) in your AWS region:
   ```
   aws ses verify-email-identity --email-address digest@yourdomain.com
   ```
   If your account is in SES sandbox, also verify each recipient email, or
   request production access in the SES console.

2. **Pick a token secret** (any random 32+ char string):
   ```
   openssl rand -hex 32
   ```

3. Install the AWS SAM CLI: <https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html>

## Deploy the backend

```bash
sam build
sam deploy --guided \
  --parameter-overrides \
    SesSender=digest@yourdomain.com \
    SiteUrl=https://your-frontend-url \
    TokenSecret=<the secret from step 2> \
    S2ApiKey=                       # optional; leave blank for unauthenticated S2
```

The output prints `ApiUrl` — note it. The frontend needs it.

## Deploy the frontend

The frontend is one static file. Two options:

**Option A — S3 static website (simplest):**
```bash
aws s3 mb s3://your-arxiv-frontend-bucket
aws s3 website s3://your-arxiv-frontend-bucket --index-document index.html
# inject the API URL at deploy time:
sed "s|window.ARXIV_API_URL \\|\\| \"\"|\"<API_URL_FROM_SAM_OUTPUT>\"|" \
  frontend/index.html > /tmp/index.html
aws s3 cp /tmp/index.html s3://your-arxiv-frontend-bucket/index.html \
  --acl public-read --content-type text/html
```

**Option B — local preview:**
```bash
cd frontend
# point at deployed API
ARXIV_API_URL="https://abc123.execute-api.us-east-1.amazonaws.com" \
  python3 -c "import sys; sys.stdout.write(open('index.html').read().replace('window.ARXIV_API_URL || \"\"', repr(__import__('os').environ['ARXIV_API_URL'])))" \
  > /tmp/index.html
python3 -m http.server 8000 --directory /tmp
```

(Re-deploy the SAM stack with the real `SiteUrl` once the bucket URL is known
so unsubscribe links point back to the frontend.)

## Local testing (no AWS)

```bash
pip install -r requirements.txt
python -m arxiv_digest.local --topics ai,nlp,llm --keywords "rlhf, agents" --dry-run
```

This fetches papers, scores them, and prints the digest that would be sent.

## Manually triggering the digest

After deploy, you can fire the digest function for any UTC hour:

```bash
aws lambda invoke --function-name <stack>-DigestFn \
  --payload '{"hour_utc": 13}' /tmp/out.json && cat /tmp/out.json
```

## Costs

For a personal-use deployment (≤ a few subscribers, one run per hour):
- Lambda: a few cents per month at most.
- DynamoDB on-demand: pennies.
- SES: $0.10 per 1000 emails.
- API Gateway HTTP API: $1 per million requests.

Should land well under $1/month.
