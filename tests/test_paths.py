from app import paths


def test_dev_data_dir_is_inside_the_project():
    assert paths.user_data_dir().parent == paths.app_root()


def test_frozen_data_dir_is_outside_program_files(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert paths.user_data_dir().parent == tmp_path
