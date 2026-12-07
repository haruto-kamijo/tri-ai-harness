import argparse
import io
import json
import os
import signal
import sys
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import tri


HARNESS = Path(__file__).resolve().parent
TEMPLATES = HARNESS / "templates"


class CheckReportTests(unittest.TestCase):
    def test_returns_missing_headings(self):
        report = "## 結論\n試験は成功。\n\n## 結果\n全件通過。\n"

        self.assertEqual(
            tri.check_report("codex", report),
            ["## 困ったこと・確かめていないこと", "## 置き場所"],
        )
        self.assertEqual(tri.check_report("gemini", report), ["## 指摘", "## 観点ごとの確かめ"])

    def test_returns_empty_list_when_all_headings_are_present(self):
        for agent in ("codex", "gemini"):
            with self.subTest(agent=agent):
                report = (TEMPLATES / f"report_{agent}.md").read_text(encoding="utf-8")
                self.assertEqual(tri.check_report(agent, report), [])


    def test_role_templates_pass_their_own_check(self):
        for role in ("verify", "design", "digest"):
            with self.subTest(role=role):
                report = (TEMPLATES / f"report_gemini_{role}.md").read_text(encoding="utf-8")
                self.assertEqual(tri.check_report("gemini", report, role), [])

    def test_role_headings_are_required(self):
        cases = {
            "verify": ("## 結論\n## 確かめた主張\n", ["## 別の候補"]),
            "design": ("## 結論\n## 指摘\n", ["## 低", "## 観点ごとの確かめ"]),
            "review": ("## 結論\n## 指摘\n", ["## 観点ごとの確かめ"]),
        }
        for role, (report, expected) in cases.items():
            with self.subTest(role=role):
                self.assertEqual(tri.check_report("gemini", report, role), expected)


class BuildPromptTests(unittest.TestCase):
    def test_includes_brief_rules_and_report_template(self):
        brief = "指定した見出しを点検する。"
        for agent, role in (("codex", "impl"), ("gemini", "review")):
            with self.subTest(agent=agent):
                prompt = tri.build_prompt(agent, role, brief, note=None)
                rules = (TEMPLATES / f"rules_{agent}.md").read_text(encoding="utf-8")
                report = (TEMPLATES / f"report_{agent}.md").read_text(encoding="utf-8")

                self.assertIn(brief, prompt)
                self.assertIn(rules.strip(), prompt)
                self.assertIn(report.strip(), prompt)

    def test_uses_role_template_when_present(self):
        prompt = tri.build_prompt("gemini", "verify", "主張を確かめる。", note=None)
        own = (TEMPLATES / "rules_gemini_verify.md").read_text(encoding="utf-8")
        common = (TEMPLATES / "rules_gemini.md").read_text(encoding="utf-8")

        self.assertIn(own.strip(), prompt)
        self.assertNotIn(common.strip(), prompt)

    def test_includes_note_path_when_provided(self):
        note = "notes/試験結果の全文.md"

        prompt = tri.build_prompt("codex", "impl", "報告を書く。", note=note)

        self.assertIn(note, prompt)
        for rule in ("3 行の結論", "見出し 1 つに主張 1 つ", "40〜60 行", "生の出力は書かない", "source: codex"):
            self.assertIn(rule, prompt)

    def test_digest_note_uses_the_role_rules(self):
        note = "/tmp/digest.md"
        prompt = tri.build_prompt("gemini", "digest", "資料を読む。", note=note)

        self.assertIn(f"下の決まりの形で `{note}`", prompt)
        self.assertIn("source: gemini", prompt)
        self.assertNotIn("途中の数字・表・試したことを省かない", prompt)


