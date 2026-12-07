from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_sampling_page_exposes_separate_frames_and_exports():
    app = AppTest.from_file(Path(__file__).parents[1] / "app.py", default_timeout=60).run()
    app.radio[0].set_value("Representative sampling").run(timeout=60)

    subheaders = [item.value for item in app.subheader]
    assert "SWE-chat sampling frame" in subheaders
    assert "CollabSkill sampling frame" in subheaders
    assert "Combined annotation queue" in subheaders

    labels = [item.label for item in app.download_button]
    assert labels == ["Download SWE-chat sample", "Download CollabSkill sample", "Download annotation queue"]
    assert "Interaction-rich pilot only" in [item.label for item in app.checkbox]
    assert not app.exception


def test_inspector_explains_current_sample_and_accepts_csv():
    app = AppTest.from_file(Path(__file__).parents[1] / "app.py", default_timeout=60).run()
    app.radio[0].set_value("Session inspector").run(timeout=60)
    assert app.toggle[0].label == "Inspect samples generated in this dashboard"
    assert app.file_uploader[0].label == "Upload a previous sample CSV"
    assert "Human decision timeline" in [item.value for item in app.subheader]
    assert "Raw event log" in [item.label for item in app.expander]
    assert not app.exception
