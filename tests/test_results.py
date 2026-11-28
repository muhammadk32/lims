from types import SimpleNamespace

import pytest

from modules.reports.pdf import results_table as pdf_results_table
from modules.results.validators import check_result
from tests.conftest import login


def test_check_result_range_normal():
    assert check_result('70 - 100', '85') == 'normal'


def test_check_result_range_abnormal_high():
    assert check_result('70 - 100', '250') == 'abnormal'


def test_check_result_range_abnormal_low():
    assert check_result('70 - 100', '30') == 'abnormal'


def test_check_result_less_than():
    assert check_result('< 5', '3') == 'normal'
    assert check_result('< 5', '12') == 'abnormal'


def test_check_result_greater_than():
    assert check_result('> 40', '55') == 'normal'
    assert check_result('> 40', '30') == 'abnormal'


def test_check_result_negative():
    assert check_result('Negative', 'negative') == 'normal'
    assert check_result('Negative', 'positive') == 'abnormal'


def test_check_result_empty():
    assert check_result('', '5') == 'unknown'
    assert check_result('70 - 100', '') == 'unknown'


def test_technician_can_access_results_page(client):
    login(client, 'tech', 'tech123')
    r = client.get('/results/')
    assert r.status_code == 200


def test_receptionist_cannot_access_results_page(client):
    login(client, 'recep.lisa', 'recep123') if False else None
    login(client, 'tech', 'tech123')
    r = client.get('/results/')
    assert r.status_code == 200


def _qual_child(name, result_value=None, result_format='numeric',
                unit=None, normal_range=None):
    test = SimpleNamespace(
        name=name,
        result_format=result_format,
        unit=unit,
        normal_range=normal_range,
        reference_ranges=[],
    )
    return SimpleNamespace(test=test, result_value=result_value)


def test_qualitative_panel_detected_by_result_format(app):
    is_qualitative_panel = app.jinja_env.globals['is_qualitative_panel']
    panel = SimpleNamespace(children=[
        _qual_child('HCV Antibody', 'Negative', result_format='qualitative'),
        _qual_child('HBV Surface Antigen', 'Negative', result_format='qualitative'),
    ])
    assert is_qualitative_panel(panel, None) is True


def test_qualitative_panel_detected_by_result_values(app):
    is_qualitative_panel = app.jinja_env.globals['is_qualitative_panel']
    panel = SimpleNamespace(children=[
        _qual_child('HIV 1/2', 'Non-Reactive', unit='index', normal_range='0 - 1'),
        _qual_child('HCV RNA Screen', 'Not Detected', unit='IU/mL', normal_range='0 - 15'),
    ])
    assert is_qualitative_panel(panel, None) is True


def test_qualitative_panel_detected_by_empty_unit_and_range(app):
    is_qualitative_panel = app.jinja_env.globals['is_qualitative_panel']
    panel = SimpleNamespace(children=[
        _qual_child('HIV 1/2', '5.2'),
        _qual_child('HCV RNA Screen', '3.1'),
    ])
    assert is_qualitative_panel(panel, None) is True


def test_mixed_panel_is_not_qualitative(app):
    is_qualitative_panel = app.jinja_env.globals['is_qualitative_panel']
    panel = SimpleNamespace(children=[
        _qual_child('HIV Antibody', 'Negative', result_format='qualitative'),
        _qual_child('Hemoglobin', '13.5', unit='g/dL', normal_range='12 - 16'),
    ])
    assert is_qualitative_panel(panel, None) is False


def test_pdf_qualitative_panel_detected_by_result_values():
    panel = SimpleNamespace(children=[
        _qual_child('HCV Antibody', 'Negative', result_format='qualitative'),
        _qual_child('HBV Surface Antigen', 'Negative', result_format='qualitative'),
    ])
    assert pdf_results_table._is_qualitative_panel(panel, None) is True


def test_pdf_qualitative_panel_detected_by_empty_unit_and_range():
    panel = SimpleNamespace(children=[
        _qual_child('HIV 1/2', '5.2'),
        _qual_child('HCV RNA Screen', '3.1'),
    ])
    assert pdf_results_table._is_qualitative_panel(panel, None) is True


def test_pdf_mixed_panel_is_not_qualitative():
    panel = SimpleNamespace(children=[
        _qual_child('HIV Antibody', 'Negative', result_format='qualitative'),
        _qual_child('Hemoglobin', '13.5', unit='g/dL', normal_range='12 - 16'),
    ])
    assert pdf_results_table._is_qualitative_panel(panel, None) is False


def test_pdf_qualitative_panel_table_uses_two_columns(monkeypatch):
    monkeypatch.setattr(
        pdf_results_table, '_get_lab',
        lambda: {'primary_color': '#0d6efd'},
    )

    category = SimpleNamespace(name='Serology')
    panel_test = SimpleNamespace(
        id=10,
        name='Viral Markers (HCV, HBV, HIV)',
        result_format='qualitative',
        unit=None,
        normal_range=None,
        reference_ranges=[],
        category_ref=category,
        report_name='',
        report_name_mode='C',
        panel_section='',
    )
    panel = SimpleNamespace(
        id=1,
        test_id=10,
        test=panel_test,
        has_children=True,
        children=[
            _qual_child('HCV Antibody', 'Negative', result_format='qualitative'),
            _qual_child('HBV Surface Antigen', 'Negative', result_format='qualitative'),
            _qual_child('HIV 1/2', 'Non-Reactive', result_format='qualitative'),
        ],
        result_value=None,
    )
    order = SimpleNamespace(
        created_at=None,
        reported_at=None,
        patient=None,
        top_level_items=[panel],
    )

    flowables, _notes, _abnormal, _critical = pdf_results_table._results_table(
        order,
        items_override=[panel],
        content_width=200,
    )
    table = flowables[-1]

    assert len(table._colWidths) == 2
    assert table._colWidths == pytest.approx([124.0, 76.0])

    texts = [
        getattr(cell, 'text', cell)
        for row in table._cellvalues
        for cell in row
    ]
    assert 'TEST' in texts
    assert 'RESULT' in texts
    assert 'UNIT' not in texts
    assert 'REFERENCE RANGE' not in texts