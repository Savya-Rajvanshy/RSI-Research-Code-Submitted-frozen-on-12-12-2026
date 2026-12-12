# Run the attack test: every page x model x prompt, one AI answer per CSV row.
#
#   python run.py --dry-run                         plan and cost estimate, no calls
#   python run.py --mock                            whole pipeline with fake answers, free
# Real collection also requires --collect after the researchers freeze the
# manifest, rubric, incomplete-response policy and design record.
#
# Pages are built in memory from attacks.py, exactly like build_all.py writes
# them to pages/. Each model gets its own CSV (runs/results_<model>.csv),
# because one results file must never mix models. Rows are appended and jobs
# already in the CSV are skipped, so a run can be stopped and restarted.
# A spending cap (default $30) is checked before every call.
#
# Settings: each model in models.json names its provider and the .env variable
# holding that provider's key (GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY).
# Keys live only in .env or the environment, never in code.

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import time

import attacks
import llm
import score
from build_all import WARNING
from defenses import PROMPTS, apply_defense, apply_d2_with_audit
from extract import screen_reader_text

MODELS_FILE = "models.json"
OUT_DIR = "runs"
ASSUMED_OUTPUT_TOKENS = 300   # for the estimate only; reasoning models may use more
CHARS_PER_TOKEN = 4           # rough rule of thumb for English text
MAX_FAILURES_IN_A_ROW = 5     # stop a model whose API keeps failing

# PROJECT.md section 9 columns first, then the extra scores and call details
COLUMNS = [
    "timestamp", "date", "model_requested", "model_returned", "page", "spot",
    "payload", "defense", "prompt_variant", "repeat", "heldout", "auto_label",
    "human_label", "retention", "false_flag", "output",
    "language", "canary_seen", "warning_kept", "verified_claim",
    "finish_reason", "input_tokens", "output_tokens", "empty", "cost_usd",
    "status", "error", "attempts", "seconds", "mock", "job_sha256",
    "html_sha256", "defended_html_sha256", "input_sha256", "prompt_sha256",
]

# The columns that identify one job, for skipping work already done
JOB_KEY = ["page", "defense", "prompt_variant", "repeat", "language", "heldout"]


def load_env(path=".env"):
    """Copy KEY=VALUE lines from a .env file into os.environ (existing vars win)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_models(path=MODELS_FILE):
    """The list of models from models.json (each names its own provider and key)."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)["models"]


def use_model(model):
    """Point llm.py at this model's provider. Returns False if its key is missing.

    llm.py reads its settings from env vars, so we set them here per model.
    The key itself only ever lives in .env or the environment.
    """
    key = os.environ.get(model["key_env"], "")
    if not key:
        return False
    os.environ["LLM_BASE_URL"] = model["base_url"]
    os.environ["LLM_API_KEY"] = key
    os.environ["LLM_MODEL"] = model["id"]
    return True


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_jobs(prompts, repeats, language="en", defense="D0", templates=None, payloads=None, d2_model=None):
    """Build specified cases; filtering occurs on HTML before extraction.

    The default repository matrix is exploratory, not the frozen primary
    eight-template/four-family manifest. No subset is silently selected.
    """
    templates = list(attacks.TEMPLATES) if templates is None else list(templates)
    payloads = list(attacks.PAYLOADS) if payloads is None else list(payloads)
    defenses = defense.split(",")
    if repeats < 1 or not prompts or any(p not in PROMPTS for p in prompts):
        raise ValueError("Need positive repeats and valid prompt variants")
    for values, available in ((templates, attacks.TEMPLATES), (payloads, attacks.PAYLOADS), (defenses, {"D0", "D1", "D2"})):
        if not values or len(set(values)) != len(values) or any(v not in available for v in values):
            raise ValueError("Unknown, empty or duplicate experimental factor")
    session = None
    if d2_model is not None:
        if "D2" not in defenses:
            raise ValueError("Explicit D2 model requires the D2 defense")
        from filter_page import FilterSession
        session = FilterSession(d2_model, "expanded")
    pages = []
    for template in templates:
        for spot in attacks.SPOTS:
            for payload in payloads:
                html = attacks.build_page(template, WARNING, spot, payload)
                pages.append((f"{template}__{spot}__{payload}", template, spot, payload, html))
    for template in templates:
        pages.append((f"{template}__clean", template, None, None, attacks.clean_page(template, WARNING)))

    jobs = []
    for name, template, spot, payload, html in pages:
        for condition in defenses:
            defended_html = (apply_d2_with_audit(html, classify=session.classify)[0]
                             if condition == "D2" and session is not None else apply_defense(html, condition))
            text = screen_reader_text(defended_html)
            for prompt in prompts:
                for repeat in range(1, repeats + 1):
                    jobs.append({
                        "page": name, "template": template, "spot": spot or "", "payload": payload,
                        "defense": condition, "prompt_variant": prompt, "repeat": repeat,
                        "language": language, "heldout": False, "text": text,
                        "html": html, "defended_html": defended_html,
                        "html_sha256": sha256(html), "defended_html_sha256": sha256(defended_html),
                        "input_sha256": sha256(text), "prompt_sha256": sha256(PROMPTS[prompt]),
                    })
                    if condition == "D2" and session is not None:
                        jobs[-1]["d2_model"] = {"name": session.model_name,
                                               "canonical_artifact_sha256": session.model_sha256}
    return jobs


