"""
Builds workflow/ai_email_assistant.json from the prompt files.

Why: the system prompt lives in prompts/ (one source of truth). The same prompt
is used by the n8n workflow AND by tests/evaluate.py, so the accuracy you measure
is the accuracy of the real workflow.

Usage:  python scripts/build_workflow.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = "openai/gpt-oss-120b"  # free on Groq; copy another model ID from console.groq.com if this one is retired

store_info = (ROOT / "prompts" / "store_info.md").read_text(encoding="utf-8").strip()
system_prompt = (ROOT / "prompts" / "system_prompt.md").read_text(encoding="utf-8").strip()
system_prompt = system_prompt.replace("{{STORE_INFO}}", store_info)

# ---------- Code node: Prepare Email ----------
prepare_email_js = f"""// Runs once per email. Cleans the email and builds the AI request.
const MODEL = {json.dumps(MODEL)};
const SYSTEM_PROMPT = {json.dumps(system_prompt)};

const e = $input.item.json;
const sender = (e.from && e.from.value && e.from.value[0]) || {{}};
const body = String(e.text || e.snippet || '').slice(0, 4000); // cap length = cap cost

const email = {{
  message_id: e.id,
  thread_id: e.threadId,
  from_email: sender.address || '',
  from_name: sender.name || '',
  subject: e.subject || '(no subject)',
  body,
  received_at: e.date || new Date().toISOString(),
}};

email.requestBody = {{
  model: MODEL,
  temperature: 0.2,
  max_tokens: 2048,
  messages: [
    {{ role: 'system', content: SYSTEM_PROMPT }},
    {{
      role: 'user',
      content: `From: ${{email.from_name}} <${{email.from_email}}>\\nSubject: ${{email.subject}}\\n\\n${{email.body}}`,
    }},
  ],
}};

return {{ json: email }};
"""

# ---------- Code node: Parse AI Response ----------
parse_js = """// Turns the AI's text into clean JSON. If anything goes wrong,
// we DON'T crash: we flag the email for a human instead.
const email = { ...$('Prepare Email').item.json };
delete email.requestBody;
const res = $input.item.json;

const CATEGORIES = ['order_status','product_question','shipping_question','refund_return','complaint','business','spam','other'];
let ai = null;
let error = '';

try {
  const text = String((res.choices && res.choices[0] && res.choices[0].message && res.choices[0].message.content) || '').trim();
  const match = text.match(/\\{[\\s\\S]*\\}/);
  ai = JSON.parse(match ? match[0] : text);
} catch (err) {
  error = res.error ? JSON.stringify(res.error).slice(0, 300) : String(err).slice(0, 300);
}

if (!ai || !CATEGORIES.includes(ai.category)) {
  ai = {
    category: 'other', urgency: 'high', sentiment: 'neutral',
    customer_name: email.from_name, order_number: '',
    summary: 'AI could not process this email, please check it manually.',
    needs_human: true, draft_reply: '',
  };
  error = error || 'Invalid AI output';
}

return { json: {
  ...email,
  category: ai.category,
  urgency: ['low','medium','high'].includes(ai.urgency) ? ai.urgency : 'medium',
  sentiment: ai.sentiment || 'neutral',
  customer_name: ai.customer_name || email.from_name,
  order_number: ai.order_number || '',
  summary: ai.summary || '',
  needs_human: ai.needs_human === true,
  draft_reply: ai.draft_reply || '',
  ai_error: error,
}};
"""

# ---------- Code node: Build Log Row ----------
log_row_js = """// One clean row for the Google Sheet + decide if the owner gets an alert.
const d = $('Parse AI Response').item.json;
let draft_status = 'skipped (spam)';
if (d.category !== 'spam') {
  draft_status = $input.item.json.error ? 'FAILED' : (d.draft_reply ? 'created' : 'empty');
}

