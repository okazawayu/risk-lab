# Risk Lab

ITガバナンス・IT-BCP・インシデント対応の体系知識と、公的機関の最新動向をスマートフォンで学ぶための個人用PWA。

## 構成

- `index.html` / `app.js` / `style.css` / `sw.js`：画面（静的サイト、GitHub Pagesで公開）
- `data/units.json`：体系知識の単元（3領域 × 基礎5・応用5、確認問題、一次資料リンク）
- `data/news.json`：最新動向（GitHub Actionsが月・水・金の朝に自動更新）
- `scripts/fetch_news.py`：RSS取得 → Gemini APIで要約・タグ付け → `news.json` 更新
- `scripts/feeds.json`：取得元の一覧
- `.github/workflows/update-and-deploy.yml`：月・水・金の6:00（JST）の自動更新と、push時の公開

## 初期設定

1. GitHub の Settings → Pages → Source を **GitHub Actions** にする
2. Settings → Secrets and variables → Actions
   - Secrets に `GEMINI_API_KEY` を登録
   - （任意）Variables に `GEMINI_MODEL` を登録（未設定時は `gemini-3.5-flash-lite`）
3. Actions タブ → `Update news and deploy` → **Run workflow** で初回実行
4. 公開URL（`https://okazawayu.github.io/risk-lab/`）をスマートフォンで開き、ホーム画面に追加

## 運用上の注意

- このリポジトリは公開されている。**KPMGの資料・クライアント案件の情報は置かない。**
- 動向の要約はAIが生成したもの。正確な内容は必ずリンク先の一次資料で確認する。
- 単元の内容は `data/units.json` の `asOf` の日付時点。法令・ガイドラインの改正時に更新する。
- 取得元は `scripts/feeds.json` で管理する。形式は3種類。
  - RSS/Atom：`{ "source": "名前", "url": "RSSのURL" }`
  - 新着一覧ページ：`{ "source": "名前", "type": "html", "url": "一覧ページのURL", "href_pattern": "記事URLの正規表現", "date_position": "before または after" }`（日付がタイトルの前か後か。既定は before）
  - CSV（国家サイバー統括室）：`{ "source": "名前", "type": "csv", "url": "CSVのURL" }`
  - URL内の `{year}` は実行時の年に置き換わる。
- 取得だけを試す場合：Actions → Run workflow で「取得だけを試す」にチェックを入れて実行する（要約・保存・公開はしない）。ログに各取得元の最新5件が出る。
