# interest.md — 論文速報の個人設定

このファイルだけを書き換えれば、取得する分野・雑誌と、論文の選び方が変わります。
実際に使われるのは、速報ページの「設定 (interest.md)」で保存した内容です。このファイルはそのひな形です。

## 1. 取得設定

スクリプトが読むのは、下の ```config の枠の中だけです。`#` から後ろはメモとして無視されます。

```config
# arXiv のカテゴリ(カンマ区切り)。例: nucl-th, nucl-ex, hep-ph, hep-th 
arxiv: nucl-th, nucl-ex

# 毎回取得する雑誌と、さかのぼる営業日数
daily: prc
daily_days: 2

# 週に1回だけ取得する雑誌と、その曜日(mon〜sun または 月〜日)。7日分をさかのぼる
weekly: prl, prx, plb
weekly_day: mon

# 著者がこの人数以上なら「第一著者 et al.(N人)」に省略する(未満なら全員を載せる)
author_limit: 10

# 速報を保存する GitHub リポジトリ(自分のもの)。ここに保存されると Issue が作られ、通知メールが届く
github_repo: your-github-name/paper-digest

# 実行のタイミング(日本時間)。記録用。実際の時刻は claude.ai のスケジュールタスクで決まる
run_time: 10:37
run_days: mon-fri
```

雑誌の書き方:
- Physical Review 系: `pra` `prb` `prc` `prd` `pre` `prl` `prx` `prxquantum` `prresearch` `prapplied` `prmaterials` `prfluids` `rmp`
- Crossref 経由: `plb`(Physics Letters B) `npa`(Nuclear Physics A) `npb`(Nuclear Physics B) `epja` `epjc` `jpg`(J. Phys. G) `ptep` `cpc`(Chinese Physics C)
- 上にない雑誌: `issn:0000-0000` の形で ISSN を書く(Crossref に登録されている雑誌なら取得できる)
- 件数の少ない雑誌(NPA など)は daily より weekly に入れるほうがよい

arXiv の新着が出るのは日本時間で朝10時ごろ(米国夏時間中は9時ごろ)なので、その日新着の論文が欲しければそれ以降に時間を指定してください。

## 2. 研究の興味(論文選びの基準)

ここに書いた内容をもとに、AI が紹介する論文を選びます。箇条書きで自由に書いてください。

### 中心となる分野
- (例)自分の研究テーマ、手法、対象など
- (例)特に追いかけたいキーワード

### 広く拾う範囲
- (例)上記を含む分野全般

### 雑誌ごとの選び方
- (例)PRL: セクションが自分の分野のものを優先し、ほかはタイトルと要点で判断
- (例)PLB など Crossref の雑誌: 自分の分野の論文を選ぶ。迷うものは「境界」とする

### 書き方の好み
- 言語: 日本語
- 読者: 専門家(この分野の研究者)
