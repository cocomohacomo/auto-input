# プロダクトレベルコードレビュー・検証記録（PR #22 時点の履歴）

## 1. 対象と結論の範囲

> この文書は PR #22 の変更に限定した履歴記録です。現在の main 全体のレビュー・残課題・Stage C の進捗は [PRODUCT_REVIEW_MAIN_2026-12-11.md](PRODUCT_REVIEW_MAIN_2026-12-11.md) を正とします。以下の CI 未確定という記述は PR #22 当時の状態であり、現在の main の状態を示しません。


- リポジトリ: `cocomohacomo/auto-input`
- PR #22 のレビュー基準コミット: `c5c3d065e1732327d3eea22ae22c0b9d20d04a72`
- PR #22 のマージコミット: `b6ffeaa5128bb73e33a30e5ebd04347af5e019bc`
- PR #22 マージ日時: 2026-12-11 02:46:21 UTC
- この記録の改訂時点: 2026-12-11（Actions の再実行 attempt 2 まで確認）

この記録は、PR #22 で変更した画像照合・画像データ検証と、それに関係する入力エンジン、回帰テスト、GitHub Actions の実行状況を対象とする。リポジトリ全体の全関数・全機能を形式的に検証した、または全テストに合格したという意味ではない。Windows 実機での操作、配布 exe の実行、未変更領域の完全な再検証は別途必要である。

**結論:** PR #22 のソース変更は `main` に存在する。画像未検出の例外分類、zlib ストリーム完全性、NCC 次点ピークの計算について回帰テストを追加した。一方、現行 `main` に対する Linux / Windows の CI は runner が割り当てられる前に失敗しており、pytest・型検査・静的解析・Windows ビルドの成否は未確定である。CI の赤表示をコードテストの失敗と解釈してはならない。

## 2. PR #22 の変更内容とリスク評価

### P1: 画像未検出と照合不能を区別する

**変更箇所:** `src/infra/image_match/result.py`、`src/infra/image_match/ncc_engine.py`、`src/infra/image_click.py`、`src/services/input_engine.py`

従来は、画像照合の一般例外 `ImageMatchError` を「画像が存在しない」と扱う経路があり、曖昧一致・不正なテンプレート・検索範囲エラーなども `WaitImageGone` / `skip` が成功扱いする可能性があった。RPA の次操作が別画面へ誤入力するリスクにつながる。

**対応:**
- `ImageMatchNotFound` を `ImageMatchError` の派生例外として追加した。
- NCC エンジンは「一致度の条件を満たす候補がない」ときだけ `ImageMatchNotFound` を送出する。
- `WaitImageGone` は `ImageMatchNotFound` だけを「消失」と判定する。busy / timeout は未確定のため再確認し、曖昧一致・テンプレート破損・検索範囲異常は上位へエラーとして返す。
- `[Image:...,skip]` / `[WaitImage:...,skip]` も本当の未検出だけをスキップする。

**互換性評価:** コマンド表記、シナリオ形式、設定項目、正常な一致・未検出時のコマンド仕様は変更していない。従来誤って成功扱いになり得た「照合不能」だけがエラーになる安全側の修正である。なお、例外型の変更により、外部コードが `type(exc) is ImageMatchError` のような厳密な型同一性に依存している場合は影響し得る。リポジトリ内では基底型 `ImageMatchError` による捕捉を維持し、派生型を許容する。

### P1: zlib ストリームの完全性を検証する

**変更箇所:** `src/infra/image_codec.py`

zlib 展開後の PNG 本体が読み取れる場合でも、外側の zlib チェックサム・終端が欠けた入力を受理し得る問題を修正した。

**対応:**
- 展開上限 + 1 バイトで超過を検知し、上限超過を拒否する。
- `inflater.eof` を検査し、zlib ストリームが正常終了していない入力を拒否する。
- `inflater.unused_data` を検査し、ストリーム終端後の余剰データや連結ストリームを拒否する。
- 既存の base64 検証、PNG 形式制限、画像サイズ上限は維持している。

**互換性評価:** 正規の `encode_png` が出力する単一の zlib ストリームは受理される。切断・余剰データを含む異常入力だけが拒否される。過去に別実装が連結 zlib ストリームを保存していた場合は互換性がない可能性があるため、実際のユーザーデータ形式を確認する余地は残る。

### P2: NCC 次点ピーク判定の全配列コピーを除去する

**変更箇所:** `src/infra/image_match/ncc_engine.py`

曖昧一致の次点ピーク計算で、相関結果配列全体を複製していた。新実装は勝ちピーク近傍の外側を4つの配列ビューに分け、最大値を取得する。元の相関結果配列を書き換えず、全体コピーも作らない。

**互換性評価:** 近傍の除外範囲は従来と同じ（中心位置からテンプレート幅・高さ分、上下左右を含む矩形）。全配列が近傍に含まれる場合の戻り値も `-1.0` を維持する。通常の相関スコア範囲 `[-1, 1]` 内では、マスク方式と同じ次点値になる構造である。

## 3. 回帰テストの追加・強化

PR #22 に含まれるテスト:
- `tests/test_image_codec_security.py`: zlib チェックサム欠落、ストリーム終端後の余剰データを拒否するケース。
- `tests/test_image_skip.py`: 本当の未検出だけをスキップし、曖昧一致は握りつぶさないケース。
- `tests/test_image_wait_fixes.py`: `WaitImageGone` が曖昧一致・画像データ不正・検索範囲異常を「消失」と判定しないケース。
- `tests/test_ncc_engine.py`: 次点ピークの範囲・境界条件のケース。

