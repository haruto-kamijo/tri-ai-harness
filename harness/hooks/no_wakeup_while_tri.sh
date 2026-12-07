#!/bin/sh
# PreToolUse（ScheduleWakeup）：この会話が tri.py で Codex・Gemini を動かしている間は「後で見に来る」予約を止める。
# tri.py は止まり（--idle）・時間切れ（--timeout）で自分で終わり、裏で流せば終わったときに知らせが来るので、予約は要らない。
# 予約を入れると、人のいない claude -p では終わったあとも予約の時刻まで閉じない（段 3 で 2 回）。
# ほかの会話の tri.py は数えない（/loop の会話を巻き込まない）。

parent() { ps -o ppid= -p "$1" 2>/dev/null | tr -d ' '; }

# この hook を起こした Claude の会話のプロセスを、親をたどって探す
me=$$
session=""
while [ -n "$me" ] && [ "$me" -gt 1 ]; do
  case "$(ps -o comm= -p "$me" 2>/dev/null)" in
    *claude*) session=$me; break ;;
  esac
  me=$(parent "$me")
done
[ -z "$session" ] && exit 0

for pid in $(pgrep -f 'harness/tri.py (codex|gemini)'); do
  p=$pid
  while [ -n "$p" ] && [ "$p" -gt 1 ]; do
    if [ "$p" = "$session" ]; then
      cat <<'JSON'
{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"この会話の tri.py（Codex・Gemini）が動いている間は予約は要らない。tri.py は止まり（出力が 20 分伸びない→exit 125）と時間切れ（exit 124）で自分で終わり、裏で流したなら終わったときに知らせが来る。ほかにやることが無ければ、そのまま知らせを待つ。"}}
JSON
      exit 0
    fi
    p=$(parent "$p")
  done
done
exit 0