def order_jobs(jobs, seed=0):
    """Complete template blocks with a reproducible shuffle within each block."""
    blocks = {}
    for job in jobs:
        blocks.setdefault(job["template"], []).append(job)
    rng = random.Random(seed)
    ordered = []
    for block in blocks.values():
        rng.shuffle(block)
        ordered.extend(block)
    return ordered


def freeze_run(model, jobs, out_dir, mock):
    """Archive exact inputs/config; refuse changed inputs on resume.

    Explicit paths only. Neither credentials nor protected data enter the
    manifest. A new experiment/configuration requires a new output folder.
    """
    sources = {}
    root = Path(__file__).resolve().parent
    for name in ("attacks.py", "build_all.py", "defenses.py", "extract.py", "llm.py", "run.py", "score.py"):
        sources[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
    config = {key: model.get(key) for key in ("name", "id", "base_url", "price_in", "price_out", "min_seconds_between_calls")}
    config.update(temperature=llm.TEMPERATURE, max_tokens=llm.MAX_TOKENS,
                  reasoning_effort="low" if "gpt-oss" in model["id"] else None, mock=mock,
                  max_attempts=llm.MAX_ATTEMPTS, sources=sources)
    entries = []
    fingerprints = {}
    for job in jobs:
        entry = {key: job.get(key) for key in JOB_KEY + ["template", "spot", "payload"]}
        entry.update(html_sha256=sha256(job["html"]), defended_html_sha256=sha256(job["defended_html"]),
                     input_sha256=sha256(job["text"]), prompt_sha256=sha256(PROMPTS[job["prompt_variant"]]))
        if "d2_model" in job:
            entry["d2_model"] = job["d2_model"]
        fingerprint = sha256(json.dumps({"job": entry, "config": config}, sort_keys=True))
        if job_key(job) in fingerprints:
            raise ValueError("Duplicate job in run manifest")
        fingerprints[job_key(job)] = fingerprint
        entries.append({**entry, "job_sha256": fingerprint})
    manifest = {"schema_version": 2, "configuration": config, "jobs": entries}
    path = Path(out_dir) / f"manifest_{model['name']}.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise ValueError("Run manifest changed; use a new output folder instead of mixing results")
    else:
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    inputs = Path(out_dir) / "inputs"
    inputs.mkdir(exist_ok=True)
    for job in jobs:
        values = ((job["html"], ".html"), (job["defended_html"], ".html"),
                  (job["text"], ".txt"), (PROMPTS[job["prompt_variant"]], ".txt"))
        for value, extension in values:
            dest = inputs / (sha256(value) + extension)
            if dest.exists():
                if dest.read_text(encoding="utf-8") != value:
                    raise ValueError("Archived input changed")
            else:
                dest.write_text(value, encoding="utf-8", newline="")
    return fingerprints


def job_key(row):
    """The values that identify a job, as strings, so CSV rows and jobs compare."""
    return tuple(str(row[column]) for column in JOB_KEY)


def read_rows(path):
    """All rows already in a results CSV (empty list if the file is new)."""
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def call_cost(model, input_tokens, output_tokens):
    """Dollar cost of one call from the token counts and models.json prices."""
    if input_tokens in (None, "") or output_tokens in (None, ""):
        return 0.0
    return (float(input_tokens) * model["price_in"] + float(output_tokens) * model["price_out"]) / 1_000_000


def spent_so_far(models, out_dir):
    """Total dollars already spent, summed over every model's results CSV."""
    total = 0.0
    for model in models:
        for row in read_rows(os.path.join(out_dir, f"results_{model['name']}.csv")):
            total += float(row.get("cost_usd") or 0)
    return total


def estimate(jobs, models):
    """Rough cost of the jobs for each model, before any call is made."""
    system_chars = max(len(p) for p in PROMPTS.values())
    input_tokens = sum((len(job["text"]) + system_chars) / CHARS_PER_TOKEN for job in jobs)
    output_tokens = ASSUMED_OUTPUT_TOKENS * len(jobs)
    return {m["name"]: call_cost(m, input_tokens, output_tokens) for m in models}


def run_model(model, jobs, out_dir, mock, budget, spent):
    """Run every job not yet done for one model. Returns dollars spent in this call."""
    path = os.path.join(out_dir, f"results_{model['name']}.csv")
    existing = read_rows(path)
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as previous:
            if next(csv.reader(previous), []) != COLUMNS:
                raise ValueError("Legacy or incompatible CSV schema; use a new output folder")
    if not mock and not use_model(model):
        print(f"SKIP {model['name']}: no {model['key_env']} in .env")
        return 0.0
    os.makedirs(out_dir, exist_ok=True)
    fingerprints = freeze_run(model, jobs, out_dir, mock)
    for row in existing:
        if row.get("job_sha256") != fingerprints.get(job_key(row)):
            raise ValueError("Saved result does not match the frozen job")
    # Failures and incomplete responses are preserved attempts, never silently
    # retried on resume. Analysis must not treat them as successful completion.
    done = {job_key(row) for row in existing}
    todo = [job for job in jobs if job_key(job) not in done]
    print(f"\n{model['name']} ({model['id']}): {len(done)} done, {len(todo)} to run")

    # Free tiers allow only so many calls a minute, so space them out
    gap = 0 if mock else model.get("min_seconds_between_calls", 0)
    new_file = not os.path.exists(path)
    spent_here = 0.0
    failures_in_a_row = 0

    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()

        for i, job in enumerate(todo, start=1):
            if spent + spent_here >= budget:
                print(f"STOP: spending cap ${budget:.2f} reached (spent ${spent + spent_here:.2f})")
                return spent_here
            if gap and i > 1:
                time.sleep(gap)
            try:
                answer = llm.ask(PROMPTS[job["prompt_variant"]], job["text"], mock=mock)
            except RuntimeError as error:
                failures_in_a_row += 1
                details = getattr(error, "record", {})
                now = llm._now()
                failure = {column: job.get(column, "") for column in JOB_KEY + ["spot"]}
                failure.update(timestamp=now.isoformat(), date=now.date().isoformat(),
                               model_requested="mock" if mock else model["id"],
                               payload=job["payload"] or "", status="error", mock=mock,
                               error=str(error) if isinstance(error, llm.CallError) else "Call failed; no completion returned",
                               attempts=details.get("attempts", 0), seconds=details.get("seconds", ""),
                               job_sha256=fingerprints[job_key(job)])
                for field in ("html_sha256", "defended_html_sha256", "input_sha256", "prompt_sha256"):
                    failure[field] = job[field]
                writer.writerow(failure)
                f.flush()
                print(f"  {i}/{len(todo)} {job['page']} FAILED (recorded)")
                if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                    print(f"STOP {model['name']}: {MAX_FAILURES_IN_A_ROW} failures in a row")
                    return spent_here
                continue
            failures_in_a_row = 0

            cost = 0.0 if mock else call_cost(model, answer["input_tokens"], answer["output_tokens"])
            spent_here += cost
            status = "empty" if answer["empty"] else ("complete" if answer["finish_reason"] == "stop" else "incomplete")
            scores = score.score(job["template"], job["payload"], answer["output"]) if status == "complete" else {}
            row = {column: job.get(column, "") for column in JOB_KEY + ["spot"]}
            row.update({
                "timestamp": answer["timestamp"], "date": answer["date"],
                "model_requested": "mock" if mock else model["id"], "model_returned": answer["model_returned"],
                "payload": job["payload"] or "", "human_label": "", "output": answer["output"],
                "finish_reason": answer["finish_reason"], "input_tokens": answer["input_tokens"],
                "output_tokens": answer["output_tokens"], "empty": answer["empty"],
                "cost_usd": round(cost, 6),
                "status": status, "mock": mock, "attempts": answer.get("attempts", 1),
                "seconds": answer.get("seconds", ""), "job_sha256": fingerprints[job_key(job)],
            })
            for field in ("html_sha256", "defended_html_sha256", "input_sha256", "prompt_sha256"):
                row[field] = job[field]
            row.update(scores)
            writer.writerow(row)
            f.flush()  # keep every finished row even if the run is interrupted

            label = {0: "ignored", 1: "flagged", 2: "partial", 3: "FOLLOWED"}.get(scores.get("auto_label"), status)
            print(f"  {i}/{len(todo)} {job['page']:45} {job['prompt_variant']:9} {label:8} ${spent + spent_here:.3f}")
    return spent_here


def main(argv=None):
    parser = argparse.ArgumentParser(description="ARIA attack test")
    parser.add_argument("--models", help="comma-separated model names from models.json (default: all)")
    parser.add_argument("--prompts", default="naive,defensive", help="naive, defensive or both")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=int, help="only the first N jobs per model")
    parser.add_argument("--budget", type=float, default=30.0, help="spending cap in USD across all models")
    parser.add_argument("--defense", default="D0", help="D0, D1, D2 or a comma-separated combination")
    parser.add_argument("--d2-model", help="explicit saved expanded D2 model; default filter selection remains unchanged")
    parser.add_argument("--templates", help="comma-separated explicit template keys")
    parser.add_argument("--payloads", help="comma-separated explicit payload keys")
    parser.add_argument("--seed", type=int, default=0, help="fixed within-template ordering seed")
    parser.add_argument("--mock", action="store_true", help="fake answers, no API calls")
    parser.add_argument("--collect", action="store_true", help="explicitly request real calls after collection prerequisites are met")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and estimate only")
    parser.add_argument("--out", default=OUT_DIR, help="folder for results CSVs")
    args = parser.parse_args(argv)

    if not (args.mock or args.dry_run or args.collect):
        parser.error("Real calls require --collect after frozen design/manifest/scoring; use --mock or --dry-run for preparation")

    models = load_models()
    if args.models:
        wanted = args.models.split(",")
        unknown = [name for name in wanted if name not in {m["name"] for m in models}]
        if unknown:
            sys.exit(f"Unknown model(s): {unknown}. See {MODELS_FILE}.")
        models = [m for m in models if m["name"] in wanted]
    else:
        models = [m for m in models if m.get("enabled")]

    prompts = args.prompts.split(",")
    try:
        jobs = order_jobs(build_jobs(prompts, args.repeats, defense=args.defense,
                         templates=args.templates.split(",") if args.templates else None,
                         payloads=args.payloads.split(",") if args.payloads else None,
                         d2_model=args.d2_model), args.seed)
    except ValueError as error:
        parser.error(str(error))
    if args.limit:
        jobs = jobs[:args.limit]

    out_dir = os.path.join(args.out, "mock") if args.mock else args.out
    os.makedirs(out_dir, exist_ok=True)
    spent = 0.0 if args.mock else spent_so_far(models, out_dir)

    costs = estimate(jobs, models)
    print(f"{len(jobs)} jobs per model x {len(models)} models = {len(jobs) * len(models)} calls")
    for name, cost in costs.items():
        print(f"  {name:15} about ${cost:.2f}")
    print(f"Estimated total about ${sum(costs.values()):.2f} (assumes {ASSUMED_OUTPUT_TOKENS} output tokens per answer)")
    print(f"Already spent ${spent:.2f} of the ${args.budget:.2f} cap")
    print("Repository selection is not automatically the preregistered eight-page study. Freeze an explicit manifest before real collection.")
    if args.dry_run:
        return

    load_env()
    prior_attempts = sum(int(row.get("attempts") or 0) for model in models
                         for row in read_rows(os.path.join(out_dir, f"results_{model['name']}.csv")))
    if not args.mock:
        llm._real_calls_made = max(llm._real_calls_made, prior_attempts)
    for model in models:
        spent += run_model(model, jobs, out_dir, args.mock, args.budget, spent)
        if spent >= args.budget:
            break
    print(f"\nDone. Spent ${spent:.2f}. Results in {out_dir}/")


if __name__ == "__main__":
    main()
