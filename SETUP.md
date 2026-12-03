# セットアップ手順

一人ひとりが「自分のリポジトリ」「自分の速報ページ（claude.ai 上に作る自分専用の Web ページ(Artifact)）」「自分のスケジュールタスク」を持ちます。他の人の速報や設定とは混ざりません。

## 必要なもの
- GitHub のアカウント
- claude.ai のアカウント(Claude Code on the web とスケジュールタスクが使えるプラン)
- claude.ai と GitHub の連携(claude.ai の設定 → コネクタ → GitHub。組織のプランでは管理者の許可が必要なことがあります)

## 1. 自分のリポジトリを作る(GitHub)
1. このリポジトリのページで **Use this template** → **Create a new repository** を押す。
2. 名前は自由(例: `paper-digest`)。**Private(非公開)でかまいません。**
3. GitHub の Claude アプリ(https://github.com/apps/claude)に、このリポジトリへのアクセスを許可する。

## 2. 通知メールの設定を確認する(GitHub)
- Settings → **Emails**: 速報を受け取りたいアドレスを登録・確認する。
- Settings → **Notifications**: 「Default notification email」を受け取りたいアドレスにし、「Participating, @mentions and custom」の **Email** にチェックが入っていることを確認する。
- 速報の Issue には持ち主(あなた)への @メンションが付くので、リポジトリを Watch していなくても通知が届きます。

## 3. claude.ai でセットアップする
claude.ai/code で、作ったリポジトリを選んで新しいセッションを始め、次の依頼文を貼り付けて送ります。途中で何度か承認を求められるので、内容を確認して許可してください。

```
このリポジトリの SETUP.md の手順3で、私専用の論文速報をセットアップしてください。

1. 個人用のクラウド環境「paper-digest」を作り、このセッションも切り替える。
   - 許可ホスト: rss.arxiv.org, export.arxiv.org, feeds.aps.org, harvest.aps.org, api.crossref.org, api.openalex.org(パッケージレジストリは許可のまま)
   - 環境変数: TZ=Asia/Tokyo
   - セットアップスクリプト: python3 -m pip install --break-system-packages -q requests
   - リポジトリ: このリポジトリ
2. site/index.html を新しい Artifact として公開する。capabilities は {"db": {"rules": [{"path": "", "read": "view", "write": "owner"}]}, "user": {}}。
   fetch_papers.py(contentType text/plain)、PROMPT.md・interest.md(text/markdown)を同じ Artifact のファイルとして一緒に公開する。
3. 私の研究の興味と、読みたい arXiv カテゴリ・雑誌を聞いて interest.md を書き換える。github_repo にはこのリポジトリ(<owner>/<name>)を書く。
   ArtifactData で collection "settings"、doc_id "interest"、フィールド markdown に保存する。
4. PROMPT.md の {{PAGE_URL}} を新しい Artifact の URL に置き換えた全文をプロンプトにして、スケジュールタスクを作る。
   - 実行のたびに新しいセッションを作る、環境は手順1の環境
   - 時刻は interest.md の run_time と run_days(日本時間)
5. タスクを1回だけ手動で実行し、速報ページに今日の速報が保存され、このリポジトリの digests/ に速報が保存されたか確認する。
```

## 4. スケジュールタスクにリポジトリを付ける(claude.ai の画面)
claude.ai の「スケジュール済みタスク」から作られたタスクを開いて編集し、**リポジトリ**の欄にこのリポジトリを追加して保存します。
これをしないと、自動実行のセッションが速報を GitHub に保存できず、通知メールが届きません。

## 5. 確かめる
- もう一度タスクを手動で実行するか、翌朝を待つ。
- リポジトリの **Issues** に「論文速報 YYYY-MM-DD: …」が立ち、通知メールが届けば完成です。
- 届かないときは、リポジトリの **Actions** タブで「Notify new digest」の実行結果と、手順2の通知設定を確認してください。

## ふだんの使い方
- **興味や雑誌を変える**: 速報ページ右上の「設定 (interest.md)」から編集・保存する。次の実行から反映されます。
- **実行時刻を変える**: claude.ai のスケジュールタスクの設定で変える。
- **止める**: スケジュールタスクを一時停止する。通知だけ止めたいときは、リポジトリの Actions で「Notify new digest」を無効にする。
- **過去の速報**: 速報ページの日付一覧、またはリポジトリの `digests/` で読めます。Issue は読み終えたら Close してかまいません。

## 費用について
速報の作成は claude.ai のスケジュールタスクで行うので、claude.ai の契約の範囲で動きます。そんなにトークンの使用量は多くありません。GitHub Actions は Issue を作るだけで、1回数十秒です(非公開リポジトリの無料枠で十分に足ります)。

## 少しマニアックな設定
以下のご要望がある方は作成者までお知らせください。
- GitHub Actions で送られてくるメールのフォーマットに不満がある
- GitHub ではなく自分のサーバーで作業を全て完結させたい
