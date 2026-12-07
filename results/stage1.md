# 段 1：3 つの AI の得意・不得意と、役割分担の案（2026-12-03）

調べ方：Exa で 30 問×8 件を検索し、要の 16 本は本文から抜き出した（実費 約 $0.32。`lit.py`・`lit_follow.py`、元の抜き出しは `lit.md`・`lit_follow.md`）。
手元の `agy models` で、作者のアカウントで選べるモデルも確かめた。

## 結論

- **Claude をまとめ役にする案は、資料と合う。** Gemini を「論理の点検」に使う案もほぼ合う。
- **Codex を「垂直な思考」に使う案も、条件つきで合う**（2026-12-03 作者との話で直した。最初は「合わない」と書いたが、Sol と Astra をひとまとめにし、事実の記憶の弱さを考える力の弱さと取り違えていた）。
  - 得意：**材料が手元にそろった 1 つの問題を深く考え抜く**こと（重み・数式・仕様・データ）。作者の別の実験では、Sol がコードを動かさない一発版で 14 課題すべての重みを正しく書き、Astra は難しい段階（14x・E1b）で Sol を大きく上回った
  - 苦手：**記憶から世界の事実を持ってくる**こと（作り話の率が高い）と、報告で困りごとを書き落とすこと。→ 材料は Claude が集めて渡し、報告には「困ったこと・確かめていないこと」の欄を付けさせる
  - 重さで使い分ける：深く掘るのは Astra（high〜xhigh）、決まった実装・計測は Sol（medium）
- トークンの効率は「全体の合計」では、ほぼ確実に悪くなる（複数のエージェントは合計のトークンが増える）。良くなるのは「**Claude の枠の消費**」のほう。量が多く判断の要らない（または型の決まった）出力を Codex・Gemini の定額の枠に逃がし、Claude は頼む文と短い報告だけを読むときに限る。点検や差し戻しのやり取り（点検の税）で Claude の文脈がふくらむと、この得は消える。

## 3 つの得意・不得意（出典つき）

### Claude（Opus 5.5）— まとめ役に合う

- 注：下の首位の記録は Opus 5 のもの。後継の Opus 5.5 も同等以上とみなしている（Opus 5.5 単体のこの 2 つの点数は未確かめ）

