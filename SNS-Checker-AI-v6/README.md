# SNS Checker AI V6

投稿前AIチェック、アカウント登録・ログイン、アカウント色別閾値、投稿保存・削除、管理者設定を備えた試作版です。実際のSNSとは連携しません。

## V6の投稿ルール
- 許可：投稿をSQLiteに保存
- 警告：警告表示のうえ投稿をSQLiteに保存
- ブロック：投稿ボタンを無効化し、サーバー側でも拒否。ブロックされた本文・画像・分析結果は履歴や投稿一覧に保存しません。
- ブロック後は本文を編集して再分析できます。
- 投稿済みの投稿は本人が削除できます。管理者権限は全投稿削除を許可する設計です（一覧は本人の投稿のみ表示）。

## 初回セットアップ（Windows PowerShell）
1. ZIPを展開し、`requirements.txt` と `backend` と `frontend` があるフォルダへ移動します。
2. `.env.example` を `.env` にコピーします。
```powershell
Copy-Item .env.example .env
notepad .env
```
3. `.env` にGemini APIキーを設定します。APIキーを他人に見せないでください。
```text
GEMINI_API_KEY=ここに自分のAPIキー
GEMINI_MODEL=gemini-3.1-flash-lite
SESSION_SECRET=十分に長いランダムな文字列
ADMIN_USERNAME=admin
ADMIN_PASSWORD=12文字以上の強いパスワード
```
管理者アカウントは初回起動時に作成されます。既に同じユーザー名がDBに存在する場合、.envの変更だけでは管理者化・パスワード変更されません。
4. PowerShellで実行します。
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```
5. ブラウザで http://127.0.0.1:8000 を開きます。

## 初期閾値
| 色 | 警告 | ブロック |
|---|---:|---:|
| 青 | 60 | 90 |
| 緑 | 60 | 80 |
| 黄 | 60 | 60 |
| オレンジ | 40 | 40 |
| 赤 | 20 | 20 |

ブロック閾値と警告閾値が同じ場合、ブロックを優先します。

## 注意
- `/api/health` の `gemini_configured: true` はキー文字列が設定されていることを示すだけで、API疎通成功を保証しません。
- Gemini APIが使えない場合は文章の一部キーワードだけを調べるローカル簡易判定へ切り替わります。画像内容はローカル判定できません。フォールバック時は投稿前に必ず結果を確認してください。
- APIキーを設定した後はサーバーを再起動してください。
- SQLiteデータベースは `sns_checker.db` です。削除するとアカウント・投稿・閾値設定が失われます。
- このコードは学習・試作用です。公開運用にはHTTPS、CSRF対策、レート制限、XSS対策、監査ログ、個人情報保護、バックアップ、セキュリティ診断などが必要です。現状はローカル利用を想定しています。
- 投稿画像はAI分析に送信されます。Gemini APIのデータ利用条件を確認し、個人情報や機密画像を送信しないでください。
