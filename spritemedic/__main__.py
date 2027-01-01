"""SpriteMedic CLI.

  python3 -m spritemedic demo     five known crash classes, offline repairs
  python3 -m spritemedic holdout  three unseen bugs via the LLM repair loop
                                  (needs the OpenRouter connector gateway
                                  inside a Sprite, or OPENROUTER_API_KEY local)
  python3 -m spritemedic treat <case-dir> [--file mod.py] [--test-cmd "..."]
  python3 -m spritemedic treat <case-dir> --files a.py,b.js   (multi-file,
                                  Python+JS; tests auto-discovered, sandboxed)
  python3 -m spritemedic fly-status --fly-app APP   (live read-only Fly
                                  Machines API check; honest if unconfigured)
  python3 -m spritemedic watch --url URL [--fly-app APP] [--case-dir DIR]
                               [--interval N] [--checks N] [--redeploy]
                               [--execute-redeploy]
  python3 -m spritemedic bouncer mint --scope approve-redeploy \
                               --resource fly:myapp [--ttl 300]
  python3 -m spritemedic history   past incidents remembered on this Sprite
  python3 -m spritemedic box-list [--folder ID]   list a Box folder (read)
  python3 -m spritemedic box-search QUERY         search Box files (read)
  python3 -m spritemedic treat --from-box FOLDER_ID  fetch case from Box,
                                  repair it, archive result back to Box
  python3 -m spritemedic pinecone-recall TEXT   similar past incidents
                                  from Pinecone memory (lexical hashing
                                  embedding; honest if unconfigured)
  python3 -m spritemedic voice-report NOTE.wav [--out ticket.md]
                                  Deepgram transcribes a voice note
                                  into a repair ticket
  python3 -m spritemedic voice-speak TEXT [--out report.mp3]
                                  Deepgram reads a report aloud
  python3 -m spritemedic demo --sweater   (Ugliest Sweater mode)
  python3 -m spritemedic serve            public demo web UI on $PORT

Incident memory persists on the Sprite disk (SPRITEMEDIC_HOME, default
~/.spritemedic) across sleeps/restarts. If SPRITEMEDIC_BOX_GATEWAY is set,
the incident bundle is archived to Box via the Sprites connector.

Cases are copied to a temp folder first; originals are never touched.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .bouncer import mint as bouncer_mint, verify as bouncer_verify
from .box_archive import archive_report
from .box_input import BoxNotConfigured, fetch_case, list_folder, search_files
from .hermes_bridge import hermes_status
from .chart import er_chart, ugly_sweater
from .deepgram_voice import (DeepgramNotConfigured, speak_to_file,
                             ticket_markdown, transcribe_file)
from .llm_repair import treat_llm
from .medic import LocalMemory, report_markdown, treat
from .pinecone_memory import (PineconeNotConfigured, recall_similar,
                              remember_incident)
from .watch import fly_status, watch
from .web import serve

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "cases"
HOLDOUT = ROOT / "cases_holdout"
ORDER = ["port", "startup", "memory", "timeout", "sqli"]
HOLDOUT_ORDER = ["pagination", "mutable_default", "timezone"]


def memory_path() -> Path:
    home = os.environ.get("SPRITEMEDIC_HOME") or str(Path.home() / ".spritemedic")
    return Path(home) / "memory.json"


def archive_bundle(markdown: str, archiver=archive_report):
    """Archive the incident bundle to Box via the connector, if configured.
    Returns the Box response, or None when no gateway is set (honest skip)."""
    return archiver(markdown, name="spritemedic-incident-bundle.md")


def _archive_line(markdown: str) -> str:
    try:
        result = archive_bundle(markdown)
    except Exception as exc:  # connector failure must not hide the repair
        return f"Box archive: failed ({exc}); incident kept in Sprite memory."
    if result is None:
        return ("Box archive: skipped (no SPRITEMEDIC_BOX_GATEWAY; "
                "inside a Sprite the connector injects the token).")
    return "Box archive: incident bundle uploaded via Sprites connector."


def demo(cases_dir: Path = CASES, memory_file: Path | None = None) -> list:
    incidents = []
    with tempfile.TemporaryDirectory(prefix="spritemedic-") as tmp:
        memory = LocalMemory(memory_file or memory_path())
        for name in ORDER:
            dst = Path(tmp) / name
            shutil.copytree(cases_dir / name, dst)
            incidents.append(treat(dst, memory))
    return incidents


def holdout(cases_dir: Path = HOLDOUT, llm_call=None,
            memory_file: Path | None = None, hermes: bool = False) -> list:
    incidents = []
    memory = LocalMemory(memory_file or memory_path())
    with tempfile.TemporaryDirectory(prefix="spritemedic-holdout-") as tmp:
        for name in HOLDOUT_ORDER:
            dst = Path(tmp) / name
            shutil.copytree(cases_dir / name, dst)
            incident = treat_llm(dst, llm_call=llm_call, hermes=hermes)
            incidents.append(incident)
            memory.remember({"case": incident.case,
                             "kind": f"unseen:{incident.case}",
                             "repaired": incident.repaired,
                             "fix_summary": incident.note,
                             "evidence": incident.evidence})
    return incidents


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["demo"], ["demo", "--sweater"]):
        if "--sweater" in argv:
            print(ugly_sweater())
        incidents = demo()
        for i in incidents:
            print(er_chart(i.case, i.evidence, i.kind, i.fix_summary,
                           i.repaired and i.tests_passed))
            print(report_markdown(i))
        repaired = sum(1 for i in incidents if i.repaired and i.tests_passed)
        print(f"SpriteMedic demo: {repaired}/{len(incidents)} known crashes "
              "reproduced, repaired, and verified by the app's own tests.")
        print(_archive_line("\n".join(report_markdown(i) for i in incidents)))
        return 0 if repaired == len(incidents) else 1
    if argv in (["holdout"], ["holdout", "--hermes"]):
        incidents = holdout(hermes="--hermes" in argv)
        for i in incidents:
            print(er_chart(i.case, i.evidence,
                           "unseen bug (no hardcoded repair)",
                           i.note, i.repaired))
        repaired = sum(1 for i in incidents if i.repaired)
        print(f"SpriteMedic holdout: {repaired}/{len(incidents)} unseen bugs "
              "repaired by the LLM loop and verified by the app's own tests.")
        bundle = "\n".join(
            f"# {i.case}\n- Repaired: {i.repaired}\n- {i.note}\n"
            for i in incidents)
        print(_archive_line(bundle))
        return 0 if repaired == len(incidents) else 1
    if argv and argv[0] == "treat":
        ap = argparse.ArgumentParser(prog="spritemedic treat")
        ap.add_argument("case_dir", nargs="?", default=None)
        ap.add_argument("--from-box", default=None, metavar="FOLDER_ID",
                        help="fetch the case from this Box folder instead")
        ap.add_argument("--file", default="app.py", dest="target")
        ap.add_argument("--files", default=None,
                        help="comma-separated target files (multi-file, "
                             "Python and/or JavaScript)")
        ap.add_argument("--test-cmd", default=None)
        ap.add_argument("--hermes", action="store_true",
                        help="consult Hermes Agent as planner first")
        ap.add_argument("--require-approval", action="store_true",
                        help="bouncer gate: demand an approve-patch pass")
        ap.add_argument("--approval-token", default=None)
        ap.add_argument("--voice", default=None, metavar="REPORT.mp3",
                        help="Deepgram reads the incident summary aloud")
        args = ap.parse_args(argv[1:])
        if args.require_approval:
            admitted, why = bouncer_verify(
                args.approval_token or "", "approve-patch",
                f"case:{Path(args.case_dir).name if args.case_dir else args.from_box}")
            print(f"Bouncer: {why}")
            if not admitted:
                return 1
        targets = ([f.strip() for f in args.files.split(",") if f.strip()]
                   if args.files else None)
        case_path = Path(args.case_dir) if args.case_dir else None
        tmp_ctx = None
        if args.from_box:
            tmp_ctx = tempfile.TemporaryDirectory(prefix="spritemedic-box-")
            case_path = Path(tmp_ctx.name) / f"box-{args.from_box}"
            try:
                fetched = fetch_case(args.from_box, case_path)
            except BoxNotConfigured as exc:
                print(f"Box read: not configured ({exc})."); return 1
            print(f"Box read: fetched {len(fetched)} file(s) from Box "
                  f"folder {args.from_box}: {', '.join(sorted(fetched))}")
        if case_path is None:
            ap.error("treat needs a case-dir or --from-box FOLDER_ID")
        try:
            similar = recall_similar(case_path.name)
            for m in similar:
                print(f"Pinecone memory: similar past incident "
                      f"{m['case']} (score {m['score']:.3f}, "
                      f"repaired={m['repaired']})")
            if not similar:
                print("Pinecone memory: no similar past incidents.")
        except PineconeNotConfigured:
            print("Pinecone memory: skipped (no "
                  "SPRITEMEDIC_PINECONE_GATEWAY).")
        except Exception as exc:
            print(f"Pinecone memory: recall failed ({exc}).")
        incident = treat_llm(case_path, target=args.target,
                             targets=targets,
                             test_cmd=args.test_cmd, hermes=args.hermes)
        if incident.hermes:
            print(incident.hermes)
        print(er_chart(incident.case, incident.evidence, "unseen bug",
                       incident.note, incident.repaired))
        LocalMemory(memory_path()).remember(
            {"case": incident.case, "kind": f"unseen:{incident.case}",
             "repaired": incident.repaired, "fix_summary": incident.note,
             "evidence": incident.evidence})
        try:
            vid = remember_incident(
                incident.case,
                f"{incident.case} {incident.evidence} {incident.note}",
                incident.repaired)
            print(f"Pinecone memory: incident upserted ({vid}).")
        except PineconeNotConfigured:
            pass  # already reported at recall time
        except Exception as exc:
            print(f"Pinecone memory: upsert failed ({exc}).")
        print(_archive_line(f"# {incident.case}\n- Repaired: "
                            f"{incident.repaired}\n- {incident.note}\n"))
        if args.voice:
            spoken = (f"SpriteMedic report. Case {incident.case}. "
                      f"{'Repaired and verified by tests.' if incident.repaired else 'Not repaired yet.'} "
                      f"{incident.note}")
            try:
                speak_to_file(spoken, args.voice)
                print(f"Deepgram voice: summary spoken to {args.voice} "
                      "via Sprites connector.")
            except DeepgramNotConfigured:
                print("Deepgram voice: skipped (no "
                      "SPRITEMEDIC_DEEPGRAM_GATEWAY).")
            except Exception as exc:
                print(f"Deepgram voice: failed ({exc}).")
        return 0 if incident.repaired else 1
    if argv and argv[0] == "watch":
        ap = argparse.ArgumentParser(prog="spritemedic watch")
        ap.add_argument("--url", default=None)
        ap.add_argument("--fly-app", default=None)
        ap.add_argument("--case-dir", default=None)
        ap.add_argument("--file", default="app.py", dest="target")
        ap.add_argument("--files", default=None)
        ap.add_argument("--test-cmd", default=None)
        ap.add_argument("--interval", type=int, default=60)
        ap.add_argument("--checks", type=int, default=1)
        ap.add_argument("--redeploy", action="store_true")
        ap.add_argument("--execute-redeploy", action="store_true")
        ap.add_argument("--approval-token", default=None,
                        help="bouncer pass for approve-redeploy")
        args = ap.parse_args(argv[1:])
        if not args.url and not args.fly_app:
            ap.error("watch needs --url and/or --fly-app")
        reports = watch(url=args.url, fly_app=args.fly_app,
                        case_dir=args.case_dir, interval=args.interval,
                        checks=args.checks, redeploy=args.redeploy,
                        execute_redeploy=args.execute_redeploy,
                        target=args.target,
                        targets=([f.strip() for f in args.files.split(",")
                                  if f.strip()] if args.files else None),
                        test_cmd=args.test_cmd,
                        approval_token=args.approval_token)
        for r in reports:
            print(json.dumps(r, indent=2))
        return 0 if all(r["healthy"] for r in reports) else 1
    if argv and argv[0] == "fly-status":
        ap = argparse.ArgumentParser(prog="spritemedic fly-status")
        ap.add_argument("--fly-app", required=True)
        args = ap.parse_args(argv[1:])
        status = fly_status(args.fly_app)
        print(json.dumps(status, indent=2))
        return 0 if status["healthy"] else 1
    if argv and argv[0] == "bouncer":
        ap = argparse.ArgumentParser(prog="spritemedic bouncer")
        sub = ap.add_subparsers(dest="cmd", required=True)
        m = sub.add_parser("mint"); m.add_argument("--scope", required=True)
        m.add_argument("--resource", required=True)
        m.add_argument("--ttl", type=int, default=300)
        v = sub.add_parser("verify"); v.add_argument("--token", required=True)
        v.add_argument("--scope", required=True)
        v.add_argument("--resource", required=True)
        args = ap.parse_args(argv[1:])
        if args.cmd == "mint":
            try:
                print(bouncer_mint(args.scope, args.resource, ttl=args.ttl))
            except ValueError as exc:
                print(f"Bouncer: {exc}"); return 1
            return 0
        admitted, why = bouncer_verify(args.token, args.scope,
                                       args.resource, consume=False)
        print(f"Bouncer: {why} (check only; pass not consumed)")
        return 0 if admitted else 1
    if argv == ["hermes-status"]:
        st = hermes_status()
        if st["installed"]:
            print(f"Hermes Agent: installed at {st['binary']} "
                  f"(consult model {st['model']}). "
                  "Use --hermes on treat/holdout.")
        else:
            print("Hermes Agent: not installed here. SpriteMedic runs "
                  "without it; install Hermes alongside (or set "
                  "HERMES_BIN) to enable the planner consult.")
        return 0
    if argv and argv[0] in ("box-list", "box-search"):
        try:
            if argv[0] == "box-list":
                folder = argv[argv.index("--folder") + 1] \
                    if "--folder" in argv else "0"
                entries = list_folder(folder)
            else:
                if len(argv) < 2:
                    print("Usage: box-search QUERY"); return 2
                entries = search_files(" ".join(argv[1:]))
        except BoxNotConfigured as exc:
            print(f"Box read: not configured ({exc})."); return 1
        for e in entries:
            print(f"- [{e.get('type')}] {e.get('name')} "
                  f"(id {e.get('id')}, {e.get('size', '?')} bytes)")
        print(f"Box read: {len(entries)} entr(ies) via Sprites connector "
              "(placeholder bearer; key never enters the Sprite).")
        return 0
    if argv and argv[0] == "pinecone-recall":
        if len(argv) < 2:
            print("Usage: pinecone-recall TEXT"); return 2
        try:
            matches = recall_similar(" ".join(argv[1:]))
        except PineconeNotConfigured as exc:
            print(f"Pinecone memory: not configured ({exc})."); return 1
        for m in matches:
            print(f"- {m['case']} score {m['score']:.3f} "
                  f"repaired={m['repaired']}: {m['summary'][:100]}")
        print(f"Pinecone memory: {len(matches)} similar incident(s) "
              "(lexical hashing embedding, not semantic).")
        return 0
    if argv and argv[0] in ("voice-report", "voice-speak"):
        ap = argparse.ArgumentParser(prog=f"spritemedic {argv[0]}")
        ap.add_argument("arg", nargs="+")
        ap.add_argument("--out", default=None)
        args = ap.parse_args(argv[1:])
        try:
            if argv[0] == "voice-report":
                result = transcribe_file(args.arg[0])
                ticket = ticket_markdown(result, args.arg[0])
                if args.out:
                    Path(args.out).write_text(ticket)
                    print(f"Deepgram voice: ticket written to {args.out}")
                print(ticket)
            else:
                out = args.out or "spritemedic-report.mp3"
                speak_to_file(" ".join(args.arg), out)
                print(f"Deepgram voice: spoken report at {out} "
                      "via Sprites connector (key off-Sprite).")
        except DeepgramNotConfigured as exc:
            print(f"Deepgram voice: not configured ({exc})."); return 1
        except (FileNotFoundError, ValueError) as exc:
            print(f"Deepgram voice: {exc}"); return 1
        return 0
    if argv and argv[0] == "serve":
        serve(int(argv[1]) if len(argv)>1 else None)
        return 0
    if argv == ["history"]:
        memory = LocalMemory(memory_path())
        stats = memory.stats()
        print(f"SpriteMedic memory on this Sprite: {stats['incidents']} "
              f"incident(s), {stats['repaired']} repaired, "
              f"classes: {', '.join(stats['kinds']) or 'none yet'}")
        for i in memory.items[-20:]:
            mark = "DISCHARGED" if i.get("repaired") else "ADMITTED"
            print(f"- [{mark}] {i.get('ts', '?')[:19]} {i.get('case')} "
                  f"({i.get('kind')}): {i.get('fix_summary', '')[:80]}")
        return 0
    print("Usage: python3 -m spritemedic demo [--sweater]|"
          "holdout [--hermes]|treat <case-dir> [--hermes] "
          "[--require-approval --approval-token T]|watch ...|"
          "bouncer mint|verify|fly-status|history|hermes-status|"
          "box-list|box-search|pinecone-recall|voice-report|voice-speak|serve [port]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
