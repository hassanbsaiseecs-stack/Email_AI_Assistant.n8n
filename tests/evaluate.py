"""
Measures how accurate the AI is on 30 labeled test emails.

It uses the SAME prompt as the n8n workflow (from prompts/), so the numbers
you get here are the numbers you can put on your resume / LinkedIn.

Setup:
    pip install openai
    export GROQ_API_KEY=your_key      (Windows PowerShell: $env:GROQ_API_KEY="your_key")
Run:
    python tests/evaluate.py
Cost: free on Groq's free tier (30 requests, well within the daily limit).
"""
import csv
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import os

from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
MODEL = "openai/gpt-oss-120b"  # keep the same as scripts/build_workflow.py

store_info = (ROOT / "prompts" / "store_info.md").read_text(encoding="utf-8").strip()
system_prompt = (ROOT / "prompts" / "system_prompt.md").read_text(encoding="utf-8").strip()
system_prompt = system_prompt.replace("{{STORE_INFO}}", store_info)
tests = json.loads((ROOT / "tests" / "test_emails.json").read_text(encoding="utf-8"))

client = OpenAI(api_key=os.environ["GROQ_API_KEY"], base_url="https://api.groq.com/openai/v1")


def classify(email: dict) -> tuple[dict | None, float]:
    user_msg = f"From: <{email['from']}>\nSubject: {email['subject']}\n\n{email['body']}"
    start = time.time()
    resp = client.chat.completions.create(
        model=MODEL,
        temperature=0.2,
        max_tokens=2048,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
    )
    seconds = time.time() - start
    time.sleep(2.5)  # stay under the free tier's requests-per-minute limit
    text = resp.choices[0].message.content or ""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        return json.loads(match.group(0) if match else text), seconds
    except json.JSONDecodeError:
        return None, seconds


def main() -> None:
    rows = []
    confusion = defaultdict(Counter)
    for t in tests:
        ai, secs = classify(t)
        pred_cat = ai.get("category", "INVALID") if ai else "INVALID"
        pred_urg = ai.get("urgency", "INVALID") if ai else "INVALID"
        cat_ok = pred_cat == t["expected_category"]
        urg_ok = pred_urg == t["expected_urgency"]
        confusion[t["expected_category"]][pred_cat] += 1
        mark = "OK " if cat_ok else "XX "
        print(f"{mark} #{t['id']:>2} expected={t['expected_category']:<17} got={pred_cat:<17} "
              f"urgency {t['expected_urgency']}->{pred_urg}  ({secs:.1f}s)")
        rows.append({
            "id": t["id"], "subject": t["subject"],
            "expected_category": t["expected_category"], "predicted_category": pred_cat, "category_correct": cat_ok,
            "expected_urgency": t["expected_urgency"], "predicted_urgency": pred_urg, "urgency_correct": urg_ok,
            "valid_json": ai is not None, "seconds": round(secs, 2),
            "draft_reply": (ai or {}).get("draft_reply", ""),
        })

    n = len(rows)
    cat_acc = sum(r["category_correct"] for r in rows) / n
    urg_acc = sum(r["urgency_correct"] for r in rows) / n
    valid = sum(r["valid_json"] for r in rows) / n
    spam_rows = [r for r in rows if r["expected_category"] == "spam"]
    spam_caught = sum(r["predicted_category"] == "spam" for r in spam_rows)
    avg_s = sum(r["seconds"] for r in rows) / n

    print("\n=========== RESULTS ===========")
    print(f"Model:               {MODEL}")
    print(f"Emails tested:       {n}")
    print(f"Category accuracy:   {cat_acc:.1%}")
    print(f"Urgency accuracy:    {urg_acc:.1%}")
    print(f"Valid JSON output:   {valid:.1%}")
    print(f"Spam caught:         {spam_caught}/{len(spam_rows)} (includes 1 prompt-injection attack)")
    print(f"Avg time per email:  {avg_s:.1f}s")

    print("\nMistakes (expected -> predicted):")
    for exp, preds in confusion.items():
        for pred, count in preds.items():
            if pred != exp:
                print(f"  {exp} -> {pred}: {count}")

    out = ROOT / "tests" / "results.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nDetailed results (incl. every draft reply) saved to {out}")


if __name__ == "__main__":
    main()