return { json: {
  processed_at: new Date().toISOString(),
  from_email: d.from_email,
  customer_name: d.customer_name,
  subject: d.subject,
  category: d.category,
  urgency: d.urgency,
  sentiment: d.sentiment,
  order_number: d.order_number,
  summary: d.summary,
  needs_human: d.needs_human ? 'yes' : 'no',
  draft_status,
  ai_error: d.ai_error,
  alert: d.category !== 'spam' && (d.urgency === 'high' || d.needs_human === true),
}};
"""

alert_message = (
    "=An email needs your attention.\n\n"
    "From: {{ $('Build Log Row').item.json.customer_name }} ({{ $('Build Log Row').item.json.from_email }})\n"
    "Subject: {{ $('Build Log Row').item.json.subject }}\n"
    "Category: {{ $('Build Log Row').item.json.category }} | Urgency: {{ $('Build Log Row').item.json.urgency }}\n"
    "Order: {{ $('Build Log Row').item.json.order_number || '-' }}\n\n"
    "Summary: {{ $('Build Log Row').item.json.summary }}\n\n"
    "Draft reply status: {{ $('Build Log Row').item.json.draft_status }} (check Drafts in the support inbox)"
)

nodes = [
    {
        "parameters": {
            "pollTimes": {"item": [{"mode": "everyMinute"}]},
            "simple": False,
            "filters": {"labelIds": ["INBOX"], "readStatus": "unread"},
            "options": {},
        },
        "id": "a1000000-0000-4000-8000-000000000001",
        "name": "New Email (Gmail)",
        "type": "n8n-nodes-base.gmailTrigger",
        "typeVersion": 1.2,
        "position": [0, 300],
    },
    {
        "parameters": {"mode": "runOnceForEachItem", "jsCode": prepare_email_js},
        "id": "a1000000-0000-4000-8000-000000000002",
        "name": "Prepare Email",
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": [220, 300],
    },
    {
        "parameters": {
            "method": "POST",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "authentication": "predefinedCredentialType",
            "nodeCredentialType": "groqApi",
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify($json.requestBody) }}",
            "options": {"timeout": 60000},
        },
        "id": "a1000000-0000-4000-8000-000000000003",
        "name": "AI: Classify + Draft Reply",
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": [440, 300],
        "retryOnFail": True,
        "maxTries": 3,
        "waitBetweenTries": 3000,
        "onError": "continueRegularOutput",
    },
    {
        "parameters": {"mode": "runOnceForEachItem", "jsCode": parse_js},
        "id": "a1000000-0000-4000-8000-000000000004",
        "name": "Parse AI Response",
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": [660, 300],
    },
    {
        "parameters": {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                "conditions": [{
                    "id": "c1000000-0000-4000-8000-000000000001",
                    "leftValue": "={{ $json.category }}",
                    "rightValue": "spam",
                    "operator": {"type": "string", "operation": "equals"},
                }],
                "combinator": "and",
            },
            "options": {},
        },
        "id": "a1000000-0000-4000-8000-000000000005",
        "name": "Is Spam?",
        "type": "n8n-nodes-base.if",
        "typeVersion": 2,
        "position": [880, 300],
    },
    {
        "parameters": {
            "resource": "draft",
            "subject": "={{ $json.subject.toLowerCase().startsWith('re:') ? $json.subject : 'Re: ' + $json.subject }}",
            "emailType": "text",
            "message": "={{ $json.draft_reply }}",
            "options": {
                "threadId": "={{ $json.thread_id }}",
                "sendTo": "={{ $json.from_email }}",
            },
        },
        "id": "a1000000-0000-4000-8000-000000000006",
        "name": "Save Draft Reply (Gmail)",
        "type": "n8n-nodes-base.gmail",
        "typeVersion": 2.1,
        "position": [1100, 400],
        "onError": "continueRegularOutput",
    },
    {
        "parameters": {"mode": "runOnceForEachItem", "jsCode": log_row_js},
        "id": "a1000000-0000-4000-8000-000000000007",
        "name": "Build Log Row",
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": [1320, 300],
    },
    {
        "parameters": {
            "operation": "append",
            "documentId": {"__rl": True, "mode": "url", "value": "PASTE_YOUR_GOOGLE_SHEET_URL_HERE"},
            "sheetName": {"__rl": True, "mode": "name", "value": "Log"},
            "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": []},
            "options": {},
        },
        "id": "a1000000-0000-4000-8000-000000000008",
        "name": "Log to Google Sheet",
        "type": "n8n-nodes-base.googleSheets",
        "typeVersion": 4.5,
        "position": [1540, 300],
        "onError": "continueRegularOutput",
    },
    {
        "parameters": {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                "conditions": [{
                    "id": "c1000000-0000-4000-8000-000000000002",
                    "leftValue": "={{ $('Build Log Row').item.json.alert }}",
                    "rightValue": "",
                    "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                }],
                "combinator": "and",
            },
            "options": {},
        },
        "id": "a1000000-0000-4000-8000-000000000009",
        "name": "Urgent?",
        "type": "n8n-nodes-base.if",
        "typeVersion": 2,
        "position": [1760, 300],
    },
    {
        "parameters": {
            "resource": "message",
            "operation": "send",
            "sendTo": "YOUR_PERSONAL_EMAIL@example.com",
            "subject": "=🚨 Urgent email: {{ $('Build Log Row').item.json.subject }}",
            "emailType": "text",
            "message": alert_message,
            "options": {"appendAttribution": False},
        },
        "id": "a1000000-0000-4000-8000-000000000010",
        "name": "Alert Owner (Email)",
        "type": "n8n-nodes-base.gmail",
        "typeVersion": 2.1,
        "position": [1980, 200],
        "onError": "continueRegularOutput",
    },
    {
        "parameters": {
            "resource": "message",
            "operation": "markAsRead",
            "messageId": "={{ $('Parse AI Response').item.json.message_id }}",
        },
        "id": "a1000000-0000-4000-8000-000000000011",
        "name": "Mark as Read (Gmail)",
        "type": "n8n-nodes-base.gmail",
        "typeVersion": 2.1,
        "position": [1760, 520],
        "onError": "continueRegularOutput",
    },
]

connections = {
    "New Email (Gmail)": {"main": [[{"node": "Prepare Email", "type": "main", "index": 0}]]},
    "Prepare Email": {"main": [[{"node": "AI: Classify + Draft Reply", "type": "main", "index": 0}]]},
    "AI: Classify + Draft Reply": {"main": [[{"node": "Parse AI Response", "type": "main", "index": 0}]]},
    "Parse AI Response": {"main": [[{"node": "Is Spam?", "type": "main", "index": 0}]]},
    "Is Spam?": {"main": [
        [{"node": "Build Log Row", "type": "main", "index": 0}],            # true  -> spam, skip draft
        [{"node": "Save Draft Reply (Gmail)", "type": "main", "index": 0}],  # false -> draft reply
    ]},
    "Save Draft Reply (Gmail)": {"main": [[{"node": "Build Log Row", "type": "main", "index": 0}]]},
    "Build Log Row": {"main": [[{"node": "Log to Google Sheet", "type": "main", "index": 0}]]},
    "Log to Google Sheet": {"main": [[
        {"node": "Urgent?", "type": "main", "index": 0},
        {"node": "Mark as Read (Gmail)", "type": "main", "index": 0},  # never process the same email twice
    ]]},
    "Urgent?": {"main": [
        [{"node": "Alert Owner (Email)", "type": "main", "index": 0}],
        [],
    ]},
}

workflow = {
    "name": "AI Email Assistant (Threadline demo store)",
    "nodes": nodes,
    "connections": connections,
    "settings": {"executionOrder": "v1"},
    "pinData": {},
}

out = ROOT / "workflow" / "ai_email_assistant.json"
out.write_text(json.dumps(workflow, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"Wrote {out}  ({len(nodes)} nodes, model={MODEL})")
