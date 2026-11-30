"""scenarios 配下の scenario.json を生成する（開発用）。"""

from __future__ import annotations

from pathlib import Path

from src.domain.flow_control import FlowControl
from src.infra.setting_schema import SettingFile
from src.infra.setting_store import scenario_json_text, validate_scenario_text

ROOT = Path(__file__).resolve().parents[1]


def write_scenario(
    rel_dir: str,
    name: str,
    flows: list[tuple[str, str]],
    **kwargs: object,
) -> Path:
    """シナリオ JSON を書き出し、検証する。"""
    folder = ROOT / rel_dir
    folder.mkdir(parents=True, exist_ok=True)
    data_rel = f"{rel_dir}/data.csv".replace("\\", "/")
    settings = SettingFile(
        scenario_name=name,
        data_folder=rel_dir.replace("\\", "/"),
        data_file=data_rel,
        trigger_command="Ctrl+Shift+I",
        commands=[command for _label, command in flows],
        flow_labels=[label for label, _command in flows],
        flow_controls=[FlowControl() for _ in flows],
        **kwargs,  # type: ignore[arg-type]
    )
    text = scenario_json_text(settings)
    path = folder / "scenario.json"
    path.write_text(text, encoding="utf-8")
    _settings, error = validate_scenario_text(text)
    if error:
        raise SystemExit(f"{name}: {error}")
    print(f"OK {path.relative_to(ROOT)}")
    return path


def main() -> None:
    """エントリポイント。"""
    write_scenario(
        "scenarios/notepad_csv_input_delete",
        "notepad_csv_input_delete",
        [
            ("起動", '[Run:"notepad.exe"]'),
            ("待機", "[800]"),
            ("前面", '[WaitWindow:"メモ帳",5000]'),
            ("IMEオフ", "[IME:off]"),
            ("行ループ開始", "[LoopRows]"),
            (
                "1行入力",
                "[Table:1],[Tab],[Table:2],[Tab],[Table:3],[Enter]",
            ),
            ("行ループ終了", "[EndLoop]"),
            ("確認待ち", "[500]"),
            ("全選択して削除", "[Ctrl+A],[Delete]"),
            ("削除後確認", "[300]"),
            ("完了メモ", '["CSV入力→削除テスト完了"],[Enter]'),
            ("閉じる準備", "[500]"),
            ("終了", "[Alt+F4]"),
            ("保存しない", "[N]"),
        ],
        command_interval_ms=80,
        flow_interval_ms=50,
    )
    write_scenario(
        "scenarios/all_commands_smoke",
        "all_commands_smoke",
        [
            ("1 起動", '[Run:"notepad.exe"]'),
            ("2 待機", "[800]"),
            ("3 前面", '[WaitWindow:"メモ帳",5000]'),
            ("4 IME", "[IME:off]"),
            ("5 見出し", '["# all-commands smoke"],[Enter]'),
            ("6 Now", "[Now],[Enter]"),
            ("7 Now書式", "[Now:yyyyMMdd],[Enter]"),
            ("8 待機", "[200]"),
            ("9 基本キー", '[Tab],[Space],["key-ok"],[Enter]'),
            ("10 矢印", '[Right],[Left],["arrow-ok"],[Enter]'),
            ("11 回数Loop", '[Loop:2],["L"],[EndLoop],[Enter]'),
            ("12 LoopRows開始", "[LoopRows]"),
            (
                "13 行入力",
                "[Table:1],[Tab],[Table:2],[Tab],[Table:3],[Enter]",
            ),
            ("14 LoopRows終了", "[EndLoop]"),
            ("15 行セット", "[CurrentRowSet:1]"),
            ("16 再送", '["reset-row1:"],[Table:1],[Enter]'),
            ("17 コピー元", '["CLIP"],[Enter]'),
            ("18 コピー", "[Up],[Home],[Shift+End],[Ctrl+C]"),
            ("19 Save", "[Save:smoke1]"),
            ("20 Load", '["loaded:"],[Load:smoke1],[Enter]'),
            ("21 Move", "[Move:50,50]"),
            ("22 Click", "[Click:50,50]"),
            ("23 Scroll", "[Scroll:-2]"),
            ("24 Skip前", '["will-skip-next"],[Enter]'),
            ("25 Skip", "[Skip:27]"),
            ("26 スキップされる", '["SHOULD-NOT-APPEAR"],[Enter]'),
            ("27 Skip後", '["skip-ok"],[Enter]'),
            ("28 全選択削除", "[Ctrl+A],[Delete]"),
            ("29 完了表示", '["all-commands smoke done"],[Enter]'),
            ("30 閉じる", "[Alt+F4]"),
            ("31 保存しない", "[N]"),
        ],
        command_interval_ms=60,
        flow_interval_ms=40,
        max_skip_count=20,
    )


if __name__ == "__main__":
    main()
