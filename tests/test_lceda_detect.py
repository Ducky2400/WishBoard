from wishboard.lceda import detect_lceda, parse_help_version


def test_parse_help_version_both_editions():
    assert parse_help_version("JLCEDA Pro 4.1.140.8cc86230\nUsage: ...") == ("4.1.140", "8cc86230")
    assert parse_help_version("EasyEDA Pro 4.1.123.abcdef01")[0] == "4.1.123"
    assert parse_help_version("no version here") == (None, None)


def test_detect_finds_install_dir_and_version_file(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("LCEDA_PRO_BIN", raising=False)
    monkeypatch.setattr("wishboard.lceda._WIN_DEFAULT_PATHS", [])
    monkeypatch.setattr("wishboard.lceda._registry_install_dirs", lambda: [])
    inst = tmp_path / "lceda-pro"
    inst.mkdir()
    exe = inst / "lceda-pro.exe"
    exe.write_text("stub", encoding="utf-8")
    (inst / "version").write_text("8cc86230\n", encoding="utf-8")

    res = detect_lceda(probe=False, search_paths=[str(exe)])
    assert res["ok"] is True
    assert res["distribution"] == "lceda-pro"
    assert res["edition"] == "mainland"
    assert res["executable"].lower().endswith("lceda-pro.exe")
    assert res["buildId"] == "8cc86230"
    assert res["ambiguous"] is False
    assert any("4.1" in w or "PATH" in w for w in res["warnings"]) or res["warnings"] == []


def test_detect_reports_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("LCEDA_PRO_BIN", raising=False)
    monkeypatch.setattr("wishboard.lceda._WIN_DEFAULT_PATHS", [])
    monkeypatch.setattr("wishboard.lceda._registry_install_dirs", lambda: [])
    res = detect_lceda(probe=False, search_paths=[])
    assert res["ok"] is False
    assert res["installations"] == []