この改訂では不足していた次のテストを追加した:
- NCC の未検出結果が一般例外ではなく `ImageMatchNotFound` として送出されること。
- テンプレートが検索画面より大きい場合も `ImageMatchNotFound` となること。
- 画面サイズ・勝ち位置（四隅／中央）・テンプレート範囲を変えたとき、新しい次点ピーク計算が従来のマスク方式と同値になること。

**実行状況:** これらのテストファイルは追加・更新済みだが、現行リポジトリに対する `pytest` は GitHub Actions runner 未割当のため、CI 上では一件も実行されていない。したがって、テストコードを追加したことと、テストが通過したことを混同しない。

## 4. 独立したロジック検算（pytest とは別）

GitHub から取得した現行関数のロジックを独立した小さな検算コードへ転記し、アルゴリズムの境界挙動を確認した。これはリポジトリのモジュールを import して pytest を実行したものではなく、CI 成功の代替ではない。

- zlib: 正常 PNG の zlib ストリームは受理し、チェックサム欠落は `truncated`、末尾追加データは `trailing`、展開上限超過は `too large` として拒否することを確認した。
- NCC: 従来の「結果配列を複製して近傍を -1 にする」計算と、新しい4ビュー計算を比較した。配列サイズ 1〜25 × 1〜25、位置（先頭・中央・末尾）、テンプレート寸法（1×1、2×3、画面より大きい値）を組み合わせ、**15,552 ケースで値が一致**した。

この独立検算が確認するのは該当アルゴリズムの局所的な同値性のみである。画像エンジン全体の実行、並列スレッド下の動作、Windows API、アプリケーション統合、実画面での座標精度を保証しない。

## 5. GitHub Actions の詳細確認

### Workflow 設定

- Workflow ID: `437598389`、名前 `tests`、状態 `active`。
- ファイル: `.github/workflows/tests.yml`。
- 現在のファイル blob SHA: `bee06ac8f71af572b93cb514e7f2f9789d2d0314`。
- 2026-12-03 に成功したコミット `e51a85fcfa0b4d7a48feefda777aa2e389cd77fc` 上の同ファイルと、現在の `main` の内容・blob SHA は一致している。
- Linux は `ubuntu-latest`、Windows は `windows-latest`。両方とも `timeout-minutes` が設定されている。
- Workflow の変更によって今回だけジョブが開始できなくなった、という証拠は確認できない。このため、runner 未割当を隠すためにジョブを skip したり、片方のOSをCIから外したりする変更は行わない。

### 実行履歴

| Run ID | 対象コミット / 内容 | 結果 | 実行記録 |
|---|---|---|---|
| `47029992104` | `e51a85f`（2026-12-03） | success | Linux・Windows とも runner ID が割り当てられ、全ステップ完了。Linux は依存導入・pyflakes・mypy・pytest・pip-audit、Windows は依存導入・pytest・exe ビルドと self-check が成功。これは旧コミットの成功であり、現行コードの合格根拠ではない。 |
| `48698505089` | `c5c3d06`（PR #22 前の main） | failure | Linux・Windows とも `runner_id=0`、ステップ0件。開始直後に終了。 |
| `48700742788` attempt 1 | `b6ffeaa`（PR #22 merge commit） | failure | Linux・Windows とも `runner_id=0`、ステップ0件。開始直後に終了。 |
| `48700742788` attempt 2 | 同上（failed jobs を再実行） | failure | 再実行後も Linux・Windows とも `runner_id=0`、ステップ0件。ログなし。 |

PR #22 の pull_request run `48700533430`、`48700554536`、`48700661345`、`48700724137` も Linux / Windows とも runner ID 0、ステップ0件で終了している。PR #23（ドキュメント・テストのみ）の run `48703331862` も同じ状態だった。とくにマージ後の run `48700742788` は、attempt 1 と attempt 2 の両方で、ジョブが約2秒で終了し、runner ID が 0、steps 配列が空だった。ジョブログの取得もできていない。

**この状態から断定できること:** GitHub Actions の workflow は有効であるが、現行コミットの Linux / Windows ジョブは runner が割り当てられる前に失敗している。テスト・lint・型検査・exe ビルドのいずれも開始していない。

**この状態だけでは断定できないこと:** 利用枠・課金上限、GitHub 側の hosted runner 障害、アカウントまたはリポジトリの Actions 制限、その他の runner provision 失敗のどれが根本原因か。取得できたジョブ metadata とログなしの情報には、根本原因の診断メッセージがない。利用枠が原因だと断言しない。

### CI に対して行った判断

Workflow YAML は直近の成功 run と同一で、現行 run は runner 起動前に失敗している。そのため、現時点で CI YAML を書き換えても原因を解消する根拠はない。テスト工程を skip する、ジョブを成功扱いにする、Windows 検証を削るなど、失敗を緑に見せる変更は行わない。runner が割り当てられる状態に戻った後、main の最新コミットに対して workflow を再実行する。

## 6. 残課題と再開条件

1. GitHub のリポジトリ所有者側で Actions の利用状況・支出上限・組織ポリシー・Actions の有効状態を確認する。これらは今回取得した runner metadata からは読めない。
2. runner が割り当てられることを確認してから、Linux の pyflakes / mypy / pytest / pip-audit を実行する。
3. Windows の pytest、PyInstaller ビルド、`--self-check`、exe の `ProductVersion` 照合を実行する。
4. その後、画像マッチの実画面 E2E（未検出、曖昧一致、画像消失待ち、skip、タイムアウト後の再検索、4K・複数倍率）を行う。

## 7. 既存機能への影響

PR #22 ではアプリケーションの実行コードを変更したが、コマンド文法、シナリオ形式、設定スキーマ、UI、Windows API 呼び出し、Excel / CSV 読込動作は変更していない。PR #23 の追加変更は、NCC の回帰テストと本ドキュメントの修正のみである。
