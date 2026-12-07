# AI Email Assistant for E-commerce (n8n + LLM)

An AI automation that reads a store's customer emails, sorts them, drafts replies, logs everything to Google Sheets, and emails the owner an alert when something is urgent.

> Built for a demo store ("Threadline", a small online clothing brand). The same workflow can be adapted to any small business inbox.

## The problem
Small online stores get dozens of emails a day: order questions, sizing questions, returns, complaints, supplier offers and spam. The owner spends hours sorting and replying.
## Demo

**The n8n workflow**
![Workflow](screenshots/workflow.png)

**Email log (Google Sheets) and AI draft reply (Gmail)**
| | |
|---|---|
| ![Email log](screenshots/sheet.png) | ![AI draft reply](screenshots/draft.png) |

**Urgent alert sent to the owner**
<img src="screenshots/alert.jpeg" width="320">
## What it does
1. **Reads** every new email in the inbox (Gmail)
2. **Classifies** it into 8 categories and sets urgency: low, medium or high
3. **Drafts a reply** using the store's real policies, and saves it in Gmail Drafts. A human always clicks send.
4. **Logs** every email to a Google Sheet, which works as a simple support dashboard
5. **Alerts** the owner by email for urgent emails (angry customers, damaged items, payment issues)
6. **Marks** each processed email as read, so nothing is handled twice

## Architecture

```mermaid
flowchart LR
    A[New email - Gmail] --> B[Prepare Email]
    B --> C[AI: classify + draft reply]
    C --> D[Parse + validate AI output]
    D --> E{Spam?}
    E -- no --> F[Save draft reply in Gmail]
    E -- yes --> G[Build log row]
    F --> G
    G --> H[Google Sheet log]
    H --> I{Urgent?}
    I -- yes --> J[Email alert to owner]
    H --> K[Mark email as read]
```

## Engineering decisions
- **No duplicates:** every processed email is marked as read, so the unread-only trigger never handles the same email twice.
- **Human in the loop:** the AI only drafts replies and never sends them. That's safer, and clients trust it more.
- **No made-up facts:** the AI may only use the store info. Things it can't know, like tracking links, become placeholders such as `[TRACKING LINK]`.
- **Fail safe:** if the AI call fails or returns broken JSON, the email is flagged "needs human" with an urgent alert, so nothing is lost. The API call retries 3 times.
- **Prompt-injection defense:** email content is treated as data. A test email that tries to hijack the AI is included in the evaluation.
- **One source of truth for the prompt:** `prompts/` feeds both the n8n workflow (`scripts/build_workflow.py`) and the evaluation script, so the measured accuracy is the accuracy of the real workflow.
- **Zero cost:** runs on Groq's free tier (`openai/gpt-oss-120b`). The email body is capped at 4,000 characters to keep requests small.

## Results
Evaluated on 30 labeled test emails (`tests/test_emails.json`, covering 8 categories, 3 languages and 1 prompt-injection attack):

Metric	Result
Category accuracy	30/30 (100%)
Urgency accuracy	30/30 (100%)
Valid JSON output	30/30 (100%)
Spam caught	5/5 (including the prompt-injection email)
Avg time per email	About 1 second (AI response time on Groq)

## Project structure
```
workflow/ai_email_assistant.json   <- import this into n8n
prompts/system_prompt.md           <- AI instructions
prompts/store_info.md              <- store policies & products (edit for a real business)
scripts/build_workflow.py          <- rebuilds the workflow after you edit the prompts
tests/test_emails.json             <- 30 labeled test emails
tests/evaluate.py                  <- measures accuracy, saves tests/results.csv
```

## Setup
1. Import `workflow/ai_email_assistant.json` into n8n (Workflows → Import from File).
2. Add credentials:
   - **Gmail OAuth2:** use a test Gmail account, connected to the trigger and draft nodes
   - **Groq** credential for the AI node: free API key from console.groq.com (no credit card)
   - **Google Sheets OAuth2:** create a sheet with a tab named `Log` and this header row:
     `processed_at, from_email, customer_name, subject, category, urgency, sentiment, order_number, summary, needs_human, draft_status, ai_error, alert`
3. Paste your Google Sheet URL into the "Log to Google Sheet" node, and your own email address into the "Alert Owner (Email)" node.
4. Activate the workflow and send a test email to the inbox.

## Limitations & next steps
- It can't see real order data yet. Next step: connect Shopify or WooCommerce so the AI can fill in the real order status.
- Auto-send for safe categories (e.g. simple product questions) once accuracy is proven high enough
- A weekly summary report of email volume by category
- Alerts on Telegram, Slack or WhatsApp
- WhatsApp channel support
