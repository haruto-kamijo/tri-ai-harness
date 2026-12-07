# tri-ai-harness

Claude Code（まとめ役）から、Codex（実装・調べもの・深く考える）と Gemini（文書の点検）に仕事を分けて渡すための道具と手順書です。Claude の利用枠の消費を抑えるために作りました。

> English: A small harness that lets Claude Code act as the coordinator and hand work off to the official Codex CLI (implementation, web collection, deep single problems) and Gemini via `agy` (document review). Claude reads only a short report from each run. In the author's trials, heavy tasks used about 30–40% less of Claude's quota with the same quality, at 2–3x the wall-clock time.

記事：https://qiita.com/haruto-kamijo/items/c6e471bfba4698f1893f

## 何が入っているか

| パス | 中身 |
|---|---|
| `harness/tri.py` | Codex・Gemini を公式の CLI（`codex exec`・`agy -p`）で呼び、記録を `runs/<日付>-<id>/` に残す。Claude が読むのは 40 行までの `report.md` だけ |
| `harness/templates/` | 役ごとの頼む文・報告の型・守ること |
| `harness/skill/tri-harness/SKILL.md` | Claude Code のスキル。誰に何を渡すか、使う・使わないの目安 |
| `harness/hooks/no_wakeup_while_tri.sh` | tri.py が動いている間、Claude が「後で見に来る」予約を入れないようにするフック |
| `harness/LOOP.md` | ハーネスを直していく決まりと、実際に起きた失敗からの教訓 |
| `results/stage1.md` | 役割分担を資料で確かめたまとめ |
| `results/stage3.md` | 「Claude だけ」と「ハーネス」を 3 つの課題で 2 回ずつ比べた集計 |

各課題の頼む文・生の出力（`runs/`）は、ほかの作業の頼む文や個人の記録が入るため公開していません。

## 誰に何を渡すか

| 仕事 | 渡す先 | 呼び方 |
|---|---|---|
| 材料のそろった 1 つの問題を深く考える | Codex（高い思考量のモデル） | `tri.py codex --role deep` |
| 決まった実装・計測・集計 | Codex | `tri.py codex --role impl` |
| Web で集める（出典の URL つき） | Codex | `tri.py codex --role collect` |
| コードの点検（読むだけ） | Codex（新しい会話） | `tri.py codex --role check` |
| 文書・計画の筋・矛盾・抜けの点検 | Gemini | `tri.py gemini --role review` |
| 計画・判断・まとめ | Claude | — |

小さい仕事（数分で終わる直し、100 行未満の文書の点検など）は渡さず、Claude だけでやるほうが速く安く済みます（`results/stage3.md`）。

## 使い方

要るもの：Python 3.11 以上、[Claude Code](https://claude.com/claude-code)、Codex CLI（`codex`、ログイン済み）、Antigravity の CLI（`agy`、Google アカウントでログイン済み）。

```bash
git clone https://github.com/haruto-kamijo/tri-ai-harness.git
cd tri-ai-harness
python3 -m unittest discover harness      # 試験

# スキルを Claude Code に入れる
mkdir -p ~/.claude/skills && cp -R harness/skill/tri-harness ~/.claude/skills/
```

スキルの中のパス（`<このリポジトリ>`・`<Vault>`）は、自分の環境に合わせて書き換えてください。

1 回の呼び方：

```bash
python3 harness/tri.py codex --role impl --brief brief.md --cwd ~/work/app --id fix-login
python3 harness/tri.py gemini --role review --brief review.md --cwd ~/work/docs
python3 harness/tri.py ledger            # 回数・トークン・型の崩れのまとめ
```

- `--protect <パス>`：確かめ・採点のスクリプトなど、書き換えられたら困るものを守る。前後のハッシュを比べ、変わっていれば `tampered` と出す
- `--note <パス>`：結果の全文をノート（Obsidian の Vault など）に書かせる。`TRI_NOTE_REFRESH` に索引を作り直すスクリプトを指定すると、書いたあとに流す（任意）
- Gemini を呼ぶときは `GEMINI_API_KEY`・`GOOGLE_API_KEY` を外し、`agy` のログインの枠で動かします

フックを使うときは、`~/.claude/settings.json` の `PreToolUse` に `ScheduleWakeup` を対象として `harness/hooks/no_wakeup_while_tri.sh` を足してください。

## 注意

- 呼ぶのは公式の CLI だけです。各サービスの利用規約と、自分の契約の枠を確かめてから使ってください
- Codex のサンドボックスを外す（`--bypass`）のは、`.git` を書く・localhost の試験が要るときだけにしてください
- 鍵や秘密を頼む文に入れないでください。push・deploy・外へ送る操作は頼まない前提で作っています

## License

MIT
