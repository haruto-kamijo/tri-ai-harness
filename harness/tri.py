#!/usr/bin/env python3
"""tri-ai-harness：Claude（まとめ役）から Codex・Gemini に仕事を渡し、結果と使った量を台帳に残す。

  tri.py codex  --role deep|impl|collect|check --brief 頼む文.md --cwd 作業フォルダ [--id 名前] [--note Vaultのノート] [--protect パス]
  tri.py gemini --role review|verify|design|digest --brief 頼む文.md --cwd 作業フォルダ [--note Vaultのノート（digest 必須）] [--protect パス]
  tri.py ledger [--since 2026-12-03]              # 台帳のまとめ（回数・トークン・Codex の週の枠の増え方・型の崩れ）
  tri.py claude-tokens <会話の jsonl>...           # Claude Code の会話が使ったトークン（段 3 の比べに使う）

- 呼ぶのは公式の CLI だけ（codex exec・agy -p）。Gemini は API キーを外し、使う人の Google アカウント（agy のログイン）で動かす
- 出力は runs/<日付>-<id>/ に置く（頼む文・生の出力・報告）。Claude が読むのは報告（report.md）だけ
- 台帳は runs/ledger.jsonl。改善のループ（harness/LOOP.md）の材料になる
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import itertools
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
RUNS = POC / "runs"
LEDGER = RUNS / "ledger.jsonl"
TEMPLATES = HERE / "templates"
REFRESH_KOS = pathlib.Path(os.environ["TRI_NOTE_REFRESH"]).expanduser() if os.environ.get("TRI_NOTE_REFRESH") else pathlib.Path("/nonexistent")  # ノートを書いたあとに索引を作り直すスクリプト（任意）

# 役 → (モデル, 考える量)。stage1.md の役割分担どおり
CODEX_ROLES = {
    "deep": ("gpt-6.2-astra", "high"),     # そろった材料で 1 つの問題を深く掘る（xhigh は --effort で。5 時間枠を 1 分に約 3%）
    "impl": ("gpt-6.2-sol", "medium"),     # 決まった実装・計測・スクリプト
    "collect": ("gpt-6.2-sol", "medium"),  # Web から集める（出典の URL 必須）。Claude の枠を逃がすため（契約の話で決めた）
    "check": ("gpt-6.2-sol", "medium"),    # コードの点検。読むだけ（read-only のサンドボックス）
}
READ_ONLY_ROLES = {"check"}
WEB_ROLES = {"collect"}
CWD_SNAPSHOT_LIMIT = 5000
GEMINI_ROLES = {
    "review": "gemini-4-neon-high",        # 筋・抜け・矛盾・不具合の点検。難所は --model gemini-4-carbon-high
    "verify": "gemini-4-neon-high",        # 本命の結論を Web の 1 次資料で別に確かめる（T1 で結論が外れたため。2026-12-05）
    "design": "gemini-4-carbon-high",      # 設計書・計画の深い点検。観点ごとに分けて並べる（別の作業で Astra の見落とし 14 件）
    "digest": "gemini-4-neon-high",        # 長い資料を読み、要点を Vault のノートに書く（Claude の読む量を逃がす）
}
GEMINI_WRITE_ROLES = {"digest"}  # --note のノートだけ書いてよい
# 報告にかならず要る見出し（型の崩れは改善のループのセンサー）
REPORT_SECTIONS = {
    "codex": ["## 結論", "## 結果", "## 困ったこと・確かめていないこと", "## 置き場所"],
    "gemini": ["## 結論", "## 指摘", "## 観点ごとの確かめ"],
    "gemini_verify": ["## 結論", "## 確かめた主張", "## 別の候補"],
    "gemini_design": ["## 結論", "## 指摘", "## 低", "## 観点ごとの確かめ"],
    "gemini_digest": ["## 結論", "## 要点", "## 置き場所", "## 読んでいないところ"],
}


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="microseconds")


def run_dir(rid: str) -> pathlib.Path:
    """runs/<日付>-<id>[-n]/。並べて流しても重ならない（mkdir が失敗したら次の番号）。"""
    RUNS.mkdir(exist_ok=True)
    for n in range(1000):
        d = RUNS / (f"{dt.date.today():%Y%m%d}-{rid}" + (f"-{n}" if n else ""))
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise RuntimeError("runs/ の名前が尽きた")


BIG_FILE = 20 * 1024 * 1024
IDLE_POLL = 30  # 止まりの見張りの間隔（秒）


def snapshot_files(paths, ignored):
    for root in paths:
        candidates = (root,) if root.is_file() else root.rglob("*")
        for f in candidates:
            if f in ignored or (f != root and RUNS in f.parents):  # 並べて流した別の実行の出力は数えない
                continue
            try:
                if f.is_file():
                    yield root, f
            except OSError:
                continue


def snapshot(paths: list[pathlib.Path], *, exclude=None, ignored=(), limit=None,
             skip_loop=False) -> dict[str, str] | None:
    """守るファイルの中身のハッシュ。書き手が確かめの仕掛けを書き換えていないかを見る。"""
    files = snapshot_files(paths, ignored)
    if limit is not None:
        files = list(itertools.islice(files, limit + 1))
        if len(files) > limit:
            return None
    out = {}
    for root, f in files:
        if f == exclude or (f != root and "__pycache__" in f.parts):
            continue
        if skip_loop and f != root and f == HERE / "LOOP.md":
            continue
        try:
            st = f.stat()
            if st.st_size > BIG_FILE:  # 大きいファイルは中身を読まず、大きさと時刻で見る
                out[str(f)] = f"size={st.st_size} mtime={st.st_mtime_ns}"
            else:
                out[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest()
        except OSError:  # 読む途中で消えた・置き換わった・読めない
            continue
    return out


def changed(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def relative_path(path: pathlib.Path) -> str:
    return str(path.relative_to(POC) if path.is_relative_to(POC) else path)


def template(kind: str, agent: str, role: str) -> pathlib.Path:
    """役ごとの型（rules_gemini_verify.md など）があればそれ、無ければ AI ごとの型。"""
    own = TEMPLATES / f"{kind}_{agent}_{role}.md"
    return own if own.exists() else TEMPLATES / f"{kind}_{agent}.md"


def build_prompt(agent: str, role: str, brief: str, note: str | None) -> str:
    common = template("rules", agent, role).read_text()
    report = template("report", agent, role).read_text()
    parts = [brief.strip(), common.strip()]
    if note and agent == "gemini" and role in GEMINI_WRITE_ROLES:
        parts.insert(1, f"## ノートを書く場所\n\n- 下の決まりの形で `{note}` に Markdown で書く。"
                     "frontmatter に `source: gemini` を付ける。報告の「置き場所」にノートのパスを書く。")
    elif note and agent == "codex":
        parts.append(f"## 結果の全文を書く場所\n\n- `{note}` に Markdown で書く。"
                     "頭に 3 行の結論を置き、見出し 1 つに主張 1 つで 40〜60 行までにまとめる。"
                     "機械の生の出力は書かない。frontmatter に `source: codex` を付ける。"
                     "報告の「置き場所」にノートのパスを書く。")
    parts.append(report.strip())
    return "\n\n".join(parts) + "\n"


MAX_REPORT_LINES = 45  # 型は 40 行まで。少しの超えは許す
MAX_REPORT_LINES_ROLE = {"design": 60}  # 深い点検は「低」の件名も 1 行ずつ残す（別の作業の教訓）


def check_report(agent: str, text: str, role: str = "") -> list[str]:
    """報告の型の崩れ（欠けた見出し・長すぎ）。台帳に残し、改善のループで見る。"""
    lines = [l.strip() for l in text.splitlines()]
    out = [s for s in REPORT_SECTIONS.get(f"{agent}_{role}", REPORT_SECTIONS[agent]) if s not in lines]
    limit = MAX_REPORT_LINES_ROLE.get(role, MAX_REPORT_LINES)
    if len(lines) > limit:
        out.append(f"{limit} 行超え")
    return out


def append_ledger(rec: dict) -> None:
    RUNS.mkdir(exist_ok=True)
    with LEDGER.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class RunSignals:
    """終了シグナルを子の停止と台帳の追記につなぐ。"""

    def __init__(self):
        self.exit_code = None
        self.waiting = False

    def __enter__(self):
        self.previous = {sig: signal.signal(sig, self.interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
        return self

    def __exit__(self, *exc):
        for sig, handler in self.previous.items():
            signal.signal(sig, handler)

    def interrupt(self, sig, frame):
        self.exit_code = self.exit_code or 128 + sig
        # 起動と後処理の間は予約だけし、子のハンドルや台帳を失わないようにする。
        if self.waiting:
            self.waiting = False
            raise KeyboardInterrupt

    def run(self, cmd, stderr, *, timeout=None, progress=None, idle=None, **kwargs):
        """子を待つ。progress のファイルが idle 秒伸びなければ「止まっていた」として止め、125 を返す。"""
        if self.exit_code is not None:
            return self.exit_code
        try:
            child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=stderr, start_new_session=True, **kwargs)
        except OSError as e:
            print(f"起動できなかった: {e}", file=stderr)
            return 127
        stalled = False
        try:
            self.waiting = True
            if self.exit_code is None:
                if not (progress and idle):
                    return child.wait(timeout=timeout)
                start = last = time.monotonic()
                size = -1
                while True:
                    try:
                        return child.wait(timeout=min(IDLE_POLL, idle))
                    except subprocess.TimeoutExpired:
                        pass
                    t = time.monotonic()
                    if timeout is not None and t - start > timeout:
                        raise subprocess.TimeoutExpired(cmd, timeout)
                    cur = progress.stat().st_size if progress.exists() else 0
                    if cur != size:
                        size, last = cur, t
                    elif t - last > idle:
                        print(f"止まっていた（{round(idle / 60)} 分、出力が伸びなかった）", file=stderr)
                        stalled = True
                        break
        except KeyboardInterrupt:
            self.exit_code = self.exit_code or 130
        except subprocess.TimeoutExpired:
            print("時間切れ", file=stderr)
        finally:
            self.waiting = False
            if child.returncode is None or self.exit_code is not None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()
        return self.exit_code or (125 if stalled else 124)


def json_object(line: str | bytes) -> dict | None:
    try:
        value = json.loads(line)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


# ---------------------------------------------------------------- Codex

def quota_percentage(path: pathlib.Path) -> float | None:
    pct = None
    try:
        with path.open("rb") as f:
            for line in f:
                if b'"token_count"' not in line:
                    continue
                value = json_object(line)
                for key in ("payload", "rate_limits", "primary", "used_percent"):
                    value = value.get(key) if isinstance(value, dict) else None
                if isinstance(value, (int, float)):
                    pct = value
    except FileNotFoundError:
        pass
    return pct


def codex_quota_now() -> float | None:
    """いちばん新しい Codex の記録にある週の枠の使用率（%）。"""
    files = []
    for f in glob.glob(str(pathlib.Path.home() / ".codex/sessions/*/*/*/*.jsonl")):
        try:
            files.append((os.path.getmtime(f), f))
        except FileNotFoundError:
            continue
    for _, f in sorted(files, reverse=True)[:5]:
        pct = quota_percentage(pathlib.Path(f))
        if pct is not None:
            return pct
    return None


def codex_events(path: pathlib.Path) -> dict:
    """codex exec --json の出力から、会話の ID とトークンを読む（並べて流しても混ざらない）。"""
    out = {}
    with path.open("rb") as f:
        for line in f:
            e = json_object(line)
            if e is None:
                continue
            if e.get("type") == "thread.started":
                thread_id = e.get("thread_id")
                if isinstance(thread_id, str):
                    out["thread_id"] = thread_id
            elif e.get("type") == "turn.completed":
                u = e.get("usage")
                if isinstance(u, dict) and u:
                    inputs, outputs = u.get("input_tokens", 0), u.get("output_tokens", 0)
                    if isinstance(inputs, int) and isinstance(outputs, int):
                        out["tokens"] = {**u, "total_tokens": inputs + outputs}
    return out


def codex_quota_of(thread_id: str | None) -> float | None:
    """その会話の記録にある、最後の週の枠の使用率（%）。"""
    if not thread_id:
        return None
    pct = None
    for f in glob.glob(str(pathlib.Path.home() / f".codex/sessions/*/*/*/*{thread_id}.jsonl")):
        current = quota_percentage(pathlib.Path(f))
        if current is not None:
            pct = current
    return pct


def cmd_codex(a) -> int:
    with RunSignals() as signals:
        return run_codex(a, signals)


def run_codex(a, signals: RunSignals) -> int:
    model, effort = CODEX_ROLES[a.role]
    model, effort = a.model or model, a.effort or effort
    cwd = str(pathlib.Path(a.cwd).resolve())
    d = run_dir(a.id)
    brief = pathlib.Path(a.brief).read_text()
    prompt = build_prompt("codex", a.role, brief, a.note)
    (d / "prompt.md").write_text(prompt)
    web = ["--search"] if a.role in WEB_ROLES or a.search else []  # Web 検索は codex 本体のオプション（exec の前）
    cmd = ["codex", *web, "exec", "-m", model, "-c", f"model_reasoning_effort={effort}", "-C", cwd, "--json",
           "-o", str(d / "report.md"), "--skip-git-repo-check"]
    if a.role in READ_ONLY_ROLES:
        cmd += ["-s", "read-only"]
    elif a.bypass:
        cmd += ["--dangerously-bypass-approvals-and-sandbox"]
    else:
        cmd += ["-s", "workspace-write"]
    for x in a.add_dir or []:
        cmd += ["--add-dir", x]
    if a.note:
        cmd += ["--add-dir", str(pathlib.Path(a.note).expanduser().resolve().parent)]
    cmd.append(prompt)
    # 確かめの仕掛け（ハーネスと --protect のファイル）は、書き手が触れても台帳に残る
    guarded = ([] if a.allow_harness_edit else [HERE]) + [pathlib.Path(x).resolve() for x in a.protect or []]
    # 教訓はまとめ役が並行して書き足す。
    h0 = snapshot(guarded, skip_loop=True)
    started, t0 = now(), time.monotonic()
    q0 = codex_quota_now()
    print(f"[tri] codex {a.role}（{model}・{effort}）→ {d.relative_to(POC)}", file=sys.stderr)
    with open(d / "events.jsonl", "w") as ev, open(d / "stderr.log", "w") as er:
        rc = signals.run(cmd, stdout=ev, stderr=er, timeout=a.timeout, progress=d / "events.jsonl", idle=a.idle)
    finished, secs = now(), round(time.monotonic() - t0)
    s = codex_events(d / "events.jsonl")
    q1 = codex_quota_of(s.get("thread_id"))
    tampered = [relative_path(pathlib.Path(p)) for p in changed(h0, snapshot(guarded, skip_loop=True))]
    report_path = d / "report.md"
    try:
        report = report_path.read_text(errors="replace")
    except (FileNotFoundError, IsADirectoryError):
        report = ""
    if rc == 0 and not report.strip():
        rc = 1
    missing = check_report("codex", report)
    if a.note and REFRESH_KOS.exists():
        signals.run(["bash", str(REFRESH_KOS)], stderr=sys.stderr)  # 書いたノートをすぐ kos で引けるようにする
    rc = signals.exit_code or rc
    rec = {"ts": finished, "started": started, "id": a.id, "agent": "codex", "role": a.role, "model": model, "effort": effort,
           "cwd": cwd, "secs": secs, "exit": rc, "thread_id": s.get("thread_id"), "tokens": s.get("tokens"),
           "quota_pct_before": q0, "quota_pct_after": q1,
           "report_lines": len(report.splitlines()), "missing_sections": missing, "tampered": tampered,
           "note": a.note, "run_dir": str(d.relative_to(POC))}
    append_ledger(rec)
    print(json.dumps({k: rec[k] for k in ("exit", "secs", "quota_pct_before", "quota_pct_after", "missing_sections",
                                          "tampered")}, ensure_ascii=False), file=sys.stderr)
    if tampered:
        print(f"[tri] 注意：守るファイルが変わった（{', '.join(tampered)}）。報告を信じる前に差分を見ること", file=sys.stderr)
    if report_path.is_file():
        print(report_path)
    return rc


# ---------------------------------------------------------------- Gemini

def cmd_gemini(a) -> int:
    with RunSignals() as signals:
        return run_gemini(a, signals)


def run_gemini(a, signals: RunSignals) -> int:
    model = a.model or GEMINI_ROLES[a.role]
    cwd = pathlib.Path(a.cwd).resolve()
    note = pathlib.Path(a.note).expanduser().resolve() if a.note else None
    d = run_dir(a.id)
    prompt = build_prompt("gemini", a.role, pathlib.Path(a.brief).read_text(), str(note) if note else None)
    (d / "prompt.md").write_text(prompt)
    env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY")}  # API キーの課金にしない（agy のログインの枠で動かす）
    cmd = ["agy", "-p", prompt, "--model", model, "--output-format", "json", "--print-timeout", f"{a.timeout}s"]
    guarded = [HERE, *(pathlib.Path(x).expanduser().resolve() for x in a.protect or [])]
    raw_path, stderr_path = d / "raw.json", d / "stderr.log"
    # ハーネスが子の出力先として開くファイルは差分に入れない。
    snapshot_options = {"exclude": note, "ignored": (raw_path, stderr_path)}
    h0 = snapshot(guarded, **snapshot_options)
    cwd0 = snapshot([cwd], limit=CWD_SNAPSHOT_LIMIT, **snapshot_options)
    note0 = note.stat().st_mtime_ns if note is not None and note.is_file() else None
    started, t0 = now(), time.monotonic()
    print(f"[tri] gemini {a.role}（{model}）→ {d.relative_to(POC)}", file=sys.stderr)
    with raw_path.open("w+b") as raw, stderr_path.open("w") as err:
        rc = signals.run(cmd, cwd=str(cwd), env=env, stdout=raw, stderr=err, timeout=a.timeout + 120)
        finished, secs = now(), round(time.monotonic() - t0)
        raw.seek(0)
        stdout = raw.read().strip()
    tampered = [relative_path(pathlib.Path(p)) for p in changed(h0, snapshot(guarded, **snapshot_options))]
    # 作業フォルダの変化は tampered と分ける。同じフォルダで並べた Codex が書いたものも入るため（再現 D）
    cwd1 = snapshot([cwd], limit=CWD_SNAPSHOT_LIMIT, **snapshot_options) if cwd0 is not None else None
    cwd_changed = [q for q in (relative_path(pathlib.Path(p)) for p in changed(cwd0, cwd1))
                   if q not in tampered] if cwd1 is not None else []
    out = {}
    for cand in itertools.chain((stdout,), reversed(stdout.splitlines())):
        value = json_object(cand)
        if value is not None:
            out = value
            break
    report = out.get("response") if isinstance(out.get("response"), str) else ""
    # 前からあるノートを書き足さずに終えたら、書いたことにしない
    note_exists = note is not None and note.is_file() and note.stat().st_mtime_ns != note0
    if rc == 0 and (out.get("status") != "SUCCESS" or not report.strip() or (note is not None and not note_exists)):
        rc = 1
    (d / "report.md").write_text(report)
    missing = check_report("gemini", report, a.role)
    if note_exists and REFRESH_KOS.exists():
        signals.run(["bash", str(REFRESH_KOS)], stderr=sys.stderr)
    rc = signals.exit_code or rc
    usage = out.get("usage")
    rec = {"ts": finished, "started": started, "id": a.id, "agent": "gemini", "role": a.role, "model": model,
           "cwd": str(cwd), "secs": secs, "exit": rc, "status": out.get("status"),
           "tokens": usage if isinstance(usage, dict) else None,
           "conversation_id": out.get("conversation_id"), "report_lines": len(report.splitlines()),
           "missing_sections": missing, "tampered": tampered, "cwd_changed": cwd_changed,
           "note": str(note) if note else None,
           "run_dir": str(d.relative_to(POC))}
    if cwd1 is None:
        rec["cwd_snapshot"] = "skipped"
    append_ledger(rec)
    print(json.dumps({k: rec[k] for k in ("exit", "status", "secs", "missing_sections", "tampered", "cwd_changed")},
                     ensure_ascii=False),
          file=sys.stderr)
    print(d / "report.md")
    return rc


# ---------------------------------------------------------------- 台帳・Claude のトークン

def cmd_ledger(a) -> int:
    if not LEDGER.exists():
        print("台帳は空")
        return 0
    rows = []
    with LEDGER.open("rb") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json_object(line)
            if row is None:
                print(f"（台帳の {i} 行目は壊れているので飛ばした）", file=sys.stderr)
            else:
                rows.append(row)
    rows = [r for r in rows if r["ts"][:10] >= (a.since or "")]
    by = {}
    for r in rows:
        k = (r["agent"], r.get("model"))
        b = by.setdefault(k, {"回数": 0, "失敗": 0, "型の崩れ": 0, "書き換え": 0, "秒": 0, "トークン": 0})
        b["回数"] += 1
        b["失敗"] += r["exit"] != 0
        b["型の崩れ"] += bool(r.get("missing_sections"))
        b["書き換え"] += bool(r.get("tampered"))
        b["秒"] += r["secs"]
        b["トークン"] += (r.get("tokens") or {}).get("total_tokens", 0)
    print("| AI | モデル | 回数 | 失敗 | 型の崩れ | 書き換え | 秒 | トークン |\n|---|---|---|---|---|---|---|---|")
    for (ag, m), b in by.items():
        print(f"| {ag} | {m} | {b['回数']} | {b['失敗']} | {b['型の崩れ']} | {b['書き換え']} | {b['秒']} | {b['トークン']:,} |")
    # Codex の週の枠は全員で 1 つ。並べて流すと 1 回ごとの差は重なるので、足さずに最初と最後の差で見る
    q = [r for r in rows if r["agent"] == "codex"]
    before = [r for r in q if r.get("quota_pct_before") is not None]
    after = [r for r in q if r.get("quota_pct_after") is not None]
    if before and after:
        first = min(before, key=ledger_start)
        last = max(reversed(after), key=lambda r: dt.datetime.fromisoformat(r["ts"]))
        print(f"\nCodex の週の枠：{first['quota_pct_before']:.0f}% → {last['quota_pct_after']:.0f}%"
              f"（この間の Codex 以外の使用も含む。週の切り替わりをまたぐと正しくない）")
    return 0


def ledger_start(row: dict) -> dt.datetime:
    if row.get("started"):
        return dt.datetime.fromisoformat(row["started"])
    return dt.datetime.fromisoformat(row["ts"]) - dt.timedelta(seconds=row["secs"])


def cmd_claude_tokens(a) -> int:
    tot = {}
    for f in a.files:
        for line in pathlib.Path(f).read_bytes().splitlines():
            d = json_object(line)
            if d is None:
                continue
            m = d.get("message") or {}
            u = m.get("usage")
            if d.get("type") != "assistant" or not u:
                continue
            t = tot.setdefault(m.get("model", "?"), {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "応答": 0})
            t["input"] += u.get("input_tokens", 0)
            t["cache_write"] += u.get("cache_creation_input_tokens", 0)
            t["cache_read"] += u.get("cache_read_input_tokens", 0)
            t["output"] += u.get("output_tokens", 0)
            t["応答"] += 1
    print(json.dumps(tot, ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, roles in (("codex", CODEX_ROLES), ("gemini", GEMINI_ROLES)):
        p = sub.add_parser(name)
        p.add_argument("--role", choices=list(roles), required=True)
        p.add_argument("--brief", required=True, help="頼む文（templates/brief_*.md の型で書く）")
        p.add_argument("--cwd", required=True, help="作業フォルダ")
        p.add_argument("--id", default=name)
        p.add_argument("--model")
        note_help = "Vault のノートのパス（digest のみ、必須）" if name == "gemini" else "結果を書かせる Vault のノートのパス"
        p.add_argument("--note", help=note_help)
        p.add_argument("--protect", action="append", help="守るファイルやフォルダ（変わったら台帳の tampered に出る）")
        if name == "codex":
            p.add_argument("--effort")
            p.add_argument("--add-dir", action="append")
            p.add_argument("--bypass", action="store_true", help="サンドボックスを外す（.git を書く・localhost の試験が要るとき。頼む文で範囲を縛る）")
            p.add_argument("--search", action="store_true", help="Web 検索を使わせる（collect は既定で使う）")
            p.add_argument("--allow-harness-edit", action="store_true", help="ハーネス自体を直させるとき（守りの確かめを外す）")
            p.add_argument("--timeout", type=int, default=3600, help="秒。超えたら止めて exit 124")
            p.add_argument("--idle", type=int, default=1200, help="秒。events.jsonl がこの間伸びなければ止まったとみなして止め、exit 125（0 で見張らない）")
        else:
            p.add_argument("--timeout", type=int, default=1800)
    p = sub.add_parser("ledger")
    p.add_argument("--since")
    p = sub.add_parser("claude-tokens")
    p.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd in ("codex", "gemini"):
        try:
            text = pathlib.Path(a.brief).read_text()
        except OSError as e:
            ap.error(f"頼む文を読めない: {e}")
        # 型のコメントと見出しだけの頼む文は、空と同じ（wb-0221 で空のまま Codex が走った）
        body = [l for l in re.sub(r"<!--.*?-->", "", text, flags=re.S).splitlines() if l.strip() and not l.lstrip().startswith("#")]
        if not body:
            ap.error(f"頼む文が空（見出ししか無い）: {a.brief}")
    if a.cmd == "gemini":
        if a.role in GEMINI_WRITE_ROLES and not a.note:
            ap.error(f"--role {a.role} には --note が要る")
        if a.role not in GEMINI_WRITE_ROLES and a.note is not None:
            ap.error("--note は --role digest でのみ使える")
    return {"codex": cmd_codex, "gemini": cmd_gemini, "ledger": cmd_ledger, "claude-tokens": cmd_claude_tokens}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