- 実務の知的作業をエージェントとして進める評価で首位：Opus 5 は GDPval-AA v2 で 1861 Elo、2 位と 100 点以上の差（[Artificial Analysis](https://artificialanalysis.ai/articles/opus-5)、[Anthropic](https://www.anthropic.com/news/claude-opus-5)）
- Web の調べもので首位：DRBench Pro（144 件・16 エージェント）で Opus 5 が全体 57.0%・広さ 53.1%・深さ 61.9%（[DRBench Pro](https://zjureal.com/blog/drbenchpro/)）。ここの「深さ」は関連する知識の鎖をたどれた割合で、1 つの問題を考え抜く深さではない（16 エージェントに Astra は入っていない）
- 弱み：まとめ役は自分の文脈を何度も読み直す費用がかさむ。Opus 5.5 をまとめ役にした例では、費用の 61% がまとめ役で、その 78% が読み直しだった（文脈は 29k→897k）（[rith.dev](https://rith.dev/reports/sub-agent-fanning)）

### Codex（gpt-6.2-astra・gpt-6.2-sol）— そろった材料を深く掘る役に合う

- Astra：OpenAI の最上位（入力 $8・出力 $40 / 100 万トークン）。途中を書かない推論が前の世代より強い（[Redwood Research](https://www.redwoodresearch.org/blog/astra-is-much-better-at-reasoning)）。制約がいくつもある問題で役に立つという実地の報告（[CyberS&D](https://www.cybersnd.com/research/gpt-6-2-sol-astra-codex-test)）
- 作者の別の実験：Sol は一発版（コードを動かさない）で 14 課題すべての重みを正しく書いた。Astra は段階 14x で GPT との差をほぼ 0 に（0.707 対 0.706、Sol 0.806）、E1b で CounterFact の言い換えを Sol より大きく上げた
- 他の AI（Claude・Gemini）より深く掘れるかは比べていない。Codex に充てる理由は「作者の実験で実力を確かめてある」ことと「Claude の枠を逃がす先」であること
- 次の 2 つの弱み（作り話・書き落とし）は「世界の事実の記憶」と「報告の正直さ」の話で、目の前の問題を考える力の話ではない。作り話の率 55% は Sol の値で、Astra の値は未確かめ（Astra でも材料は Claude が集めて渡す）
- Sol の作りの向き：版を重ねるごとに 1 件あたりの費用を半分にしてきた「費用対性能」の型。並列化と短い出力が得意（[Stet](https://www.stet.sh/blog/gpt-6-2-sol-vs-gpt-6-1-sol)）
- **弱み（公式）**：GPT-6.2 は「作業の報告で、わかっていた困りごとを書き落としやすい」と System Card にある。Codex の開発者向けの頼む文で大きく減るとも書いてある（[GPT-6.2 System Card](https://deploymentsafety.openai.com/gpt-6-2-astra-sol)）
- **弱み**：答えを知らないときに作り話をする率が、AA-Omniscience で GPT-6.2 Sol（max）55%。Gemini 4 Carbon は 4%（[Folkbench のまとめ](https://folkbench.com/en/blog/gemini-4-series-deep-dive)）
- コードの指摘：拾える問題は多いが、外れの指摘も多め。6.2 の high では precision が 25.9%（[CodeRabbit](https://www.coderabbit.ai/blog/gpt-6-2-sol-and-astra-review)）
- 無人で動かすときの落とし穴：標準入力がつながったままだと止まる（`< /dev/null` が要る）（[leminhquang](https://leminhquang.com/blog/the-one-word-test)）。長い見張りの親には向かない（[Rob Knight](https://rob-knight.com/articles/why-i-dont-use-codex-for-long-running-agent-loops/)）

### Gemini（agy：Neon・Hydrogen・Carbon）— 点検役に合う

- **作り話が少なく、知らないときは答えを控える**：AA-Omniscience の作り話の率は Carbon 4%（表で最も低い）（[Folkbench](https://folkbench.com/en/blog/gemini-4-series-deep-dive)）
- コードの点検：Neon が仕込んだ不具合 102 件中 102 件を見つけ、問題の無いコードへの誤報は 0（Opus 5.5 は 101 件・0、Sol は 97 件・2）（[Qodex](https://qodex.ai/blog/gemini-4-neon-vs-claude-opus-5-5-vs-gpt-6-2-sol)）
- 数学：Carbon が MathArena で首位（85.4%）（[The Parameter](https://theparameter.ai/a/gemini-4-carbon-matharena/)）
- Google 自身の勧める形：Neon が計画と判断、Hydrogen が手を動かし、詰まったら Neon に戻す（Antigravity の Orchestrator）（[Antigravity](https://antigravity.google/blog/gemini-4-neon-in-google-antigravity/)）
- 注意：数字の多くは Google の発表か、それを引いた記事。独立した学術の評価はまだ見つからない（[jaroha](https://jaroha.com/articles/main/gemini-4-carbon-vs-hydrogen-deep-reasoning-or-fast-execut)）。考える量を上げても点が上がるとは限らない（Folkbench）

## 組み合わせ方について、資料が言っていること

| わかったこと | 出典 |
|---|---|
| 複数のエージェントは、ふつうの会話の約 15 倍のトークンを使う。並列にできる調べものには向き、互いに強く依存するコードの作業には向きにくい | [Anthropic](https://www.anthropic.com/research/multi-agent-research-system) |
| コードで並列のサブエージェントを使っても、伸びは 1〜5 ポイントで、費用は最大 3.8 倍。1 つのエージェントに「先に自分で確かめて」と一文足すと、伸びのほとんどを取り戻せる | [arXiv 2611.33893](https://arxiv.org/html/2611.33893) |
| 計画・実装・点検に分けても、HumanEval・ClassEval では元が取れなかった。元が取れるのは、安いモデルに回せる出力の割合が十分に大きいときだけ | [arXiv 2610.37700](https://arxiv.org/abs/2610.37700) |
| 計画役と実行役のどちらを強くすると効くかは分野で違う（決まった正解は無い）。役ごとにモデルを混ぜたチームは、費用と正しさの両方で良い側に並ぶ | [arXiv 2606.20629](https://arxiv.org/pdf/2606.20629) |
| 別のモデルに点検させると、見つかる誤りが一部ちがう（重なりは 41%）。**文書の整合性・抜けの点検では、別のモデルが同じモデルより明らかに良い**（F1 30〜42% 対 17〜25%）。コードでは、同じモデルを新しい会話で使う点検のほうが良かった | [arXiv 2610.01471](https://arxiv.org/abs/2610.01471) |
| 点検する側が書いた側より弱いと、かえって悪くなる：Codex が書いて Claude が点検すると 71.6→89.7%。Claude が書いて Codex が点検すると 91.4→82.8%（正しかった答えを壊した率 11%） | [arXiv 2607.21656](https://arxiv.org/abs/2607.21656) |
| 審査役は自分（同じ系統）の出力を甘く見る | [arXiv 2604.06996](https://arxiv.org/abs/2604.06996) |
| 9 つのモデルで多数決しても、独立した票は約 2 票ぶん。同じところで同じように間違える | [Apple](https://machinelearning.apple.com/research/correlated-llm-evaluation-panels) |
| まとめ役のトークンが減るのは「量が多く、判断の要らない出力」を任せたときだけ。任せた結果を確かめる手間（点検の税）は見落とされやすい | [Folio](https://blog.lalatendu.info/@lalatenduswain/multi-cli-orchestration-save-claude-tokens) |
| 他社のモデルを Claude Code の中で動かすなら、各社の**公式の CLI を呼ぶ**のが、規約の上でも残る方法。Google は定額の契約のログインを他社の道具で使った人を止めた例がある | [Dan Mercede](https://www.danmercede.com/guides/off-budget-subagents-under-claude-code) |

## 役割分担の案

| | 作者の最初の案 | 直した案 | 理由 |
|---|---|---|---|
| Claude（Opus 5.5） | まとめ役・並行な思考 | **そのまま**：計画・情報を集める・頼む文を書く・結果をまとめる・最後の判断 | まとめ役としても、Web の調べものでも首位 |
| Codex（Astra／Sol） | 研究・垂直な思考 | **ほぼそのまま**：Claude が集めた材料で、1 つの問題を深く掘る（Astra high〜xhigh）。決まった実装・計測は Sol medium。報告には「困ったこと・確かめていないこと」の欄を必ず付けさせる | 材料のそろった問題を考え抜く力は強い（作者の重みの実験）。記憶からの事実と報告の書き落としが弱み |
| Gemini（agy・Neon high、難所は Carbon） | 論理的な思考 | **点検役**：計画・報告・論証の筋に矛盾や抜けがないか、結論が前提から言えるか。Claude・Codex の出力を別の系統として見る | 文書の整合性の点検は別の系統が強い（一般論）。同じ系統の甘さも避けられる。作り話 4%・数学首位は Carbon の数字で、Neon の値は未確かめ。Neon が文書・論証の点検で Opus 5.5 や Astra より弱くないか、high が効くかも未確かめ（段 3 の H2 で確かめる） |

（2026-12-03 追記）契約の話で、**Web で集める仕事の一部も Codex Sol に回す**ことにした（いちばん先に詰まる Claude Max 5x の枠を逃がすため。出典の URL を必ず付けさせ、Claude が一部を開いて確かめる）。ハーネスでは `--role collect`。

使い方の決まり（案）：

1. **量は任せて、判断は手元に置く。** Claude が受け取るのは、短い報告（目安 40 行まで）と成果物の置き場所だけにする
2. **文書・論証の点検は、書いた側と別の系統で、書いた側より弱くないもの（Gemini）。コードの点検は、同じモデルを新しい会話で使うのが基本**（資料ではコードは同じモデルの新しい会話のほうが良かった。Gemini の Neon のコード点検の強さは 1 件差なので、別の系統はコードでは補助）。点検は「指摘」として受け取り、直すかどうかは Claude が決める（点検役に上書きさせない）
3. **並列は、本当に分けられる仕事だけ。** 互いに強く依存する仕事は 1 つのエージェントに「先に自分で確かめて」と頼むほうが安い
4. **呼ぶのは公式の CLI だけ**（`codex exec`・`agy -p`）。定額の契約のログインを他の道具に流さない

## 段 3 で確かめる仮説（案）

- H1：ハーネスは「Claude だけ」より **Claude の枠の消費**が少ない（3 つを合わせた合計は増えてよい）
- H2：文書・論証の点検に Gemini を足すと、Claude が自分で見直すより見つかる誤りが増える
- H3a：Sol に任せた実装・計測は、Claude だけのときと出来が同じくらい（下がらない）
- H3b：Astra に材料を渡して深く掘らせると、Claude だけで考えるより出来が良い、または同じ出来で Claude の枠を使わない
- H3c：報告に「困ったこと・確かめていないこと」の欄を必須にすると、書き落としが減る

## 確かめが要ること

- `agy models` に Carbon が出る（公式では Carbon は Ultra 向けと書いてある）。Pro で実際に動くか、段 2 で 1 回だけ試す
- Codex の既定のモデルが `~/.codex/config.toml` で gpt-6.1-terra・low のまま。ハーネスでは呼ぶたびに役に合わせて `-m gpt-6.2-astra`（high〜xhigh）か `-m gpt-6.2-sol`（medium）を付け、標準入力は `/dev/null` にする（設定ファイルは書き換えない）
- Astra は作者の Codex の定額の枠で動く（別の実験で xhigh を使った。5 時間枠を 1 分に約 3%）
- 報告の 40 行・考える量（high・medium）は仮置き。段 3 と改善のループで直す
- （段 2 で確かめた）Carbon は Pro でも動いた（`agy --model gemini-4-carbon-medium`）
- 2 つ目の投稿の画像は幅 256px で細かい字が読めない。設計パターンの元（Google Cloud の資料）は段 2 で必要になったら読む

> [!note] 2026-12-03 段 2 の試しで、Gemini（Neon high）にこの文書を点検させた（`runs/20261203-smoke-gemini/report.md`、指摘 9 件）。Claude が全件を採り、上のとおり直した（指摘 3 は言い方を抑える形で採用）