class SnapshotTests(unittest.TestCase):
    def test_file_removed_during_read_is_omitted(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            removed = root / "removed"
            kept = root / "kept"
            for path in (removed, kept):
                path.touch()
            before = tri.snapshot([root])
            read_bytes = Path.read_bytes

            def read_while_removing(path):
                if path == removed:
                    path.unlink()
                return read_bytes(path)

            with patch.object(Path, "read_bytes", read_while_removing):
                after = tri.snapshot([root])

            self.assertEqual(tri.changed(before, after), [str(removed)])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Path(directory.name) / "ledger.jsonl"
        ledger_patch = patch.object(tri, "LEDGER", self.ledger)
        ledger_patch.start()
        self.addCleanup(ledger_patch.stop)

    def run_ledger(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(tri.cmd_ledger(argparse.Namespace(since=None)), 0)
        return output.getvalue()

    def test_missing_ledger(self):
        self.assertIn("台帳は空", self.run_ledger())

    def test_empty_ledger_file(self):
        self.ledger.touch()

        self.run_ledger()

    def test_two_row_ledger(self):
        first = {
            "ts": "2026-12-03T10:00:00+09:00",
            "agent": "codex",
            "model": "test-model",
            "exit": 0,
            "secs": 2,
        }
        second = {**first, "exit": 1, "secs": 3}
        self.ledger.write_text(
            json.dumps(first) + "\n" + json.dumps(second) + "\n", encoding="utf-8"
        )

        self.assertIn("| codex | test-model | 2 | 1 | 0 | 0 | 5 | 0 |", self.run_ledger())

    def test_uses_quota_samples_ordered_by_start_and_finish(self):
        base = {"agent": "codex", "model": "test-model", "exit": 0, "secs": 60}
        rows = [
            {**base, "started": "2026-12-03T10:02:00+09:00", "ts": "2026-12-03T10:03:00+09:00",
             "quota_pct_before": 20, "quota_pct_after": 21},
            {**base, "started": "2026-12-03T10:00:00+09:00", "ts": "2026-12-03T10:10:00+09:00",
             "quota_pct_before": 10},
            {**base, "ts": "2026-12-03T10:09:00+09:00",
             "quota_pct_before": 25, "quota_pct_after": 26},
            {**base, "ts": "2026-12-03T10:12:00+09:00", "quota_pct_after": 30},
            {**base, "ts": "2026-12-03T10:11:00+09:00", "quota_pct_after": 28},
        ]
        self.ledger.write_text("\n".join(map(json.dumps, rows)) + "\n")
        self.assertIn("10% → 30%", self.run_ledger())

    def test_skips_non_objects_and_invalid_utf8(self):
        self.ledger.write_bytes(b'null\n[]\n"\xff"\n{\n')
        with redirect_stderr(io.StringIO()) as errors:
            self.assertIn("| AI |", self.run_ledger())
        self.assertEqual(len(errors.getvalue().splitlines()), 4)


class CodexOutputTests(unittest.TestCase):
    def test_events_skip_invalid_lines(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            path.write_bytes(b'{"type":"thread.started","thread_id":"test"}\nnull\n[]\n42\n{"broken":\n'
                             b'{"type":"turn.completed","usage":{"input_tokens":2,"output_tokens":3}}\n"\xff"\n')

            self.assertEqual(tri.codex_events(path)["thread_id"], "test")
            self.assertEqual(tri.codex_events(path)["tokens"]["total_tokens"], 5)

    def test_quota_readers_skip_invalid_lines_and_keep_valid_samples(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / ".codex/sessions/2026/12/05/rollout-thread-id.jsonl"
            path.parent.mkdir(parents=True)
            path.write_bytes(b'{"type":"token_count","payload":{"rate_limits":{"primary":{"used_percent":17.5}}}}\n'
                             b'{"type":"token_count","payload":\n{"type":"token_count","bad":"\xff"}\n["token_count"]\n')

            with patch.object(Path, "home", return_value=home):
                self.assertEqual(tri.codex_quota_now(), 17.5)
                self.assertEqual(tri.codex_quota_of("thread-id"), 17.5)


class RunTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.assertFalse(root.is_relative_to(HARNESS))
        self.poc = root / "project"
        self.harness = self.poc / "harness"
        self.harness.mkdir(parents=True)
        self.cwd = self.poc / "work"
        self.cwd.mkdir()
        self.protected = root / "project-other"
        self.protected.mkdir()
        self.brief = root / "brief.md"
        self.brief.write_text("試験")
        runs = self.poc / "runs"
        self.ledger = runs / "ledger.jsonl"
        stack.enter_context(patch.multiple(tri, HERE=self.harness, POC=self.poc, RUNS=runs,
                                           LEDGER=self.ledger, REFRESH_KOS=root / "missing-refresh"))
        stack.enter_context(patch.object(tri, "codex_quota_now", return_value=10))
        stack.enter_context(patch.object(tri, "codex_quota_of", return_value=11))
        self.popen = stack.enter_context(patch.object(tri.subprocess, "Popen"))
        self.killpg = stack.enter_context(patch.object(os, "killpg"))
        stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(io.StringIO()))

    def cli(self, agent, role, *extra, cwd=None):
        args = ["tri.py", agent, "--role", role, "--cwd", str(cwd or self.cwd),
                "--brief", str(self.brief), *extra]
        with patch.object(sys, "argv", args):
            return tri.main()

    def record(self):
        return json.loads(self.ledger.read_text().splitlines()[-1])

    def mock_child(self, effect):
        child = Mock(pid=1234, returncode=None)

        def launch(cmd, **kwargs):
            def wait(**_):
                if self.killpg.called:
                    child.returncode = -signal.SIGKILL
                else:
                    effect(cmd, **kwargs)
                    child.returncode = 0
                return child.returncode

            child.wait.side_effect = wait
            return child

        self.popen.side_effect = launch
        return child

    @staticmethod
    def gemini_output(stdout, status="SUCCESS", report="## 結論\n応答あり"):
        stdout.write(json.dumps({"status": status, "response": report}).encode() + b"\n")

    def test_gemini_checks_all_roots_and_excludes_own_output(self):
        paths = [self.harness / "guard", self.protected / "LOOP.md", self.cwd / "new.md"]
        for path in paths[:2]:
            path.write_text("before")

        def effect(cmd, stdout, **_):
            self.assertEqual(cmd[0], "agy")
            paths[0].unlink()
            for path in paths[1:]:
                path.write_text("after")
            self.gemini_output(stdout)

        self.mock_child(effect)
        self.assertEqual(self.cli("gemini", "review", "--protect", str(self.protected), cwd=self.poc), 0)
        self.assertEqual(set(self.record()["tampered"]), {"harness/guard", str(paths[1])})
        self.assertEqual(self.record()["cwd_changed"], ["work/new.md"])

    def test_cwd_snapshot_limit_checks_both_ends_and_keeps_explicit_protection(self):
        self.assertEqual(tri.CWD_SNAPSHOT_LIMIT, 5000)
        guarded = self.cwd / "guard"
        guarded.touch()
        neighbor = self.cwd / "neighbor"
        neighbor.touch()
        extra = self.cwd / "extra"

        def effect(cmd, stdout, **_):
            guarded.write_text("changed")
            neighbor.write_text("changed")
            extra.touch()
            self.gemini_output(stdout)

        self.mock_child(effect)
        with patch.object(tri, "CWD_SNAPSHOT_LIMIT", 2):
            # ちょうど上限なら取得できる。
            self.assertEqual(len(tri.snapshot([self.cwd], limit=2)), 2)
            for count_before in (2, 3):
                with self.subTest(count_before=count_before):
                    guarded.write_text("before")
                    self.assertEqual(self.cli("gemini", "review", "--protect", str(guarded)), 0)
                    self.assertEqual(self.record()["cwd_snapshot"], "skipped")
                    self.assertEqual(self.record()["tampered"], ["work/guard"])

    def test_gemini_validates_note_at_argument_parse(self):
        cases = [("digest", ())] + [(role, ("--note", "note.md")) for role in ("review", "verify", "design")]
        for role, extra in cases:
            with self.subTest(role=role), self.assertRaises(SystemExit) as raised:
                self.cli("gemini", role, *extra)
            self.assertEqual(raised.exception.code, 2)
        self.popen.assert_not_called()
        self.assertFalse(self.ledger.exists())

    def test_digest_resolves_note_and_excludes_only_that_file(self):
        note = self.cwd / "note.md"
        neighbor = self.cwd / "other" / note.name
        neighbor.parent.mkdir()
        relative_note = os.path.relpath(note)

        def effect(cmd, stdout, **_):
            self.assertIn(f"`{note}`", cmd[2])
            note.write_text("結果")
            neighbor.write_text("別のファイル")
            self.gemini_output(stdout)

        self.mock_child(effect)
        self.assertEqual(self.cli("gemini", "digest", "--note", relative_note), 0)
        self.assertEqual(self.record()["note"], str(note))
        self.assertEqual(self.record()["tampered"], [])
        self.assertEqual(self.record()["cwd_changed"], ["work/other/note.md"])

    def test_digest_requires_note_file(self):
        self.mock_child(lambda cmd, stdout, **_: self.gemini_output(stdout))
        note = self.cwd / "missing.md"
        self.assertEqual(self.cli("gemini", "digest", "--note", str(note)), 1)
        self.assertEqual(self.record()["exit"], 1)
        self.assertEqual(self.record()["note"], str(note))

    def test_codex_requires_nonblank_report(self):
        for report in (None, " \n", "報告"):
            with self.subTest(report=report):
                def effect(cmd, **_):
                    self.assertEqual(cmd[0], "codex")
                    if report is not None:
                        Path(cmd[cmd.index("-o") + 1]).write_text(report)

                self.mock_child(effect)
                expected = 1 if report is None or not report.strip() else 0
                self.assertEqual(self.cli("codex", "check"), expected)
                record = self.record()
                self.assertEqual(record["exit"], expected)
                self.assertLessEqual(record["started"], record["ts"])

    def test_gemini_success_requires_status_and_response(self):
        for status, report, expected in (("ERROR", "一部の応答", 1), (None, "応答", 1), ("SUCCESS", "", 1)):
            with self.subTest(status=status, report=report):
                self.mock_child(lambda cmd, stdout, **_: self.gemini_output(stdout, status, report))
                self.assertEqual(self.cli("gemini", "review"), expected)
                self.assertEqual(self.record()["exit"], expected)
                self.assertEqual(self.record()["status"], status)

    def test_gemini_finds_json_object_among_invalid_lines(self):
        def effect(cmd, stdout, **_):
            os.write(stdout.fileno(), b'log\n{"status":"SUCCESS","response":"ok"}\nnull\n[]\n42\n"\xff"\n')

        self.mock_child(effect)
        self.assertEqual(self.cli("gemini", "review"), 0)
        self.assertEqual(self.record()["status"], "SUCCESS")

    def test_interrupts_kill_and_reap_child_then_record_changes(self):
        watched = self.harness / "guard"
        for agent, role in (("codex", "check"), ("gemini", "review")):
            for event, expected in ((KeyboardInterrupt, 130), (signal.SIGTERM, 143)):
                with self.subTest(agent=agent, event=event):
                    watched.write_text("before")
                    self.killpg.reset_mock()

                    def effect(cmd, **_):
                        watched.write_text("changed")
                        if event is KeyboardInterrupt:
                            raise KeyboardInterrupt
                        signal.raise_signal(event)

                    old_handler = signal.getsignal(signal.SIGTERM)
                    child = self.mock_child(effect)
                    self.assertEqual(self.cli(agent, role), expected)
                    self.assertTrue(self.popen.call_args.kwargs["start_new_session"])
                    self.killpg.assert_called_once_with(child.pid, signal.SIGKILL)
                    self.assertEqual(child.wait.call_count, 2)
                    self.assertEqual(self.record()["exit"], expected)
                    self.assertEqual(self.record()["tampered"], ["harness/guard"])
                    self.assertEqual(signal.getsignal(signal.SIGTERM), old_handler)


class SnapshotScopeTests(unittest.TestCase):
    def test_skips_other_runs_and_hashes_big_files_by_stat(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            runs = root / "runs"
            runs.mkdir()
            (runs / "other.json").write_text("x", encoding="utf-8")
            big = root / "big.bin"
            big.write_bytes(b"0")
            with patch.object(tri, "RUNS", runs), patch.object(tri, "BIG_FILE", 0):
                shot = tri.snapshot([root])

            self.assertNotIn(str(runs / "other.json"), shot)
            self.assertTrue(shot[str(big)].startswith("size="))


class StallTests(unittest.TestCase):
    def test_stops_child_whose_output_stops_growing(self):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "events.jsonl"
            err = Path(directory) / "stderr.log"
            with out.open("w") as f, err.open("w") as e, patch.object(tri, "IDLE_POLL", 0.2), \
                    tri.RunSignals() as signals:
                rc = signals.run(["sleep", "30"], stdout=f, stderr=e, timeout=60, progress=out, idle=1)

            self.assertEqual(rc, 125)

    def test_lets_finishing_child_through(self):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "events.jsonl"
            err = Path(directory) / "stderr.log"
            with out.open("w") as f, err.open("w") as e, patch.object(tri, "IDLE_POLL", 0.2), \
                    tri.RunSignals() as signals:
                rc = signals.run(["sh", "-c", "echo a; sleep 0.5; echo b"], stdout=f, stderr=e,
                                 timeout=60, progress=out, idle=2)

            self.assertEqual(rc, 0)


class EmptyBriefTests(unittest.TestCase):
    def test_refuses_brief_with_only_headings(self):
        with TemporaryDirectory() as directory:
            brief = Path(directory) / "brief.md"
            brief.write_text("<!-- 型 -->\n# 頼みごと：\n\n## 目的\n", encoding="utf-8")
            argv = ["tri.py", "codex", "--role", "impl", "--brief", str(brief), "--cwd", directory]
            with patch("sys.argv", argv), patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as caught:
                tri.main()

            self.assertEqual(caught.exception.code, 2)
