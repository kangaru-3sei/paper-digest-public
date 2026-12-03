# paper-digest

自分の研究の興味に合わせて、arXiv と論文誌の新着を毎朝集め、AI が要約した「論文速報」を作って、メールで届ける仕組みです。

- **集める**: pythonスクリプトを実行してarXiv(RSS)、Physical Review 各誌(RSS と Harvest API)、Physics Letters B などその他の雑誌(Crossref)の新着論文のタイトルとアブストラクトを収集。
- **要約する**: claude.ai のスケジュールタスク(Claude Code on the web)が、`interest.md` の興味に沿って論文を選び、要点と新規性をまとめる
- **届ける**（メール通知が欲しい人向け）: 速報をこのリポジトリに保存すると GitHub Actions が Issue を作り、GitHub の通知メールで届く

セットアップの手順は [SETUP.md](SETUP.md) を見てください。

## 仕組み

```
平日の朝(claude.ai のスケジュールタスク)
  1. 速報ページ（claude.ai 上に Artifact の名で表示される、自分専用の Web ページ）から
     interest.md と fetch_papers.py を取り出す
  2. fetch_papers.py でRSSフィードやCrossrefなどから論文を集める(digest_input.md を作る)
  3. AI が論文を選び、速報記事を書く
  4. 速報ページに保存する
  5. このリポジトリの digests/YYYYMMDD.md に保存する
        ↓
GitHub Actions(.github/workflows/notify-digest.yml)
  6. 新しい速報を Issue として投稿し、持ち主を @メンションする
  7. GitHub が通知メールを送る
```

## ファイル

| ファイル | 役割 | 人ごとに変える? |
|---|---|---|
| `interest.md` | 研究の興味、arXiv の分野、取得する雑誌、保存先リポジトリ(ひな形) | 変える(速報ページの設定画面で) |
| `PROMPT.md` | 毎日の作業手順(スケジュールタスクの指示文) | 変えない(`{{PAGE_URL}}` だけ置き換える) |
| `fetch_papers.py` | 論文を集めるスクリプト(Python 3.9 以上、`requests` が必要) | 変えない |
| `site/index.html` | 速報ページ(日ごとの速報の閲覧と、interest.md の編集) | 変えない |
| `.github/` | 新しい速報を Issue にする GitHub Actions | 変えない |
| `SETUP.md` | セットアップ手順の説明書 | — |

## スクリプトを手元で試す

```bash
python3 -m pip install requests
python3 fetch_papers.py --config interest.md                 # 今日(日本時間)
python3 fetch_papers.py --config interest.md --date 2026-11-23 --weekly
python3 fetch_papers.py --config interest.md --only arxiv,prc --no-enrich
```

出力: `out/YYYYMMDD/{<source>.json, digest_input.md, fetch_log.json}`

必要なネットワーク: rss.arxiv.org, export.arxiv.org, feeds.aps.org, harvest.aps.org, api.crossref.org, api.openalex.org

## 注意

- APS の CDN は gzip 要求に対して古いキャッシュを返すことがあるため、フィードは非圧縮で取得している。
- arXiv API は 3 秒以上間隔を空ける(スクリプト内で 3.5 秒)。
- APS のオープンアクセス論文は Harvest API(`set=openaccess`、認証なし。APS の説明書で認められた使い方)から公式アブストラクトを取る。それ以外は arXiv 版または OpenAlex で補う。
- 通知メールの宛先は GitHub に登録したメールアドレス。届かないときは GitHub の Settings → Notifications を確認する。
- GitHub Actions の通知メールの送信元(notifications@github.com)を、迷惑メールに分類しないようにすること。
